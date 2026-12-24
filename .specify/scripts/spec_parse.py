#!/usr/bin/env python3
"""The one parser of the spec harness files: what is hidden (comments, code fences), the frontmatter and its status,
the task lines of tasks.md and their scenario IDs, and the fields of a bug report.md.

Used by spec_check.py, approval.py (counts only: the gate hashes keep their own code, so no digest moves),
.claude/skills/spec-archive/scripts/change.py and, on the host, k8s/agents/dispatch.sh (the CLI below), which sends
plain values to the pod: run.sh parses no markdown. Pure standard library (Python 3.9+).

Rules (each one is the strictest of the rules the scripts had before; a look-alike is an error, never skipped):
  reading     UTF-8 with universal newlines: CRLF and a lone CR read as LF (Path.read_text).
  hidden      HTML comments are removed first (also inline ones and several per line), then fenced code blocks
              (a line starting with ``` opens or closes one) are blanked; line numbers are kept.
  headings    '#'-headings are read on the visible text only, at column 0.
  frontmatter the first line is exactly '---' and it ends at the next line that is exactly '---'. A first line that
              is '---' with blanks or a byte order mark, or no closing line, is an error. Inside it: `key: value`
              lines, a trailing ' # comment' dropped, quotes kept. More than one `status:` line is an error.
  task line   `- [ ] T<n> …` or `- [x] T<n> …` (any indentation). Errors: a line that, after any indentation,
              starts with `-`, `*` or `+`, optional blanks and `[ ]`, `[x]`, `[X]` or `[]` (CHECKBOX_RE) but is not
              such a task line (`* [ ]`, `- [ ] TXXX`, `-  [ ]`, `-[ ]`, `- []`); a task line that is hidden or holds
              a comment; a task ID used twice. Other lines with brackets (`1. [ ]`, `- [y]`, `- [-]`) are not read.
  scenario ID `<CODE>-<NNN>-S<n>` ([A-Z]{2,5}-\\d{3}-S\\d+) as a whole token: no letter, digit, '_' or '-' right before
              or after it. A token that holds '-S<digit>' but is not a scenario ID (XLIBRARY-007-S1, LIB-007-S1a) is an
              error where scenario IDs are read (task lines, the Violated scenario line).
  tier        a task line ends with ` — tier: fast (<reason>)` or ` — tier: strong (<reason>)`, once (tier_problems). Kept
              apart from the task-line rule: archived changes have no tier. Several tasks together take the highest one.
  bug report  exactly one visible '- **Violated scenario:**' line at column 0, no capital letter before its first
              ID; exactly one visible '## Reproduction test' heading (exactly that), with exactly one '- Path: `<path>`' and one
              '- Name: `<name>`' line in its section, both visible and at column 0.

CLI (exit 0 ok, 1 the file breaks a rule: one line per problem on stderr, 2 usage):
    spec_parse.py task-lines <tasks.md> [--tasks T001,T002]   the selected task lines (default: all), one per line
    spec_parse.py scenarios  <tasks.md> [--tasks T001,T002]   their scenario IDs, sorted, unique, on one line
    spec_parse.py tier       <tasks.md> [--tasks T001,T002]   strong when one of them is strong, else fast
    spec_parse.py bug-report <report.md> --field repro_path|repro_name|violated_scenario
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

REQ_ID = r"[A-Z]{2,5}-\d{3}"
SCENARIO_ID = rf"{REQ_ID}-S\d+"
SCENARIO_ID_RE = re.compile(rf"^{SCENARIO_ID}$")
# a token (letters, digits, '_', '-') that holds '-S<digit>': a scenario ID, or a look-alike of one
ID_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]*-S\d[A-Za-z0-9_-]*")
DELTA_HEAD_RE = re.compile(rf"^####\s+(ADDED|MODIFIED|REMOVED|RENAMED|MOVED)\s+({REQ_ID})\b")
SCENARIO_HEAD_RE = re.compile(rf"^- `({REQ_ID})-S(\d+)` \(([a-z]+), (P[123])\)\s*$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
CHECKBOX_RE = re.compile(r"^\s*[-*+]\s*\[[ xX]?\]")
TASK_LINE_RE = re.compile(r"^\s*- \[([ xX])\] (T\d+)(?![0-9])")
TASK_ID_RE = re.compile(r"^T\d+$")
TIERS = ("fast", "strong")
TIER_RE = re.compile(r" — tier: (fast|strong) \(([^\s()\[\]][^\[\]]*)\)\s*$")
TIER_WORD_RE = re.compile(r"\btier\s*:", re.I)
STATUS_LINE_RE = re.compile(r"^status:")
META_LINE_RE = re.compile(r"^([A-Za-z_][\w-]*):\s*(.*)$")
VIOLATED_LABEL = "- **Violated scenario:**"
REPRO_TITLE = "Reproduction test"
PATH_LINE_RE = re.compile(r"^- Path: `([^`]+)`\s*$")
NAME_LINE_RE = re.compile(r"^- Name: `([^`]+)`\s*$")
BUG_FIELDS = ("repro_path", "repro_name", "violated_scenario")


class ParseError(Exception):
    """The file breaks a rule; args[0] is the list of problems."""


def read(path: Path) -> str:
    """UTF-8, universal newlines: CRLF and a lone CR read as LF."""
    return path.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- hidden text


def strip_comments(text: str) -> str:
    """Drop HTML comments (template samples) but keep line numbers."""
    return re.sub(r"<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)


def strip_fences(lines: list[str]) -> list[str]:
    """Blank out fenced code blocks (JSON samples) but keep line numbers."""
    out, fence = [], False
    for line in lines:
        if line.strip().startswith("```"):
            fence = not fence
            out.append("")
        else:
            out.append("" if fence else line)
    return out


def visible_lines(lines: list[str]) -> list[str]:
    """Each line as it reads once comments and fenced code are removed (same count as `lines`)."""
    return strip_fences(strip_comments("\n".join(lines)).split("\n"))


def hidden_mask(lines: list[str]) -> list[bool]:
    """True for a line with text of which nothing is visible (inside a comment or a fence, or a fence line)."""
    return [bool(raw.strip()) and not vis.strip() for raw, vis in zip(lines, visible_lines(lines))]


def headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """(line index, level, title) of every visible heading."""
    out = []
    for i, line in enumerate(visible_lines(lines)):
        m = HEADING_RE.match(line)
        if m:
            out.append((i, len(m.group(1)), m.group(2)))
    return out


# --------------------------------------------------------------------------- frontmatter


@dataclass
class Frontmatter:
    meta: dict[str, str] = field(default_factory=dict)  # key -> value (comment dropped, quotes kept)
    end: int = -1  # index of the closing '---' line, -1 without a frontmatter
    status: str | None = None  # the one status value; None when there is none or more than one
    status_line: int = -1  # its line index
    errors: list[str] = field(default_factory=list)


def frontmatter(text: str) -> Frontmatter:
    lines = text.split("\n")
    fm = Frontmatter()
    first = lines[0] if lines else ""
    if first != "---":
        if first.lstrip("﻿").strip() == "---":
            fm.errors.append("frontmatter: the first line must be exactly '---' (no blanks, no byte order mark)")
        return fm
    end = next((i for i in range(1, len(lines)) if lines[i] == "---"), -1)
    if end == -1:
        fm.errors.append("frontmatter: not closed by a line that is exactly '---'")
        return fm
    fm.end = end
    status_lines = []
    for i in range(1, end):
        m = META_LINE_RE.match(lines[i])
        if m:
            fm.meta[m.group(1)] = re.sub(r"\s+#.*$", "", m.group(2)).strip()
        if STATUS_LINE_RE.match(lines[i]):
            status_lines.append(i)
    if len(status_lines) > 1:
        fm.errors.append(f"frontmatter: {len(status_lines)} 'status:' lines (lines "
                         f"{', '.join(str(i + 1) for i in status_lines)}); keep exactly one")
    elif status_lines:
        fm.status_line = status_lines[0]
        fm.status = fm.meta.get("status", "")
    return fm


def set_status(text: str, value: str) -> str:
    """The frontmatter's one status line set to `value` (added before the closing '---' when there is none)."""
    fm = frontmatter(text)
    if fm.errors:
        raise ParseError(fm.errors)
    if fm.end == -1:
        raise ParseError(["frontmatter: none"])
    lines = text.split("\n")
    if fm.status_line == -1:
        return "\n".join(lines[: fm.end] + [f"status: {value}"] + lines[fm.end:])
    m = re.match(r"^status:(\s*)([^\s#]\S*)?(.*)$", lines[fm.status_line])
    assert m
    space, old, rest = m.groups()
    if old is None:  # empty value, maybe followed by a ' # comment'
        comment = (space + rest).strip()
        lines[fm.status_line] = f"status: {value}" + (f" {comment}" if comment else "")
    else:
        lines[fm.status_line] = f"status:{space}{value}{rest}"
    return "\n".join(lines)


