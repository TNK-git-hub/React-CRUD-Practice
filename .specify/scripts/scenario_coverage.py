#!/usr/bin/env python3
"""Which spec scenario IDs have a test named after them: ONE rule for the pod's scenario gate (k8s/agents/run.sh,
scenario_gate), spec_check.py --stage archive (check_tests) and private_tests.py (the scenario IDs of a hidden test).

    python3 .specify/scripts/scenario_coverage.py check --config <harness.json> --root <repo> --area testPublic \\
        --report <file> -- <scenario ID>...

The rule (stack.runner of .claude/harness.json picks the reader; stack.scenarioTestCall is NOT used):
  vitest  A test counts when it is a `it(...)` / `test(...)` call whose first argument is a string or template
          literal that STARTS with the scenario ID (followed by a non-digit: S1 is never S10) and whose LAST argument
          is a function: an arrow function, a function expression or an identifier. The call is read from tokens,
          never from lines, so a call over several lines, a comment before the name and a `.each` table over several
          lines count, and comments and the text of other strings never do. Modifiers that count: .only .concurrent
          .sequential .shuffle .each .for (also tagged `.each\\`...\\``). Never counted: .skip .todo .fails .skipIf
          .runIf, an options object before the function with a key skip / todo / fails / skipIf / runIf (vitest:
          `{ skip: true }` is skipped, `{ todo: true }` is todo), xit / xtest / xdescribe, an unknown modifier, a call
          with no function or whose last argument is not one (`test('ID')`, `test('ID', { timeout: 5 })`,
          `test('ID', undefined)`: vitest reports them as "todo"), a name that is a variable or a template with
          `${...}` before the ID, a call on a member (`foo.it(`) or of a longer name (`emit(`), and anything inside a
          skipped describe. A `describe(...)` named after an ID covers it only when it holds at least one test that
          counts.
  Policy: the reader never counts a non-test that the old rule rejected, except a deliberately built JSX text that
          reads like a call. (The old rule: a line-based grep of stack.scenarioTestCall.) It does count some real
          tests the old rule missed: multi-line calls, comments before the name, multi-line .each tables.
  pytest  A `def test*` (module level, or in a `class Test*` without __init__) decorated with
          `@pytest.mark.scenario("<ID>...")`, written exactly so; on such a class the marker covers the ID when the
          class has at least one test that counts. Never counted: a test, class or module (`pytestmark`) marked
          pytest.mark.skip / skipif / xfail, a marker on a helper or fixture, parametrize ids, function names.
  Fail safe: a file the reader cannot parse (unterminated string, comment, template or regex; a quoted string that
  runs into a new line; a bracket left open or closed by the wrong one; a Python syntax error; not UTF-8) counts for
  NOTHING and is named in the report. String text is never read as code: the tokenizer stops at the first thing it
  is not sure of. JSX text holding a quote (a frontend test rendering `<p>Don't</p>`) or `//` (a URL, which reads as a
  line comment and leaves a bracket open) is such a thing: move that text into a string literal. The reason given for
  a .tsx / .jsx file says so (JSX_HINT).

Folders: only areas.testPublic (--area accepts nothing else). The e2e area (frontend/test/e2e: browser scripts, not run
by CI) is NOT part of coverage: a scenario tested only there is reported missing (known limit). Files: names matching
stack.testFile.

Hidden tests: the CLI never reads them. It refuses (exit 2, nothing on stdout, the reason on stderr): an --area other
than testPublic; a public folder equal to, inside or holding a hidden test folder (areas.testPrivate); a folder or path
part named `_stale`; a `..` part in --root, --config, --report; a symlink anywhere on the way (a folder of the area or
one above it up to --root, any folder or file found in it, --report); an argument that is not a scenario ID.
private_tests.py (human-only) imports the readers (ids_in_text), never this CLI.

Output: stdout is exactly one line `covered <found>/<asked>` (asked = distinct IDs given); exit 0 when all are found,
1 otherwise. The report file holds the counts, the missing IDs and the files not parsed (path and a fixed reason), never
a line of a test file.

Run from the pod's BASE_SHA snapshot as `python3 -I -B -S -X pycache_prefix=/dev/null/pycache`: standard library only,
harness_config.py loaded by its exact path from THIS file's folder (as stack_adapter.py does).
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import os
import re
import sys
from pathlib import Path


def _load_harness_config():
    """harness_config.py from THIS file's folder, by its exact path (see stack_adapter._load_harness_config: in the pod
    this folder is the gate snapshot and is never put on sys.path). An already imported harness_config from that same
    file is reused."""
    path = Path(__file__).resolve().parent / "harness_config.py"
    loaded = sys.modules.get("harness_config")
    if loaded is not None and Path(getattr(loaded, "__file__", "") or "").resolve() == path:
        return loaded
    spec = importlib.util.spec_from_file_location("harness_config", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["harness_config"] = module  # before exec: dataclasses look their module up in sys.modules
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop("harness_config", None)
        raise
    return module


hc = _load_harness_config()

SCENARIO_ID = r"[A-Z]{2,5}-\d{3}-S\d+"
ID_RE = re.compile(rf"^{SCENARIO_ID}$")
NAME_START_RE = re.compile(rf"^({SCENARIO_ID})(?![0-9])")
STALE_DIR = "_stale"
AREAS = ("testPublic",)  # the only area whose tests count (e2e: known limit, see the module doc)
MISSING_LINE = "missing (no test whose name starts with the ID):"
UNPARSED_LINE = "not parsed, counted for nothing:"
JSX_HINT = "JSX text with a quote or //? put it in a string literal"  # added to the reason for a .tsx / .jsx file


class ParseError(Exception):
    """The file could not be read safely: it counts for nothing."""


class Refused(Exception):
    """The CLI will not run (hidden tests, _stale, '..', a symlink, a bad argument)."""


# --------------------------------------------------------------------------- vitest: tokens

# kinds: id, punct, str (value), tpl (value = text before the first ${, closed = no ${ at all), tplend, num, regex
PUNCT_BEFORE_REGEX = set("(,=:[!&|?{};+-*%<>~^")
KEYWORDS_BEFORE_REGEX = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw",
                         "instanceof", "yield", "await"}
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}
OPENERS = "([{"
CLOSERS = {")": "(", "]": "[", "}": "{"}


def _is_id_start(c: str) -> bool:
    return c.isalpha() or c in "_$"


def _is_id_part(c: str) -> bool:
    return c.isalnum() or c in "_$"


def tokens(text: str) -> list[tuple]:
    """Tokens of a JS / TS file: (kind, value, line, extra). Raises ParseError on anything it is not sure of."""
    out: list[tuple] = []
    i, n, line = 0, len(text), 1
    # one entry per open template expression `${`: the brace depth inside it
    tpl_stack: list[int] = []
    # open ( [ { with their line: anything left open or closed by the wrong bracket raises (a `//` in JSX text that
    # ate the rest of a line would otherwise drop a test without a word)
    brackets: list[tuple[str, int]] = []

    def prev_allows_regex() -> bool:
        if not out:
            return True
        kind, value = out[-1][0], out[-1][1]
        if kind == "punct":
            return value in PUNCT_BEFORE_REGEX
        if kind == "id":
            return value in KEYWORDS_BEFORE_REGEX
        return False

    def read_template(start: int) -> tuple[int, str, bool]:
        """Reads template text from `start` (just after ` or }) to the closing ` or the next ${. Appends the token
        (tpl at the opening, tplend at the closing) and returns the index after it."""
        nonlocal line
        j, buf = start, []
        while j < n:
            c = text[j]
            if c == "\\":
                if j + 1 >= n:
                    break
                buf.append(ESCAPES.get(text[j + 1], text[j + 1]))
                if text[j + 1] == "\n":
                    line += 1
                j += 2
                continue
            if c == "`":
                return j + 1, "".join(buf), True
            if c == "$" and j + 1 < n and text[j + 1] == "{":
                return j + 2, "".join(buf), False
            if c == "\n":
                line += 1
            buf.append(c)
            j += 1
        raise ParseError(f"unterminated template literal (line {line})")

    if text.startswith("#!"):
        while i < n and text[i] != "\n":
            i += 1
    while i < n:
        c = text[i]
        if c == "\n":
            line += 1
            i += 1
        elif c in " \t\r\f\v﻿":
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                raise ParseError(f"unterminated comment (line {line})")
            line += text.count("\n", i, end)
            i = end + 2
        elif c in "'\"":
            j, buf, start_line = i + 1, [], line
            while True:
                if j >= n or text[j] == "\n":
                    raise ParseError(f"unterminated string (line {start_line})")
                d = text[j]
                if d == "\\":
                    if j + 1 >= n:
                        raise ParseError(f"unterminated string (line {start_line})")
                    if text[j + 1] == "\n":  # line continuation
                        line += 1
                    else:
                        buf.append(ESCAPES.get(text[j + 1], text[j + 1]))
                    j += 2
                    continue
                if d == c:
                    break
                buf.append(d)
                j += 1
            out.append(("str", "".join(buf), start_line, None))
            i = j + 1
        elif c == "`":
            start_line = line
            i, head, closed = read_template(i + 1)
            out.append(("tpl", head, start_line, closed))
            if not closed:
                tpl_stack.append(0)
        elif c == "}" and tpl_stack and tpl_stack[-1] == 0:
            tpl_stack.pop()
            i, _, closed = read_template(i + 1)
            if closed:
                out.append(("tplend", "", line, None))
            else:
                tpl_stack.append(0)
        elif c == "/":
            nxt = text[i + 1] if i + 1 < n else ""
            jsx = (out and out[-1][:2] == ("punct", "<")) or nxt == ">"
            if not jsx and prev_allows_regex():
                j, in_class = i + 1, False
                while True:
                    if j >= n or text[j] == "\n":
                        raise ParseError(f"unterminated regex literal (line {line})")
                    d = text[j]
                    if d == "\\":
                        j += 2
                        continue
                    if d == "[":
                        in_class = True
                    elif d == "]":
                        in_class = False
                    elif d == "/" and not in_class:
                        break
                    j += 1
                j += 1
                while j < n and _is_id_part(text[j]):
                    j += 1
                out.append(("regex", "", line, None))
                i = j
            else:
                out.append(("punct", "/", line, None))
                i += 1
        elif _is_id_start(c):
            j = i + 1
            while j < n and _is_id_part(text[j]):
                j += 1
            out.append(("id", text[i:j], line, None))
            i = j
        elif c.isdigit():
            j = i + 1
            while j < n and (_is_id_part(text[j]) or text[j] == "."):
                j += 1
            out.append(("num", text[i:j], line, None))
            i = j
        else:
            if c == "{" and tpl_stack:
                tpl_stack[-1] += 1
            elif c == "}" and tpl_stack:
                tpl_stack[-1] -= 1
            if c in OPENERS:
                brackets.append((c, line))
            elif c in CLOSERS:
                if not brackets or brackets[-1][0] != CLOSERS[c]:
                    raise ParseError(f"unbalanced '{c}' (line {line})")
                brackets.pop()
            out.append(("punct", c, line, None))
            i += 1
    if tpl_stack:
        raise ParseError("unterminated template literal")
    if brackets:
        raise ParseError(f"unclosed '{brackets[-1][0]}' (line {brackets[-1][1]})")
    return out


# --------------------------------------------------------------------------- vitest: test calls

BASES = {"describe": ("describe", False), "it": ("test", False), "test": ("test", False),
         "xdescribe": ("describe", True), "xit": ("test", True), "xtest": ("test", True)}
COUNTING_MODIFIERS = {"only", "concurrent", "sequential", "shuffle", "each", "for"}
SKIPPING_MODIFIERS = {"skip", "todo", "fails", "skipIf", "runIf"}
CALL_MODIFIERS = {"each", "for", "skipIf", "runIf"}  # take their own (...) or `...` before the test call


def _skip_template(toks: list[tuple], k: int) -> int:
    """Index after the template that starts at toks[k] (a tpl token), its ${...} expressions included."""
    if toks[k][3]:
        return k + 1
    depth, k = 1, k + 1
    while k < len(toks) and depth:
        if toks[k][0] == "tpl" and not toks[k][3]:
            depth += 1
        elif toks[k][0] == "tplend":
            depth -= 1
        k += 1
    return k


def _close_paren(toks: list[tuple], k: int) -> int:
    """Index of the ')' that closes the '(' at toks[k], or -1."""
    depth = 0
    for m in range(k, len(toks)):
        if toks[m][0] == "punct":
            if toks[m][1] in "([{":
                depth += 1
            elif toks[m][1] in ")]}":
                depth -= 1
                if depth == 0:
                    return m if toks[m][1] == ")" else -1
    return -1


def _arguments(toks: list[tuple], open_: int, close: int) -> list[tuple[int, int]]:
    """Token spans [start, end) of the top-level arguments of the call whose parentheses are toks[open_] and
    toks[close]; a trailing comma adds no argument."""
    args, depth, start = [], 0, open_ + 1
    for m in range(open_ + 1, close):
        t = toks[m]
        if t[0] == "punct":
            if t[1] in OPENERS:
                depth += 1
            elif t[1] in CLOSERS:
                depth -= 1
            elif t[1] == "," and depth == 0:
                args.append((start, m))
                start = m + 1
    if start < close:
        args.append((start, close))
    return args


NOT_A_FUNCTION = {"undefined", "null", "true", "false", "this", "NaN", "Infinity"}


def _is_function(toks: list[tuple], start: int, end: int) -> bool:
    """The argument toks[start:end] is a function: an arrow function (`=>` at its top level), a function expression
    (`function` / `async function`) or a plain identifier (a function defined elsewhere). Anything else (an object, a
    number, `undefined`, a call, a member) is not: vitest then reports the test as todo."""
    if start >= end:
        return False
    first = toks[start]
    if first[:2] == ("id", "function"):
        return True
    if first[:2] == ("id", "async") and start + 1 < end and toks[start + 1][:2] == ("id", "function"):
        return True
    if end - start == 1:
        return first[0] == "id" and first[1] not in NOT_A_FUNCTION and first[1] not in KEYWORDS_BEFORE_REGEX
    depth = 0
    for m in range(start, end - 1):
        t = toks[m]
        if t[0] != "punct":
            continue
        if t[1] in OPENERS:
            depth += 1
        elif t[1] in CLOSERS:
            depth -= 1
        elif t[1] == "=" and depth == 0 and toks[m + 1][:2] == ("punct", ">"):
            return True
    return False


def _skipping_options(toks: list[tuple], start: int, end: int) -> bool:
    """The argument toks[start:end] is an object literal with a top-level key skip / todo / fails / skipIf / runIf
    (written `key: ...`, `'key': ...` or shorthand `key`): vitest skips the test or reports it as todo."""
    if not (end - start >= 2 and toks[start][:2] == ("punct", "{") and toks[end - 1][:2] == ("punct", "}")):
        return False
    depth = 0
    for m in range(start, end):
        t = toks[m]
        if t[0] == "punct":
            if t[1] in OPENERS:
                depth += 1
            elif t[1] in CLOSERS:
                depth -= 1
            continue
        if depth == 1 and t[0] in ("id", "str") and t[1] in SKIPPING_MODIFIERS \
                and toks[m - 1][0] == "punct" and toks[m - 1][1] in "{,":
            if toks[m + 1][0] == "punct" and toks[m + 1][1] in ":,}":
                return True
    return False


def test_calls(toks: list[tuple]) -> list[dict]:
    """Every describe / it / test call: kind, skipped, scenario ID its name starts with (or None), function present,
    and the token span of its arguments."""
    calls = []
    for k, t in enumerate(toks):
        if t[0] != "id" or t[1] not in BASES:
            continue
        if k and toks[k - 1][:2] in (("punct", "."), ("punct", "#")):
            continue  # foo.it( / obj?.test( : a member, not the test function
        kind, skipped = BASES[t[1]]
        m, known = k + 1, True
        while m < len(toks):
            if toks[m][:2] == ("punct", ".") and m + 1 < len(toks) and toks[m + 1][0] == "id":
                mod = toks[m + 1][1]
                if mod in SKIPPING_MODIFIERS:
                    skipped = True
                elif mod not in COUNTING_MODIFIERS:
                    known = False
                    break
                m += 2
                if mod in CALL_MODIFIERS and m < len(toks):
                    if toks[m][:2] == ("punct", "("):
                        close = _close_paren(toks, m)
                        if close < 0:
                            known = False
                            break
                        m = close + 1
                    elif toks[m][0] == "tpl":
                        m = _skip_template(toks, m)
                continue
            break
        if not known or m >= len(toks) or toks[m][:2] != ("punct", "("):
            continue
        close = _close_paren(toks, m)
        if close < 0:
            continue
        sid = None
        first = toks[m + 1] if m + 1 < close else None
        if first is not None and first[0] in ("str", "tpl"):
            hit = NAME_START_RE.match(first[1])
            if hit:
                sid = hit.group(1)
        args = _arguments(toks, m, close)
        fn = len(args) >= 2 and _is_function(toks, *args[-1])
        if any(_skipping_options(toks, *a) for a in args[1:-1]):
            skipped = True
        calls.append({"kind": kind, "skipped": skipped, "id": sid, "fn": fn, "span": (m, close)})
    return calls


def vitest_ids(text: str) -> set[str]:
    """Scenario IDs covered by the tests of one vitest file (the rule of the module doc). Raises ParseError."""
    calls = test_calls(tokens(text))

    def inside(a: dict, b: dict) -> bool:
        return b["span"][0] < a["span"][0] and a["span"][1] < b["span"][1]

    skipped_describes = [c for c in calls if c["kind"] == "describe" and c["skipped"]]
    counting = [c for c in calls if c["kind"] == "test" and not c["skipped"] and c["fn"]
                and not any(inside(c, d) for d in skipped_describes)]
    ids = {c["id"] for c in counting if c["id"]}
    for d in calls:
        if d["kind"] == "describe" and d["id"] and not d["skipped"] \
                and not any(inside(d, s) for s in skipped_describes) and any(inside(c, d) for c in counting):
            ids.add(d["id"])
    return ids


# --------------------------------------------------------------------------- pytest

PYTEST_SKIPS = {"pytest.mark.skip", "pytest.mark.skipif", "pytest.mark.xfail"}


def _dotted(node: ast.AST) -> str | None:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _marker(node: ast.AST) -> str | None:
    return _dotted(node.func if isinstance(node, ast.Call) else node)


def _skips(decorators: list) -> bool:
    return any(_marker(d) in PYTEST_SKIPS for d in decorators)


def _scenario_ids(decorators: list) -> set[str]:
    out = set()
    for d in decorators:
        if isinstance(d, ast.Call) and _dotted(d.func) == "pytest.mark.scenario" and d.args \
                and isinstance(d.args[0], ast.Constant) and isinstance(d.args[0].value, str):
            hit = NAME_START_RE.match(d.args[0].value)
            if hit:
                out.add(hit.group(1))
    return out


def _pytestmark_skips(body: list) -> bool:
    for node in body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in targets) and node.value is not None:
                if any(_marker(sub) in PYTEST_SKIPS for sub in ast.walk(node.value)):
                    return True
    return False


def _is_test(node: ast.AST) -> bool:
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test")


def pytest_ids(text: str) -> set[str]:
    """Scenario IDs covered by the tests of one pytest file (the rule of the module doc). Raises ParseError."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as e:
        raise ParseError(f"python syntax error (line {getattr(e, 'lineno', '?')})") from None
    if _pytestmark_skips(tree.body):
        return set()
    ids: set[str] = set()
    for node in tree.body:
        if _is_test(node) and not _skips(node.decorator_list):
            ids |= _scenario_ids(node.decorator_list)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            if _skips(node.decorator_list) or _pytestmark_skips(node.body):
                continue
            if any(isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef)) and b.name == "__init__" for b in node.body):
                continue  # pytest does not collect a class with __init__
            tests = [b for b in node.body if _is_test(b) and not _skips(b.decorator_list)]
            for b in tests:
                ids |= _scenario_ids(b.decorator_list)
            if tests:
                ids |= _scenario_ids(node.decorator_list)
    return ids


