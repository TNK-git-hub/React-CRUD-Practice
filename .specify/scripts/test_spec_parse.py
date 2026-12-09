"""Tests for spec_parse.py, the one parser of spec / tasks / bug files. Run: python3 -m unittest discover -s .specify/scripts

Besides each rule, the "never more permissive" tests replay the patterns the scripts used before spec_parse.py
(copied here as literals: run.sh's task / scenario grep, dispatch.sh's Violated scenario sed, change.py's open-task
regex) on tricky inputs: whatever the old pattern accepted is read the same way now, or is now an error.
"""

from __future__ import annotations

import io
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec_parse  # noqa: E402

OLD_TASK_LINE = re.compile(r"^[ \t]*- \[[ xX]\] T[0-9]+")  # run.sh / dispatch.sh grep (ERE [[:space:]])
OLD_SCENARIO = re.compile(r"[A-Z]{2,5}-[0-9]{3}-S[0-9]+")  # run.sh: grep -oE on the task lines
OLD_VIOLATED = re.compile(r"^- \*\*Violated scenario:\*\*[^A-Z]*([A-Z]{2,5}-[0-9]{3}-S[0-9]+).*")  # dispatch.sh sed
OLD_OPEN_TASK = re.compile(r"^\s*[-*]\s+\[ \]")  # change.py open_tasks

TASK_LINES = [
    "- [ ] T001 plain — Scenarios: LIB-007-S1, LIB-007-S2",
    "  - [x] T002 nested, done — Scenarios: LIB-002-S1",
    "- [ ] T003 range written out — Scenarios: LIB-007-S1–S3",
    "- [ ] T004 look-alike prefix — Scenarios: XLIBRARY-007-S1",
    "- [ ] T005 look-alike suffix — Scenarios: LIB-007-S1a",
    "- [ ] T006 lower-case prefix — Scenarios: xLIB-007-S1",
    "- [ ] T007 in backticks — Scenarios: `LIB-007-S3`",
    "- [ ] T008 none — Scenarios: —",
    "- [ ] T009 underscore — Scenarios: LIB-007-S1_x",
    "- [ ] T010 path with -S — see src/x-S1.ts — Scenarios: LIB-007-S1",
]

VIOLATED_LINES = [
    "- **Violated scenario:** `LIB-007-S2` in `specs/capabilities/library/loans/spec.md`",
    "- **Violated scenario:** LIB-007-S2",
    "- **Violated scenario:** `xLIB-007-S2`",
    "- **Violated scenario:** `XLIBRARY-007-S2` (typo) then `LIB-007-S2`",
    "- **Violated scenario:** See LIB-007-S2",
    "- **Violated scenario:** `LIB-007-S2a`",
    "- **Violated scenario:** none (spec gap)",
    "- **Violated scenario:** `LIB-007-S2` and `LIB-007-S3`",
]

REPORT = """\
# Bug report: renewal ignores the limit

- **Bug ID:** 20261203-renewal-ignores-limit
- **Violated scenario:** `LIB-007-S2` in `specs/capabilities/library/loans/spec.md`

## Expected

409.

## Reproduction test

<!-- Written in step c, before the investigation. -->
- Path: `backend/test/public/loan-renewal.test.ts`
- Name: `LIB-007-S2 third renewal is refused`

## Open questions

- none
"""


def report_with_violated(line: str) -> str:
    return REPORT.replace(
        "- **Violated scenario:** `LIB-007-S2` in `specs/capabilities/library/loans/spec.md`", line)


