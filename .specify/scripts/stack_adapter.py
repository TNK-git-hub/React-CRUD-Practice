#!/usr/bin/env python3
"""Test-runner adapters of the stack profile (.claude/harness.json "stack"): run test files, read their report.

    python3 .specify/scripts/stack_adapter.py summary --report <file> [--expect-files N] [--root R | --config <file>|-]
    python3 -I -B -S -X pycache_prefix=/dev/null/pycache <snapshot>/stack_adapter.py red --config <harness.json> --report-dir <empty dir>
            --log <file> [--timeout S] -- <test file>...

One shape for every runner, from parse_report(runner, report file):
  files        test files in the report
  failedFiles  test files that count as failing. RED (red_check.py) = failedFiles > 0
  loadErrors   tests / files that could not run at all
  failed       failing tests (None when the report does not say)
  passed       passing tests (None when the report does not say)
  names        test names (never printed for hidden tests)
parse_report returns None when there is no report, or it cannot be read.

vitest (stack.runner "vitest", JSON reporter): the rules red_check.py and dispatch.sh used before this module.
  files = testResults; failedFiles = files in status "failed" (a file that fails to load counts: importing a module
  that does not exist yet is a valid RED); loadErrors = failed files without any test result (syntax error, import of
  a module that cannot be found, an error at the top level); failed / passed = numFailedTests / numPassedTests.
pytest (stack.runner "pytest", JUnit XML with junit_family=xunit1, so every <testcase> has its file). Per <testcase>:
  <failure>                                           a failing test; its file is a failed file
  <error message="collection failure"> whose exception is ModuleNotFoundError or ImportError ("cannot import name")
                                                      a load error AND a failed file: the same meaning as vitest's
                                                      "importing a module that does not exist yet" (RED)
  any other <error> (SyntaxError, NameError, a fixture / setup / teardown error)
                                                      a load error only: NOT RED
  <skipped>                                           neither; a <testcase> without any of these: a passing test
The exception of a collection error is the last `E   <Type>: …` line of its text.

run_files(stack, cwd, files, report, env, timeout): runs stack.commands.runFiles in cwd (the package folder) with
{files} and {report} filled in, returns the console output (stdout and stderr interleaved); the report is then read with
parse_report. The runner starts in its own process group, which is killed when it exits (workers left behind cannot
write the report later) and when `timeout` seconds have passed: then the report is deleted, so a report half-written
by a killed run is never read, and the output ends with a "timed out" line.

red_state(runner, report, expected) -> (state, counts): THE RED rule of one package, shared by red_check.py (CI) and
the pod (run.sh, through `red` below):
  not-run     no report, an unreadable one, one that lists no test file, or one that lists fewer files than the
              `expected` test files given to the runner (the runner left some out, e.g. a vitest `include` that does
              not match *.test.tsx: vitest then lists only the files it ran). Checked BEFORE RED: a failing file
              cannot hide one that never ran. Counts, not paths (see Known limits below)
  fail        RED: at least one failed file (is_red)
  load-error  not RED, and some tests could not run at all (pytest only: a vitest load error is a failed file)
  pass        anything else: all tests pass, all skipped / todo, an empty describe (vitest lists those files as
              "passed": checked by hand with the app's vitest on the todo-base branch, outside this repo state)
Known weakness (kept on purpose): with vitest, a test file that does not load for ANY reason (a syntax error, a typo in
an import) is a failed file, hence RED, just like an import of a module that does not exist yet.

red (run.sh, the RED gate of the pod): checks the test files (repo-relative, from the current directory = repo root):
each must be a regular file inside the repo (no symlink on its path, no "." / ".." segment), under pod.testWritable and
matching stack.testFile; then runs them per package (packages order, run_files with --timeout, default
DEFAULT_RED_TIMEOUT) with the report in --report-dir (must exist and be empty: a report from before cannot be read),
appends "## <pkg>: <files>", the runner output and "== <pkg>: N file(s): <state> - <counts>" to --log, and prints
exactly ONE word on stdout:
  failed      RED in at least one package and no package not-run                exit 0
  passed      no package RED, none not-run, no load error                       exit 1
  load-error  no package RED, none not-run, a load error that is not RED        exit 1
  none        a package not-run (a timeout included), no test file, a bad file, a bad --config or --report-dir   exit 2
The caller accepts ONLY the exact word "failed"; anything else (a crash prints nothing) fails the gate. run.sh runs a
copy of this file and harness_config.py taken from BASE_SHA at setup, with -I (no PYTHON* variables, no script folder,
no current folder, no user site-packages on sys.path), -S (no site module: no site-packages, no .pth file is
processed; this file and harness_config.py import only the standard library), -B (no .pyc written) and
pycache_prefix=/dev/null/pycache, a folder that cannot be created (no planted .pyc is read). harness_config.py is
loaded from its exact path next to this file (_load_harness_config), never through sys.path, so nothing else in the
snapshot folder is ever imported; run.sh also refuses a snapshot folder that holds anything but its three regular
files. That guards this adapter only: the runner it starts runs in the working tree, where files git ignores
(node_modules, runner caches) can still change the runner's behaviour; and see the run.sh red_gate block for what a
process running as the same user can still do.

summary (dispatch.sh, hidden tests): prints one line of counts only, never a test name or test content:
"files N, load errors N, tests N fail / N pass". --expect-files M: the number of hidden test files in the folder that
was run (dispatch.sh counts them). When the report has fewer files, the runner never saw some of them (a runner
config that excludes the folder, a wrong file pattern) and the line starts "files N of M expected, K NOT RUN". More
files than M is not an error (the runner may collect other names too). One file is: vitest, one entry of testResults
(a file that fails to load or has no test is one too); pytest, one distinct `file` of the <testcase> elements (a
collection error is a <testcase> of its file; a file without any test has none, so it is NOT RUN).
With M > 0 and every expected file in the report, but no passing and no failing test (all skipped / todo, a name
pattern that matches nothing, only load errors, or counts the report does not give), the line ends ", NO TEST RAN":
a file in the report is not proof that a test of it ran. A count the report does not give (None: a vitest report
without numPassedTests / numFailedTests; the pytest parser always counts its <testcase> elements, so it never gives
None) is printed "?" as before and counts as 0, so it cannot prove a test ran either. NOT RUN takes precedence: a line
with NOT RUN gets no NO TEST RAN (it fails anyway). Without --expect-files, and with M = 0, line and exit code are
unchanged.
Known limits: the check compares counts, not paths, so a file the runner collects besides the expected ones (a
*.spec.ts, a file reported twice) can hide an expected file that did not run. pytest keys a test by the file where the
test function is defined, so tests a hidden file inherits from a class in another file count for that other file
(a false NOT RUN).
summary: exit 0 when nothing failed, 1 on a load error, a failing test, a file not run or NO TEST RAN, 2 when the report is
missing or unreadable, harness.json is invalid, or --expect-files is not a count.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path


def _load_harness_config():
    """harness_config.py from THIS file's folder, by its exact path. This folder is never put on sys.path: in the pod
    it is the RED gate snapshot, and a package folder (harness_config/__init__.py), an extension module
    (harness_config.*.so) or a module named like the stdlib (locale.py) planted there would be imported instead.
    A harness_config already imported from that same file (red_check.py, the tests) is reused, so both see one
    module."""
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

REPORT_SUFFIX = {"vitest": ".json", "pytest": ".xml"}
REPORT_LABEL = {"vitest": "vitest JSON report", "pytest": "pytest JUnit XML report"}
REPORT_SHORT = {"vitest": "JSON report", "pytest": "JUnit XML report"}
IMPORT_ERRORS = ("ModuleNotFoundError", "ImportError")
DEFAULT_RED_TIMEOUT = 600  # seconds for the RED run of one package (run.sh RED_TIMEOUT, red_check.py)
TOKEN_VAR = "CLAUDE_CODE_OAUTH_TOKEN"  # never in the environment of a test runner
E_LINE_RE = re.compile(r"^E\s+([A-Za-z_][\w.]*):")


def _vitest(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        data = {}
    results = data.get("testResults")
    results = results if isinstance(results, list) else []
    files = [r for r in results if isinstance(r, dict)]
    failed_files = [r for r in files if r.get("status") == "failed"]
    names = [a.get("fullName") or a.get("title") or "" for r in files for a in (r.get("assertionResults") or [])
             if isinstance(a, dict)]
    return {
        "files": len(results),
        "failedFiles": len(failed_files),
        "loadErrors": sum(1 for r in failed_files if not (r.get("assertionResults") or [])),
        "failed": data.get("numFailedTests"),
        "passed": data.get("numPassedTests"),
        "names": names,
    }


def exception_type(text: str) -> str:
    """The exception of a pytest error text: its last `E   <Type>:` line (module prefix dropped), or ""."""
    found = [m.group(1) for m in map(E_LINE_RE.match, text.splitlines()) if m]
    return found[-1].rsplit(".", 1)[-1] if found else ""


def is_import_collection_error(error: ET.Element) -> bool:
    return error.get("message") == "collection failure" and exception_type(error.text or "") in IMPORT_ERRORS


def _pytest(path: Path) -> dict | None:
    try:
        root = ET.parse(str(path)).getroot()
    except (OSError, ET.ParseError):
        return None
    if root.tag not in ("testsuites", "testsuite"):
        return None
    files: list[str] = []
    failed_files: set[str] = set()
    load = failed = passed = 0
    names = []
    for tc in root.iter("testcase"):
        f = tc.get("file") or tc.get("classname") or tc.get("name") or "?"
        if f not in files:
            files.append(f)
        names.append(f"{f}::{tc.get('name', '')}")
        tags = [c.tag for c in tc]
        if "failure" in tags:
            failed += 1
            failed_files.add(f)
        errors = [c for c in tc if c.tag == "error"]
        if errors:
            load += 1
            if any(is_import_collection_error(e) for e in errors):
                failed_files.add(f)
        if not {"failure", "error", "skipped"} & set(tags):
            passed += 1
    return {"files": len(files), "failedFiles": len(failed_files), "loadErrors": load, "failed": failed,
            "passed": passed, "names": names}


PARSERS = {"vitest": _vitest, "pytest": _pytest}


def parse_report(runner: str, path: Path) -> dict | None:
    """The common shape of a report of `runner`, or None (no report, unreadable)."""
    return PARSERS[runner](Path(path))


def is_red(report: dict) -> bool:
    """The new tests fail before the code change: at least one failed file (see the module doc per runner)."""
    return report["failedFiles"] > 0


def red_state(runner: str, path: Path, expected: int | None = None) -> tuple:
    """(state, counts) of one package's RED run: not-run | fail | load-error | pass (see the module doc).
    `expected` = the number of test files given to the runner; None = not checked."""
    report = parse_report(runner, path)
    short = REPORT_SHORT[runner]
    if report is None:
        return "not-run", f"no {short}"
    if not report["files"]:
        return "not-run", f"the {short} lists no test file"
    missing = not_run(report, expected)
    if missing:
        return "not-run", (f"the {short} lists {report['files']} of {expected} test files, {missing} NOT RUN "
                           "(left out by the runner's config, e.g. its include pattern?)")
    failed = report["failed"]
    passed = report["passed"]
    counts = (f"files {report['failedFiles']} failed / {report['files']}; tests {'?' if failed is None else failed} "
              f"failed, {'?' if passed is None else passed} passed")
    if runner != "vitest":
        counts += f"; load errors {report['loadErrors']}"
    if is_red(report):
        return "fail", counts
    return ("load-error" if report["loadErrors"] else "pass"), counts


def _kill_group(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run_command(cmd: list, cwd: Path, env: dict, timeout: float | None = None) -> tuple:
    """(output, timed out): `cmd` in its own process group, stdout + stderr in one temporary file (no pipe a leftover
    child could hold open). The group is killed when the command exits or after `timeout` seconds."""
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as log:
        try:
            p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as e:
            return f"cannot start {cmd[0]}: {e}", False
        timed_out = False
        try:
            p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
        _kill_group(p.pid)
        p.wait()
        log.seek(0)
        return log.read(), timed_out


def run_files_timed(stack: dict, cwd: Path, files: list, report: Path, env: dict,
                    timeout: float | None = None) -> tuple:
    """(output, timed out) of stack.commands.runFiles in `cwd` for `files` (relative to cwd), writing `report`.
    On a timeout the report is deleted (never read a report of a killed run)."""
    cmd = hc.command_argv(stack, "runFiles", files=list(files), values={"report": str(report)})
    output, timed_out = run_command(cmd, cwd, env, timeout)
    if timed_out:
        try:
            Path(report).unlink()
        except FileNotFoundError:
            pass
        output += f"\nstack_adapter.py: timed out after {timeout} s: the runner was killed, its report is not read\n"
    return output, timed_out


def run_files(stack: dict, cwd: Path, files: list, report: Path, env: dict, timeout: float | None = None) -> str:
    """Run stack.commands.runFiles in `cwd` for `files` (relative to cwd), writing `report`. Returns the output."""
    return run_files_timed(stack, cwd, files, report, env, timeout)[0]


def group_test_files(config: dict, repo: Path, files: list) -> dict:
    """{package: [file relative to the package]} of repo-relative test files; ValueError on a file that is not a
    regular file of the repo under pod.testWritable matching stack.testFile."""
    areas = hc.get(config, "pod.testWritable")
    test_file = re.compile(config["stack"]["testFile"])
    packages = config["packages"]
    root = repo.resolve()
    by_pkg: dict = {p: [] for p in packages}
    for f in files:
        if not f or any(c in f for c in "\n\r\0") or f.startswith("/"):
            raise ValueError(f"{f!r}: not a repo-relative path")
        parts = f.split("/")
        if any(p in ("", ".", "..") for p in parts):
            raise ValueError(f"{f!r}: empty, '.' or '..' segment")
        if not any(f.startswith(a + "/") for a in areas) or parts[0] not in packages:
            raise ValueError(f"{f!r}: not in a public test area ({hc.as_regex(areas)})")
        if not test_file.search(f):
            raise ValueError(f"{f!r}: not a test file (stack.testFile {test_file.pattern})")
        p = repo / f
        if p.is_symlink() or not p.is_file() or p.resolve() != root.joinpath(*parts):
            raise ValueError(f"{f!r}: not a regular file of the repo (missing, or a symlink on its path)")
        rel = "/".join(parts[1:])
        if rel not in by_pkg[parts[0]]:
            by_pkg[parts[0]].append(rel)
    return {p: fs for p, fs in by_pkg.items() if fs}


def red_main(args: argparse.Namespace) -> int:
    """The `red` command (module doc): prints one word, returns its exit code."""
    def word(w: str, code: int, why: str = "") -> int:
        if why:
            print(f"stack_adapter.py red: {why}", file=sys.stderr)
        print(w)
        return code

    try:
        config = hc.loads(Path(args.config).read_text(encoding="utf-8"))
    except (hc.ConfigError, OSError) as e:
        return word("none", 2, str(e))
    report_dir = Path(args.report_dir)
    if report_dir.is_symlink() or not report_dir.is_dir() or any(report_dir.iterdir()):
        return word("none", 2, f"--report-dir {report_dir} must be an existing, empty folder (not a symlink)")
    try:
        by_pkg = group_test_files(config, Path.cwd(), args.files)
    except ValueError as e:
        return word("none", 2, str(e))
    if not by_pkg:
        return word("none", 2, "no test file given")
    stack = config["stack"]
    runner = stack["runner"]
    env = {k: v for k, v in os.environ.items() if k != TOKEN_VAR}
    states = []
    with open(args.log, "a", encoding="utf-8") as log:
        for pkg, files in by_pkg.items():
            log.write(f"## {pkg}: {' '.join(files)}\n")
            log.flush()
            report = report_dir / f"{pkg}{REPORT_SUFFIX[runner]}"
            output, timed_out = run_files_timed(stack, Path.cwd() / pkg, files, report, env, args.timeout)
            if timed_out:
                state, counts = "not-run", f"timed out after {args.timeout} s"
            else:
                state, counts = red_state(runner, report, len(files))
            log.write(output.rstrip("\n") + "\n")
            log.write(f"== {pkg}: {len(files)} file(s): {state} - {counts}\n")
            log.flush()
            states.append(state)
    if "not-run" in states:
        return word("none", 2)
    if "fail" in states:
        return word("failed", 0)
    if "load-error" in states:
        return word("load-error", 1)
    return word("passed", 1)


def _n(value: object) -> str:
    return "?" if value is None else str(value)


def not_run(report: dict, expected: int | None) -> int:
    """Expected test files the report does not list: 0 without an expectation, or when the report has as many or more."""
    return 0 if expected is None else max(0, expected - report["files"])


def no_test_ran(report: dict, expected: int | None) -> bool:
    """Hidden test files were expected and all reported, yet no test passed or failed (None counts as 0)."""
    return bool(expected) and not not_run(report, expected) and not (report["passed"] or report["failed"])


def summary_line(report: dict, expected: int | None = None) -> str:
    missing = not_run(report, expected)
    files = f"{report['files']} of {expected} expected, {missing} NOT RUN" if missing else str(report["files"])
    return (f"files {files}, load errors {report['loadErrors']}, "
            f"tests {_n(report['failed'])} fail / {_n(report['passed'])} pass"
            + (", NO TEST RAN" if no_test_ran(report, expected) else ""))


def _count(text: str) -> int:
    if not re.fullmatch(r"[0-9]+", text):
        raise argparse.ArgumentTypeError(f"not a file count: {text!r}")
    return int(text)


def _seconds(text: str) -> int:
    if not re.fullmatch(r"[0-9]+", text) or int(text) <= 0:
        raise argparse.ArgumentTypeError(f"not a number of seconds > 0: {text!r}")
    return int(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="test reports of the stack profile")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("summary", help="counts of a report (hidden tests: no names, no content)")
    s.add_argument("--report", required=True, type=Path)
    s.add_argument("--expect-files", type=_count, default=None, metavar="N",
                   help="hidden test files in the folder run: fewer files in the report = NOT RUN, "
                        "no test passed or failed = NO TEST RAN; both exit 1")
    src = s.add_mutually_exclusive_group()
    src.add_argument("--root", type=Path, default=None)
    src.add_argument("--config", default=None, help="a harness.json instead of <root>/.claude/harness.json ('-' = stdin)")
    r = sub.add_parser("red", help="the RED gate of the pod: run new test files, print failed|passed|load-error|none")
    r.add_argument("--config", required=True, help="the harness.json to use (run.sh: the copy taken from BASE_SHA)")
    r.add_argument("--report-dir", required=True, type=Path, help="an existing, empty folder for the reports")
    r.add_argument("--log", required=True, type=Path, help="file the runner output is appended to")
    r.add_argument("--timeout", type=_seconds, default=DEFAULT_RED_TIMEOUT,
                   help=f"seconds per package before the runner is killed (default {DEFAULT_RED_TIMEOUT})")
    r.add_argument("files", nargs="*", help="test files, relative to the repo root (the current folder)")
    args = parser.parse_args(argv)
    if args.command == "red":
        return red_main(args)
    try:
        if args.config == "-":
            config = hc.loads(sys.stdin.read())
        elif args.config is not None:
            config = hc.loads(Path(args.config).read_text(encoding="utf-8"))
        else:
            config = hc.load((args.root or hc.default_root()).resolve())
    except (hc.ConfigError, OSError) as e:
        print(f"stack_adapter.py: {e}", file=sys.stderr)
        return 2
    runner = config["stack"]["runner"]
    report = parse_report(runner, args.report)
    if report is None:
        print(f"stack_adapter.py: no readable {REPORT_LABEL[runner]} at {args.report}", file=sys.stderr)
        return 2
    print(summary_line(report, args.expect_files))
    failed = report["loadErrors"] or report["failed"]
    return 1 if failed or not_run(report, args.expect_files) or no_test_ran(report, args.expect_files) else 0


if __name__ == "__main__":
    sys.exit(main())