# --------------------------------------------------------------------------- scenario IDs


def scenario_ids(text: str) -> tuple[list[str], list[str]]:
    """(scenario IDs in order, unique; look-alikes) of a piece of text."""
    ids, bad = [], []
    for m in ID_TOKEN_RE.finditer(text):
        token = m.group(0)
        if SCENARIO_ID_RE.match(token):
            if token not in ids:
                ids.append(token)
        else:
            bad.append(token)
    return ids, bad


def count_requirements(text: str) -> int:
    return sum(1 for line in visible_lines(text.split("\n")) if DELTA_HEAD_RE.match(line))


def count_scenarios(text: str) -> int:
    return sum(1 for line in visible_lines(text.split("\n")) if SCENARIO_HEAD_RE.match(line))


# --------------------------------------------------------------------------- tasks.md


@dataclass
class Task:
    id: str
    done: bool
    line: int  # 1-based
    text: str  # the line as written
    scenarios: list[str]

    @property
    def tier(self) -> str | None:
        """fast | strong; None when the line has no valid tier, or the word `tier:` more than once."""
        m = TIER_RE.search(self.text)
        return m.group(1) if m and len(TIER_WORD_RE.findall(self.text)) == 1 else None


def tier_problems(tasks: list[Task]) -> list[str]:
    return [f"line {t.line}: task {t.id} must end with ' — tier: fast (<reason>)' or ' — tier: strong (<reason>)'"
            for t in tasks if t.tier is None]