READERS = {"vitest": vitest_ids, "pytest": pytest_ids}


def ids_in_text(text: str, runner: str) -> set[str]:
    """Scenario IDs covered by one test file of the runner (stack.runner). Raises ParseError (counts for nothing)."""
    if runner not in READERS:
        raise ParseError(f"no scenario reader for runner '{runner}'")
    return READERS[runner](text)


# --------------------------------------------------------------------------- folders


def _has_dotdot(path: str) -> bool:
    return any(part == ".." for part in Path(path).parts)


def _inside(a: str, b: str) -> bool:
    """area path a is b or below b (both relative, '/'-separated)."""
    return a == b or a.startswith(b + "/")


def area_folders(config: dict, area: str) -> list[str]:
    """The folders of an allowed area, refused when one overlaps a hidden test folder or is a _stale folder."""
    if area not in AREAS:
        raise Refused(f"--area {area}: only {', '.join(AREAS)} is read (hidden and e2e tests are not)")
    folders = hc.get(config, f"areas.{area}")
    private = hc.get(config, "areas.testPrivate")
    for f in folders:
        if _has_dotdot(f) or STALE_DIR in f.split("/"):
            raise Refused(f"area folder {f}: '..' or {STALE_DIR}")
        for p in private:
            if _inside(f, p) or _inside(p, f):
                raise Refused(f"area folder {f} overlaps the hidden test folder {p}")
    return folders


