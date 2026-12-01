"""Tests for the hidden-test run of k8s/agents/dispatch.sh: its self-contained block private_package, sourced in bash.

Run: python3 -m unittest discover -s .specify/scripts
TS profile: a fake `pnpm` on PATH logs every call (arguments and folder) and writes a vitest JSON report, so the tests
check the exact command lines dispatch.sh ran before the stack profile (`pnpm exec vitest run <folder>
--passWithNoTests --reporter=default --reporter=json --outputFile.json=<report>`, then `pnpm typecheck:private`) and
the summary line. python-pytest profile: real pytest in a temporary project (skipped without pytest, FAIL with
HARNESS_REQUIRE_PYTEST=1). The hidden folder of these fake projects is called test/hidden.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_stack_adapter as tsa  # noqa: E402  (pytest helpers)

REPO = Path(__file__).resolve().parents[2]
DISPATCH = REPO / "k8s/agents/dispatch.sh"
BASH = shutil.which("bash") or "/bin/bash"
FAKE_PNPM = """#!{python}
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps({{"args": args, "cwd": os.getcwd()}}) + "\\n")
if args[:3] == ["exec", "vitest", "run"]:
    out = [a.split("=", 1)[1] for a in args if a.startswith("--outputFile.json=")]
    report = os.environ.get("FAKE_REPORT")
    if out and report:
        open(out[0], "w").write(report)
    sys.exit(1)
if args == ["typecheck:private"]:
    print(os.environ.get("FAKE_TSC_OUT", ""))
    sys.exit(int(os.environ.get("FAKE_TSC_RC", "0")))