class HiddenTextTest(unittest.TestCase):
    def test_comments_first_then_fences_line_count_kept(self) -> None:
        lines = ["a <!-- x --> b", "<!--", "```", "-->", "## H", "```", "## in fence", "```", "c <!-- d", "e -->f"]
        self.assertEqual(spec_parse.visible_lines(lines),
                         ["a  b", "", "", "", "## H", "", "", "", "c ", "f"])
        self.assertEqual(spec_parse.hidden_mask(lines),
                         [False, True, True, True, False, True, True, True, False, False])

    def test_headings_are_visible_and_at_column_0(self) -> None:
        lines = ["# T", "  ## indented", "<!-- ## hidden -->", "```", "## fenced", "```", "### Real  "]
        self.assertEqual(spec_parse.headings(lines), [(0, 1, "T"), (6, 3, "Real")])

    def test_crlf_and_lone_cr_read_as_lf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "x.md"
            p.write_bytes(b"a\r\nb\rc\n")
            self.assertEqual(spec_parse.read(p), "a\nb\nc\n")


class FrontmatterTest(unittest.TestCase):
    def test_reads_keys_drops_comment_keeps_quotes(self) -> None:
        fm = spec_parse.frontmatter('---\nkind: delta\nstatus: "draft"   # draft | approved\n---\nbody\n')
        self.assertEqual(fm.errors, [])
        self.assertEqual(fm.end, 3)
        self.assertEqual(fm.meta, {"kind": "delta", "status": '"draft"'})
        self.assertEqual(fm.status, '"draft"')

    def test_no_frontmatter_is_not_an_error(self) -> None:
        fm = spec_parse.frontmatter("# Title\n---\n")
        self.assertEqual((fm.end, fm.meta, fm.status, fm.errors), (-1, {}, None, []))

    def test_closing_line_must_be_exactly_three_dashes(self) -> None:
        for closing in ("--- ", "----", " ---"):
            with self.subTest(closing=closing):
                fm = spec_parse.frontmatter(f"---\nstatus: approved\n{closing}\nbody\n")
                self.assertEqual(fm.end, -1)
                self.assertIn("not closed", fm.errors[0])

    def test_opening_line_with_blanks_or_bom_is_an_error(self) -> None:
        for opening in ("--- ", "﻿---"):
            with self.subTest(opening=opening):
                fm = spec_parse.frontmatter(f"{opening}\nstatus: approved\n---\n")
                self.assertIn("first line must be exactly", fm.errors[0])

    def test_two_status_lines_are_an_error_and_no_status(self) -> None:
        fm = spec_parse.frontmatter("---\nstatus: approved\nstatus: draft\n---\n")
        self.assertIsNone(fm.status)
        self.assertIn("2 'status:' lines", fm.errors[0])

    def test_status_below_the_frontmatter_is_not_the_status(self) -> None:
        fm = spec_parse.frontmatter("---\nkind: delta\n---\nstatus: approved\n")
        self.assertIsNone(fm.status)

    def test_set_status(self) -> None:
        cases = {
            "---\nstatus: draft            # draft | approved\n---\n": "---\nstatus: archived            # draft | approved\n---\n",
            "---\nstatus:\nsource: x\n---\n": "---\nstatus: archived\nsource: x\n---\n",
            "---\nstatus:   # comment\n---\n": "---\nstatus: archived # comment\n---\n",
            "---\nkind: delta\n---\nstatus: draft\n": "---\nkind: delta\nstatus: archived\n---\nstatus: draft\n",
        }
        for before, after in cases.items():
            with self.subTest(before=before):
                self.assertEqual(spec_parse.set_status(before, "archived"), after)
        with self.assertRaises(spec_parse.ParseError):
            spec_parse.set_status("---\nstatus: a\nstatus: b\n---\n", "archived")
        with self.assertRaises(spec_parse.ParseError):
            spec_parse.set_status("no frontmatter\n", "archived")


class ScenarioIdTest(unittest.TestCase):
    def test_whole_tokens_only_look_alikes_reported(self) -> None:
        ids, bad = spec_parse.scenario_ids("`LIB-007-S1`, LIB-007-S12; XLIBRARY-007-S1 LIB-007-S1a LIB-007-S1–S3 a-S1")
        self.assertEqual(ids, ["LIB-007-S1", "LIB-007-S12"])
        self.assertEqual(bad, ["XLIBRARY-007-S1", "LIB-007-S1a", "a-S1"])

    def test_counts_on_visible_text(self) -> None:
        text = ("#### ADDED LIB-007: x\n- `LIB-007-S1` (happy, P1)\n<!--\n#### ADDED LIB-008: y\n"
                "- `LIB-008-S1` (happy, P1)\n-->\n```\n- `LIB-009-S1` (happy, P1)\n```\n")
        self.assertEqual((spec_parse.count_requirements(text), spec_parse.count_scenarios(text)), (1, 1))