def highest_tier(tasks: list[Task]) -> str:
    problems = tier_problems(tasks)
    if problems:
        raise ParseError(problems)
    return "strong" if any(t.tier == "strong" for t in tasks) else "fast"


def parse_tasks(text: str) -> tuple[list[Task], list[str]]:
    """(tasks, problems) of a tasks.md."""
    lines = text.split("\n")
    vis = visible_lines(lines)
    tasks: list[Task] = []
    problems: list[str] = []
    seen: dict[str, int] = {}
    for i, raw in enumerate(lines):
        if not CHECKBOX_RE.match(raw):
            continue
        n = i + 1
        if vis[i] != raw:
            problems.append(f"line {n}: task line inside or next to an HTML comment or a code fence (move it out, "
                            f"or delete it): {raw.strip()}")
            continue
        m = TASK_LINE_RE.match(raw)
        if not m:
            problems.append(f"line {n}: checkbox line is not a task line '- [ ] T<n> …': {raw.strip()}")
            continue
        ids, bad = scenario_ids(raw)
        for token in bad:
            problems.append(f"line {n}: '{token}' looks like a scenario ID but is not one (<CODE>-<NNN>-S<n>)")
        tid = m.group(2)
        if tid in seen:
            problems.append(f"line {n}: task {tid} already on line {seen[tid]}")
            continue
        seen[tid] = n
        tasks.append(Task(tid, m.group(1) != " ", n, raw, ids))
    return tasks, problems


def select_tasks(text: str, wanted: list[str] | None) -> list[Task]:
    """The tasks of `wanted` (all when None), in the order asked; ParseError on any problem of the file."""
    tasks, problems = parse_tasks(text)
    by_id = {t.id: t for t in tasks}
    if wanted is None:
        chosen = tasks
    else:
        for t in wanted:
            if not TASK_ID_RE.match(t):
                problems.append(f"invalid task ID '{t}' (T<n>)")
            elif t not in by_id:
                problems.append(f"task {t} not found")
        chosen = [by_id[t] for t in dict.fromkeys(wanted) if t in by_id]
    if not tasks:
        problems.append("no task line '- [ ] T<n> …' found")
    if problems:
        raise ParseError(problems)
    return chosen