sys.exit(3)
"""
VITEST_REPORT = {"numFailedTests": 1, "numPassedTests": 2, "testResults": [
    {"status": "failed", "assertionResults": [{"status": "failed"}, {"status": "passed"}]},
    {"status": "passed", "assertionResults": [{"status": "passed"}]},
    {"status": "failed", "assertionResults": []},
]}


def vitest_passing(n: int) -> str:
    return json.dumps({"numFailedTests": 0, "numPassedTests": n, "testResults": [
        {"status": "passed", "assertionResults": [{"status": "passed"}]} for _ in range(n)]})


def block(name: str) -> str:
    text = DISPATCH.read_text(encoding="utf-8")
    m = re.search(rf"^# >>> {name}\b.*?$(.*?)^# <<< {name}$", text, re.S | re.M)
    assert m, f"block {name} not found in dispatch.sh"
    return m.group(1)


class PrivatePackageTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.root = self.tmp / "root"
        for rel in (".claude/harness.json", ".specify/scripts/harness_config.py", ".specify/scripts/stack_adapter.py"):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / rel, self.root / rel)
        self.wt = self.tmp / "wt"
        (self.wt / "backend/test/hidden").mkdir(parents=True)
        self.plog = self.tmp / "private.log"
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "pnpm").write_text(FAKE_PNPM.format(python=sys.executable))
        (bin_dir / "pnpm").chmod(0o755)
        self.log = self.tmp / "pnpm.log"
        self.env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                    "FAKE_LOG": str(self.log)}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def set_stack(self, stack: dict) -> None:
        p = self.root / ".claude/harness.json"
        cfg = json.loads(p.read_text())
        cfg["stack"] = stack
        p.write_text(json.dumps(cfg))

    def run_block(self, pkg: str = "backend", env: dict | None = None) -> tuple[int, str]:
        script = (f"set -euo pipefail\n{block('private_package')}\n"
                  f'sum="$(private_package "$1" "$2" "$3" test/hidden "$4")" && rc=0 || rc=$?\n'
                  'echo "$sum"; echo "rc=$rc"\n')
        r = subprocess.run([BASH, "-c", script, "x", str(self.root), str(self.wt), pkg, str(self.plog)],
                           env={**self.env, **(env or {})}, capture_output=True, text=True)
        lines = r.stdout.strip().splitlines()
        self.assertTrue(lines and lines[-1].startswith("rc="), r.stdout + r.stderr)
        return int(lines[-1][3:]), "\n".join(lines[:-1])

    def calls(self) -> list:
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_ts_command_lines_are_the_same_as_before(self) -> None:
        code, out = self.run_block(env={"FAKE_REPORT": json.dumps(VITEST_REPORT)})
        calls = self.calls()
        self.assertEqual([c["cwd"] for c in calls], [str(self.wt / "backend")] * 2)
        self.assertEqual(calls[0]["args"], ["exec", "vitest", "run", "test/hidden", "--passWithNoTests",
                                            "--reporter=default", "--reporter=json",
                                            f"--outputFile.json={self.wt}/private-backend.json"])
        self.assertEqual(calls[1]["args"], ["typecheck:private"])
        # the line dispatch.sh printed before: private_summary + ", type errors 0"
        self.assertEqual(out, "files 3, load errors 1, tests 1 fail / 2 pass, type errors 0")
        self.assertEqual(code, 1)

    def test_ts_all_pass(self) -> None:
        ok = {"numFailedTests": 0, "numPassedTests": 1,
              "testResults": [{"status": "passed", "assertionResults": [{"status": "passed"}]}]}
        self.assertEqual(self.run_block(env={"FAKE_REPORT": json.dumps(ok)}),
                         (0, "files 1, load errors 0, tests 0 fail / 1 pass, type errors 0"))

    def test_ts_type_errors_are_counted(self) -> None:
        ok = {"numFailedTests": 0, "numPassedTests": 1,
              "testResults": [{"status": "passed", "assertionResults": [{"status": "passed"}]}]}
        tsc = "a.test.ts(1,1): error TS2304: x\nb.test.ts(2,1): error TS2322: y\n"
        self.assertEqual(self.run_block(env={"FAKE_REPORT": json.dumps(ok), "FAKE_TSC_OUT": tsc, "FAKE_TSC_RC": "2"}),
                         (1, "files 1, load errors 0, tests 0 fail / 1 pass, type errors 2"))
        self.assertEqual(self.run_block(env={"FAKE_REPORT": json.dumps(ok), "FAKE_TSC_RC": "2"})[1],
                         "files 1, load errors 0, tests 0 fail / 1 pass, typecheck failed (no TS errors parsed)")

    def test_ts_no_report(self) -> None:
        self.assertEqual(self.run_block(), (1, "no vitest report (vitest crashed), type errors 0"))

    def test_no_typecheck_when_the_profile_has_none(self) -> None:
        stack = json.loads((REPO / ".claude/stacks/ts-pnpm-vitest.json").read_text())
        stack["commands"]["privateTypecheck"] = None
        self.set_stack(stack)
        ok = {"numFailedTests": 0, "numPassedTests": 1,
              "testResults": [{"status": "passed", "assertionResults": [{"status": "passed"}]}]}
        self.assertEqual(self.run_block(env={"FAKE_REPORT": json.dumps(ok)}),
                         (0, "files 1, load errors 0, tests 0 fail / 1 pass"))
        self.assertEqual([c["args"][0] for c in self.calls()], ["exec"])

    def test_counts_only_no_test_names_or_content(self) -> None:
        report = {"numFailedTests": 1, "numPassedTests": 0, "testResults": [{"status": "failed", "assertionResults": [
            {"status": "failed", "fullName": "ABC-001-S1 secret scenario name", "failureMessages": ["expect secret"]}]}]}
        _, out = self.run_block(env={"FAKE_REPORT": json.dumps(report)})
        self.assertNotIn("secret", out)

    def test_pytest_profile(self) -> None:
        tsa.require_pytest(self)
        self.set_stack(json.loads((REPO / ".claude/stacks/python-pytest.json").read_text()))
        tsa.write_project(self.wt / "api")
        hidden = self.wt / "api/test/hidden"
        hidden.mkdir(parents=True)
        (hidden / "abc_003_test.py").write_text(tsa.TEST_BODIES["pass"])
        (hidden / "abc_004_test.py").write_text(tsa.TEST_BODIES["assertion"])
        (hidden / "abc_005_test.py").write_text(tsa.TEST_BODIES["missing-module"])
        self.env = tsa.python3_shim(self.tmp) | {"FAKE_LOG": str(self.log)}
        code, out = self.run_block("api")
        self.assertEqual((code, out), (1, "files 3, load errors 1, tests 1 fail / 1 pass"))
        self.assertTrue((self.wt / "private-api.xml").is_file())
        self.assertEqual(self.calls(), [])  # no pnpm, no typecheck (privateTypecheck null)
        self.assertEqual(tsa.files_written(self.wt / "api"), [])

    # ---- F1: private_package counts the hidden test files of the folder; a report with fewer is NOT RUN ----
    def add_hidden(self, *rels: str, pkg: str = "backend") -> None:
        for rel in rels:
            p = self.wt / pkg / "test/hidden" / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("// hidden\n")

    def test_ts_zero_of_n_files_fails(self) -> None:
        # the Vitest config excludes the folder: --passWithNoTests writes an empty report
        self.add_hidden("ABC-001.test.ts", "ABC-002.test.ts", "ABC-003.test.tsx")
        self.assertEqual(self.run_block(env={"FAKE_REPORT": vitest_passing(0)}),
                         (1, "files 0 of 3 expected, 3 NOT RUN, load errors 0, tests 0 fail / 0 pass, type errors 0"))

    def test_ts_fewer_files_than_expected_fails(self) -> None:
        self.add_hidden("ABC-001.test.ts", "ABC-002.test.ts", "ABC-003.test.ts")
        self.assertEqual(self.run_block(env={"FAKE_REPORT": vitest_passing(2)}),
                         (1, "files 2 of 3 expected, 1 NOT RUN, load errors 0, tests 0 fail / 2 pass, type errors 0"))

    def test_ts_exact_match_passes_with_the_line_as_before(self) -> None:
        self.add_hidden("ABC-001.test.ts", "ABC-002.test.ts")
        self.assertEqual(self.run_block(env={"FAKE_REPORT": vitest_passing(2)}),
                         (0, "files 2, load errors 0, tests 0 fail / 2 pass, type errors 0"))

    def test_only_test_files_outside_stale_are_expected(self) -> None:
        # stack.testFile decides (not *.spec.ts, not helpers); sub folders count; _stale/ never does
        self.add_hidden("ABC-001.test.ts", "nested/ABC-002.test.tsx", "helper.ts", "fixtures/data.json",
                        "ABC-009.spec.ts", "_stale/ABC-004.test.ts")
        self.assertEqual(self.run_block(env={"FAKE_REPORT": vitest_passing(2)})[0], 0)
        self.assertEqual(self.run_block(env={"FAKE_REPORT": vitest_passing(1)}),
                         (1, "files 1 of 2 expected, 1 NOT RUN, load errors 0, tests 0 fail / 1 pass, type errors 0"))

    def test_folder_without_test_files_still_passes(self) -> None:
        # this package has no hidden test file (the other one may): nothing expected, a pass as before
        self.add_hidden("helper.ts", "_stale/ABC-004.test.ts")
        self.assertEqual(self.run_block(env={"FAKE_REPORT": vitest_passing(0)}),
                         (0, "files 0, load errors 0, tests 0 fail / 0 pass, type errors 0"))

    def test_not_run_line_has_counts_only(self) -> None:
        self.add_hidden("ABC-001-secret.test.ts", "ABC-002-secret.test.ts")
        _, out = self.run_block(env={"FAKE_REPORT": vitest_passing(0)})
        self.assertNotIn("secret", out)
        self.assertNotIn("ABC-00", out)

    def test_pytest_profile_folder_ignored_by_the_config(self) -> None:
        tsa.require_pytest(self)
        self.set_stack(json.loads((REPO / ".claude/stacks/python-pytest.json").read_text()))
        tsa.write_project(self.wt / "api")
        (self.wt / "api/pyproject.toml").write_text(tsa.PYPROJECT.replace(
            # pytest makes an --ignore-glob absolute against the folder it runs in (the package), so no leading */
            'addopts = "--strict-markers"', 'addopts = "--strict-markers --ignore-glob=test/hidden/*"'))
        hidden = self.wt / "api/test/hidden"
        hidden.mkdir(parents=True)
        (hidden / "abc_003_test.py").write_text(tsa.TEST_BODIES["pass"])
        (hidden / "abc_004_test.py").write_text(tsa.TEST_BODIES["assertion"])
        self.env = tsa.python3_shim(self.tmp) | {"FAKE_LOG": str(self.log)}
        self.assertEqual(self.run_block("api"),
                         (1, "files 0 of 2 expected, 2 NOT RUN, load errors 0, tests 0 fail / 0 pass"))

    # ---- F1 follow-up: every file reported but no test ran; a count that is not an integer fails closed ----
    def test_ts_all_skipped_is_no_test_ran(self) -> None:
        # it.skip / describe.skipIf / a testNamePattern: the files are in the report, no test passed or failed
        self.add_hidden("ABC-001.test.ts", "ABC-002.test.ts")
        skipped = {"numFailedTests": 0, "numPassedTests": 0, "numPendingTests": 2, "testResults": [
            {"status": "skipped", "assertionResults": [{"status": "skipped"}]} for _ in range(2)]}
        self.assertEqual(self.run_block(env={"FAKE_REPORT": json.dumps(skipped)}),
                         (1, "files 2, load errors 0, tests 0 fail / 0 pass, NO TEST RAN, type errors 0"))

    def fake_grep(self, out: str) -> dict:
        """A `grep` that, for the count (`grep -cE -- <regex>`), prints `out` and exits 2; any other call is real grep."""
        real = shutil.which("grep")
        bin_dir = self.tmp / "grepbin"
        bin_dir.mkdir(exist_ok=True)
        (bin_dir / "grep").write_text(
            f'#!/bin/sh\nif [ "$1" = "-cE" ]; then printf "$FAKE_GREP_OUT"; exit 2; fi\nexec "{real}" "$@"\n')
        (bin_dir / "grep").chmod(0o755)
        return {"PATH": f"{bin_dir}{os.pathsep}{self.env['PATH']}", "FAKE_GREP_OUT": out}

    def test_count_not_an_integer_fails_closed(self) -> None:
        # before: "${expect:-0}" turned an empty count into "nothing expected" and the package could PASS
        self.add_hidden("ABC-001-secret.test.ts")
        for out in ("", "x", "1\\n2", "-1"):
            with self.subTest(out=out):
                env = self.fake_grep(out) | {"FAKE_REPORT": vitest_passing(1)}
                self.assertEqual(self.run_block(env=env), (1, "hidden test files could not be counted"))
                self.assertEqual(self.calls(), [])  # neither the runner nor the typecheck ran
        self.assertNotIn("secret", self.plog.read_text())

    def test_test_file_regex_starting_with_a_dash(self) -> None:
        # `grep -cE -- <regex>`: a regex that starts with "-" is the pattern, not an option of grep
        stack = json.loads((REPO / ".claude/stacks/ts-pnpm-vitest.json").read_text())
        stack["testFile"] = r"-x\.test\.ts$"
        self.set_stack(stack)
        self.add_hidden("ABC-001-x.test.ts", "ABC-002-x.test.ts", "ABC-003.test.ts")
        self.assertEqual(self.run_block(env={"FAKE_REPORT": vitest_passing(1)}),
                         (1, "files 1 of 2 expected, 1 NOT RUN, load errors 0, tests 0 fail / 1 pass, type errors 0"))


class RunPrivateSourceTest(unittest.TestCase):
    """What run_private takes from the profile (read from the script: it needs git, gh and a PR to run)."""

    def test_install_and_test_files_come_from_the_profile(self) -> None:
        text = DISPATCH.read_text(encoding="utf-8")
        body = re.search(r"^run_private\(\) \{$(.*?)^\}$", text, re.S | re.M).group(1)
        self.assertIn("harness_config.py\" argv install", body)
        self.assertIn("get testFile --regex", body)
        self.assertIn('private_package "$ROOT" "$wt" "$pkg" "$sub" "$plog"', body)
        for old in ("pnpm install", "vitest run", "typecheck:private", "*.test.ts"):
            self.assertNotIn(old, body)


class RunPrivateNoHiddenFilesTest(unittest.TestCase):
    """run_private with no hidden test file on this machine: SKIPPED before any git / gh call, never PASS or FAIL."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.root = self.tmp / "root"
        for rel in (".claude/harness.json", ".specify/scripts/harness_config.py"):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / rel, self.root / rel)
        cfg = json.loads((self.root / ".claude/harness.json").read_text())
        cfg["areas"]["testPrivate"] = [f"{p}/test/hidden" for p in cfg["packages"]]
        (self.root / ".claude/harness.json").write_text(json.dumps(cfg))
        self.folders = cfg["areas"]["testPrivate"]
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        self.log = self.tmp / "calls.log"
        for prog in ("gh", "git"):
            (bin_dir / prog).write_text(f'#!/bin/sh\necho "{prog} $*" >> "{self.log}"\nexit 1\n')
            (bin_dir / prog).chmod(0o755)
        self.env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_private(self) -> str:
        body = re.search(r"^run_private\(\) \{$.*?^\}$", DISPATCH.read_text(encoding="utf-8"), re.S | re.M).group(0)
        script = (f'set -euo pipefail\nROOT="$1"; DIR="$1/k8s/agents"; JOB_ID=t\n{body}\n'
                  'run_private "$2" || echo "PRIVATE: SKIPPED (error while running hidden tests)"\n')
        r = subprocess.run([BASH, "-c", script, "x", str(self.root), "https://example.invalid/pull/1"],
                           env=self.env, capture_output=True, text=True)
        return r.stdout.strip()

    def test_no_hidden_folder(self) -> None:
        self.assertEqual(self.run_private(), "PRIVATE: SKIPPED (no hidden tests on this machine)")
        self.assertFalse(self.log.exists())

    def test_only_stale_and_helper_files(self) -> None:
        for d in self.folders:
            (self.root / d / "_stale").mkdir(parents=True)
            (self.root / d / "_stale/ABC-001.test.ts").write_text("// quarantined\n")
            (self.root / d / "helper.ts").write_text("// not a test file\n")
        self.assertEqual(self.run_private(), "PRIVATE: SKIPPED (no hidden tests on this machine)")
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