class TasksTest(unittest.TestCase):
    def test_task_lines_and_their_scenarios(self) -> None:
        tasks, problems = spec_parse.parse_tasks("# Tasks\n\n" + "\n".join(TASK_LINES[:3] + TASK_LINES[6:8]) + "\n"
                                                 "- [P] tasks = different files\n- **[P]**: parallel\n")
        self.assertEqual(problems, [])
        self.assertEqual([(t.id, t.done, t.scenarios) for t in tasks], [
            ("T001", False, ["LIB-007-S1", "LIB-007-S2"]),
            ("T002", True, ["LIB-002-S1"]),
            ("T003", False, ["LIB-007-S1"]),
            ("T007", False, ["LIB-007-S3"]),
            ("T008", False, []),
        ])

    def test_problems(self) -> None:
        cases = {
            "<!--\n- [ ] T900 sample\n-->\n": "inside or next to an HTML comment",
            "```\n- [ ] T901 x\n```\n": "inside or next to an HTML comment or a code fence",
            "- [ ] T001 x <!-- note -->\n": "inside or next to",
            "* [ ] T005 star\n": "not a task line",
            "-  [ ] T005 two spaces\n": "not a task line",
            "- [ ] TXXX polish\n": "not a task line",
            "- [] T005 empty box\n": "not a task line",
            "- [ ] T001 a\n- [ ] T001 b\n": "already on line 1",
            TASK_LINES[3] + "\n": "'XLIBRARY-007-S1' looks like a scenario ID",
            TASK_LINES[4] + "\n": "'LIB-007-S1a' looks like",
            TASK_LINES[5] + "\n": "'xLIB-007-S1' looks like",
        }
        for text, want in cases.items():
            with self.subTest(text=text):
                _, problems = spec_parse.parse_tasks(text)
                self.assertTrue(any(want in p for p in problems), problems)

    def test_select(self) -> None:
        text = "\n".join(TASK_LINES[:3]) + "\n"
        self.assertEqual([t.id for t in spec_parse.select_tasks(text, ["T003", "T001"])], ["T003", "T001"])
        self.assertEqual([t.id for t in spec_parse.select_tasks(text, None)], ["T001", "T002", "T003"])
        for wanted, want in ((["T009"], "task T009 not found"), (["1"], "invalid task ID")):
            with self.subTest(wanted=wanted), self.assertRaises(spec_parse.ParseError) as ctx:
                spec_parse.select_tasks(text, wanted)
            self.assertIn(want, ctx.exception.args[0][0])
        with self.assertRaises(spec_parse.ParseError):
            spec_parse.select_tasks("# no tasks\n", None)

    def test_never_more_permissive_than_the_old_pod_grep(self) -> None:
        """Every scenario ID run.sh used to gate on is still gated on, or the task line is now an error."""
        for line in TASK_LINES:
            with self.subTest(line=line):
                tasks, problems = spec_parse.parse_tasks(line + "\n")
                if problems:
                    continue
                self.assertTrue(OLD_TASK_LINE.match(line))
                self.assertTrue(set(OLD_SCENARIO.findall(line)) <= set(tasks[0].scenarios), line)

    def test_never_more_permissive_than_the_old_open_task_list(self) -> None:
        """Every line change.py used to list as an open task is still listed, or is now a problem."""
        lines = TASK_LINES + ["* [ ] T011 star", "-  [ ] T012 two spaces", "- [ ] TXXX polish", "  - [ ] T013 nested"]
        for line in lines:
            if not OLD_OPEN_TASK.match(line):
                continue
            with self.subTest(line=line):
                tasks, problems = spec_parse.parse_tasks(line + "\n")
                self.assertTrue(problems or [t for t in tasks if not t.done], line)