def scan(root: Path, config: dict, area: str = "testPublic") -> tuple[set[str], list[tuple[str, str]]]:
    """(scenario IDs covered, [(file, reason)] of files not parsed) in the test files of the area. Raises Refused on a
    symlink or a _stale folder anywhere on the way."""
    runner = config["stack"]["runner"]
    test_file = re.compile(hc.get(config, "testFile"))
    ids: set[str] = set()
    unparsed: list[tuple[str, str]] = []
    for folder in area_folders(config, area):
        base = root / folder
        step = root
        for part in folder.split("/"):
            step = step / part
            if step.is_symlink():
                raise Refused(f"{step.relative_to(root).as_posix()} is a symlink")
        if not base.is_dir():
            continue
        for cur, dirs, files in os.walk(base, followlinks=False):
            cur_p = Path(cur)
            for name in sorted(dirs + files):
                p = cur_p / name
                rel = p.relative_to(root).as_posix()
                if p.is_symlink():
                    raise Refused(f"{rel} is a symlink")
                if name == STALE_DIR:
                    raise Refused(f"{rel}: a {STALE_DIR} folder in the public test area")
            dirs.sort()
            for name in sorted(files):
                if not test_file.search(name):
                    continue
                p = cur_p / name
                rel = p.relative_to(root).as_posix()
                try:
                    text = p.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    unparsed.append((rel, "not UTF-8"))
                    continue
                except OSError:
                    unparsed.append((rel, "cannot be read"))
                    continue
                try:
                    ids |= ids_in_text(text, runner)
                except ParseError as e:
                    why = str(e)
                    if name.endswith((".tsx", ".jsx")):
                        why = f"{why}; {JSX_HINT}"
                    unparsed.append((rel, why))
                except RecursionError:
                    unparsed.append((rel, "nested too deeply"))
    return ids, unparsed