# --------------------------------------------------------------------------- bug report.md


def bug_report(text: str) -> tuple[dict[str, str], list[str]]:
    """({repro_path, repro_name, violated_scenario}, problems) of a bug report.md."""
    lines = text.split("\n")
    vis = visible_lines(lines)
    fields: dict[str, str] = {}
    problems: list[str] = []

    violated = [i for i, raw in enumerate(lines) if raw.strip().startswith(VIOLATED_LABEL)]
    if len(violated) != 1:
        problems.append(f"{len(violated)} '{VIOLATED_LABEL}' lines; exactly one is needed")
    else:
        i = violated[0]
        raw = lines[i]
        rest = raw[len(VIOLATED_LABEL):]
        ids, bad = scenario_ids(rest)
        if not raw.startswith(VIOLATED_LABEL) or vis[i] != raw:
            problems.append(f"line {i + 1}: the Violated scenario line must be at column 0, outside comments and fences")
        elif bad:
            problems.append(f"line {i + 1}: '{bad[0]}' looks like a scenario ID but is not one (<CODE>-<NNN>-S<n>)")
        elif not ids:
            problems.append(f"line {i + 1}: no scenario ID on the Violated scenario line")
        elif re.search(r"[A-Z]", rest[: rest.index(ids[0])]):
            problems.append(f"line {i + 1}: text before the scenario ID on the Violated scenario line")
        else:
            fields["violated_scenario"] = ids[0]

    heads = headings(lines)
    repro = [(i, lvl) for i, lvl, title in heads if title == REPRO_TITLE]
    if len(repro) != 1 or repro[0][1] != 2:
        problems.append(f"exactly one '## {REPRO_TITLE}' heading (level 2) is needed, found "
                        f"{', '.join('#' * lvl for _, lvl in repro) or 'none'}")
        return fields, problems
    start = repro[0][0]
    if not re.match(rf"^## {REPRO_TITLE}\s*$", lines[start]):
        problems.append(f"line {start + 1}: the heading must read '## {REPRO_TITLE}' (one space)")
        return fields, problems
    stop = next((i for i, lvl, _ in heads if i > start and lvl <= 2), len(lines))
    for key, label, line_re in (("repro_path", "- Path:", PATH_LINE_RE), ("repro_name", "- Name:", NAME_LINE_RE)):
        found = [i for i in range(start + 1, stop) if lines[i].strip().startswith(label)]
        if len(found) != 1:
            problems.append(f"section '{REPRO_TITLE}': {len(found)} '{label}' lines; exactly one is needed")
            continue
        i = found[0]
        m = line_re.match(lines[i])
        if vis[i] != lines[i] or not m:
            problems.append(f"line {i + 1}: must read '{label} `<value>`' at column 0, outside comments and fences")
            continue
        fields[key] = m.group(1)
    return fields, problems


# --------------------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="the one parser of the spec harness files")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("task-lines", "scenarios", "tier"):
        p = sub.add_parser(name)
        p.add_argument("file", type=Path)
        p.add_argument("--tasks", default="", help="comma-separated task IDs (default: every task)")
    p = sub.add_parser("bug-report")
    p.add_argument("file", type=Path)
    p.add_argument("--field", required=True, choices=BUG_FIELDS)
    args = parser.parse_args(argv)
    try:
        text = read(args.file)
    except (OSError, UnicodeDecodeError) as e:
        print(f"spec_parse: {args.file}: {e}", file=sys.stderr)
        return 1
    try:
        if args.command == "bug-report":
            fields, problems = bug_report(text)
            if problems:
                raise ParseError(problems)
            print(fields[args.field])
            return 0
        wanted = [t.strip() for t in args.tasks.split(",")] if args.tasks.strip() else None
        chosen = select_tasks(text, wanted)
        tier = highest_tier(chosen) if args.command == "tier" else ""
    except ParseError as e:
        for problem in e.args[0]:
            print(f"spec_parse: {args.file}: {problem}", file=sys.stderr)
        return 1
    if args.command == "task-lines":
        for t in chosen:
            print(t.text)
    elif args.command == "tier":
        print(tier)
    else:
        print(" ".join(sorted({s for t in chosen for s in t.scenarios})))
    return 0


if __name__ == "__main__":
    sys.exit(main())