class BugReportTest(unittest.TestCase):
    def test_fields(self) -> None:
        fields, problems = spec_parse.bug_report(REPORT)
        self.assertEqual(problems, [])
        self.assertEqual(fields, {"violated_scenario": "LIB-007-S2",
                                  "repro_path": "backend/test/public/loan-renewal.test.ts",
                                  "repro_name": "LIB-007-S2 third renewal is refused"})

    def test_problems(self) -> None:
        path = "- Path: `backend/test/public/loan-renewal.test.ts`\n"
        cases = {
            "two Path lines": REPORT.replace(path, "  " + path + "- Path: `backend/test/public/other.test.ts`\n"),
            "indented Path line": REPORT.replace(path, "  " + path),
            "Path line in a comment": REPORT.replace(path, "<!-- " + path.strip() + " -->\n"),
            "level-3 section": REPORT.replace("## Reproduction test\n", "### Reproduction test\n"),
            "heading with two spaces": REPORT.replace("## Reproduction test\n", "##  Reproduction test\n"),
            "two sections": REPORT + "\n## Reproduction test\n\n- Path: `x`\n",
            "two Violated lines": REPORT.replace("## Expected", "- **Violated scenario:** `LIB-007-S3`\n\n## Expected"),
            "Violated line in a fence": REPORT.replace("- **Violated", "```\n- **Violated", 1).replace(
                "spec.md`\n", "spec.md`\n```\n", 1),
            "no Name line": REPORT.replace("- Name: `LIB-007-S2 third renewal is refused`\n", ""),
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                _, problems = spec_parse.bug_report(text)
                self.assertNotEqual(problems, [], name)

    def test_never_more_permissive_than_the_old_dispatch_sed(self) -> None:
        """A Violated scenario line is read as dispatch.sh read it, or is now an error."""
        for line in VIOLATED_LINES:
            with self.subTest(line=line):
                fields, problems = spec_parse.bug_report(report_with_violated(line))
                old = OLD_VIOLATED.match(line)
                if "violated_scenario" in fields:
                    self.assertIsNotNone(old, "accepted a line dispatch.sh refused")
                    self.assertEqual(fields["violated_scenario"], old.group(1))
        self.assertNotIn("violated_scenario", spec_parse.bug_report(report_with_violated(VIOLATED_LINES[2]))[0])


class CliTest(unittest.TestCase):
    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = spec_parse.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_task_lines_scenarios_bug_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tasks = Path(tmp) / "tasks.md"
            tasks.write_text("\n".join(TASK_LINES[:3]) + "\n", encoding="utf-8")
            report = Path(tmp) / "report.md"
            report.write_text(REPORT, encoding="utf-8")
            self.assertEqual(self.run_cli("task-lines", str(tasks), "--tasks", "T002"), (0, TASK_LINES[1] + "\n", ""))
            self.assertEqual(self.run_cli("scenarios", str(tasks))[:2], (0, "LIB-002-S1 LIB-007-S1 LIB-007-S2\n"))
            self.assertEqual(self.run_cli("scenarios", str(tasks), "--tasks", "T002")[:2], (0, "LIB-002-S1\n"))
            self.assertEqual(self.run_cli("bug-report", str(report), "--field", "violated_scenario")[:2],
                             (0, "LIB-007-S2\n"))
            code, out, err = self.run_cli("scenarios", str(tasks), "--tasks", "T009")
            self.assertEqual((code, out), (1, ""))
            self.assertIn("task T009 not found", err)
            tasks.write_text(TASK_LINES[3] + "\n", encoding="utf-8")
            code, out, err = self.run_cli("task-lines", str(tasks))
            self.assertEqual((code, out), (1, ""))
            self.assertIn("XLIBRARY-007-S1", err)


if __name__ == "__main__":
    unittest.main()