def report_lines(asked: list[str], ids: set[str], unparsed: list[tuple[str, str]]) -> list[str]:
    found = [s for s in asked if s in ids]
    missing = [s for s in asked if s not in ids]
    lines = [f"scenarios with a test named after them: {len(found)}/{len(asked)}"]
    if missing:
        lines.append(f"{MISSING_LINE} {' '.join(missing)}")
    for rel, why in unparsed:
        lines.append(f"{UNPARSED_LINE} {rel} ({why})")
    return lines


# --------------------------------------------------------------------------- CLI


def check_main(args: argparse.Namespace) -> int:
    for label, value in (("--root", args.root), ("--config", args.config), ("--report", args.report)):
        if _has_dotdot(value):
            raise Refused(f"{label} {value}: '..' is not allowed")
    asked: list[str] = []
    for sid in args.ids:
        if not ID_RE.match(sid):
            raise Refused(f"not a scenario ID: {sid!r}")
        if sid not in asked:
            asked.append(sid)
    if not asked:
        raise Refused("no scenario ID given")
    report = Path(args.report)
    if report.is_symlink():
        raise Refused(f"--report {report} is a symlink")
    root = Path(args.root)
    if root.is_symlink() or not root.is_dir():
        raise Refused(f"--root {root} must be an existing folder (not a symlink)")
    try:
        config = hc.loads(Path(args.config).read_text(encoding="utf-8"))
    except (hc.ConfigError, OSError) as e:
        raise Refused(str(e)) from None
    ids, unparsed = scan(root, config, args.area)
    report.write_text("\n".join(report_lines(asked, ids, unparsed)) + "\n", encoding="utf-8")
    found = sum(1 for s in asked if s in ids)
    print(f"covered {found}/{len(asked)}")
    return 0 if found == len(asked) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="scenario IDs with a test named after them (one shared rule)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="coverage of the given scenario IDs in an area; prints `covered <found>/<asked>`")
    c.add_argument("--config", required=True, help="the harness.json to use")
    c.add_argument("--root", required=True, help="repo root the area folders are relative to")
    c.add_argument("--area", required=True, help="testPublic (nothing else is accepted)")
    c.add_argument("--report", required=True, help="file the report is written to")
    c.add_argument("ids", nargs="*", help="scenario IDs (after --)")
    args = parser.parse_args(argv)
    try:
        return check_main(args)
    except Refused as e:
        print(f"scenario_coverage.py: refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
