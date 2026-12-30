"""Tests of the RED gate shared by the pod and CI: stack_adapter.red_state / run_files / `red`, and the red_gate block of
k8s/agents/run.sh (snapshot from BASE_SHA, python isolation, exact word "failed").

Run: python3 -m unittest discover -s .specify/scripts
No real vitest or pytest runs here: a fake `pnpm` (ts-pnpm-vitest profile) or a fake `python3` (python-pytest profile)
on PATH writes the report from a marker line in each test file (`FAKE: fail|pass|skip|load-error|exclude|no-report|
sleep|syntax-error`). What the fake writes for skip / exclude is what the app's pinned vitest was seen to write: an
all-skipped file is listed with status "passed"; a file the config's include leaves out is not listed at all.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_config as hc  # noqa: E402
import red_check  # noqa: E402
import stack_adapter as sa  # noqa: E402
from test_run_gates import USERS_STUB  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = Path(__file__).resolve().parent
RUN_SH = REPO / "k8s/agents/run.sh"
BASH = shutil.which("bash") or "/bin/bash"
TS_STACK = json.loads((REPO / ".claude/stacks/ts-pnpm-vitest.json").read_text(encoding="utf-8"))
TS_STACK["commands"]["lintFile"]["package"] = "web"  # the fixtures use the packages api / web
PY_STACK = json.loads((REPO / ".claude/stacks/python-pytest.json").read_text(encoding="utf-8"))
CONFIG = {
    "version": 2,
    "packages": ["api", "web"],
    "areas": {"src": ["api/src", "web/src", "web/public"], "testPublic": ["api/test/public", "web/test/public"],
              "testE2e": ["web/test/e2e"], "testPrivate": ["api/test/private"]},
    "stack": TS_STACK,
}
PY_CONFIG = {**CONFIG, "stack": PY_STACK}
FAIL = "// FAKE: fail\n"
PASS = "// FAKE: pass\n"
SKIP = "// FAKE: skip\n"
LOAD_ERROR = "// FAKE: load-error\n"
EXCLUDE = "// FAKE: exclude\n"
NO_REPORT = "// FAKE: no-report\n"
SLEEP = "// FAKE: sleep\n"

# A worker of the fake runner (same process group) writes a RED report LATE: a timed-out or finished run must not
# leave it alive. Delay in seconds, then the report path and text.
LATE_WRITER = "import sys, time; time.sleep(float(sys.argv[1])); open(sys.argv[2], 'w').write(sys.argv[3])"

FAKE_PNPM = r'''#!{python}
# Fake pnpm: `pnpm exec vitest run <files> ... --outputFile.json=<report>` writes a vitest JSON report from markers.
import json, os, subprocess, sys, time
from pathlib import Path
args = sys.argv[1:]
log = os.environ.get("FAKE_RUNNER_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps({{"args": args, "cwd": os.getcwd(),
                            "token": "CLAUDE_CODE_OAUTH_TOKEN" in os.environ}}) + "\n")
if args[:3] != ["exec", "vitest", "run"]:
    print("fake pnpm: unexpected command", args)
    sys.exit(3)
files = [a for a in args[3:] if not a.startswith("--")]
report = [a.split("=", 1)[1] for a in args if a.startswith("--outputFile.json=")][0]
results = []
for f in files:
    text = Path(f).read_text() if Path(f).is_file() else ""
    if "FAKE: no-report" in text:
        print("Error: no report written")
        sys.exit(1)
    if "FAKE: sleep" in text:
        red = json.dumps({{"testResults": [{{"name": f, "status": "failed", "assertionResults": [{{"status": "failed"}}]}}]}})
        subprocess.Popen([sys.executable, "-c", {late!r}, os.environ.get("FAKE_LATE", "2.5"), report, red])
        print("hanging", flush=True)
        time.sleep(60)
        sys.exit(1)
    if "FAKE: exclude" in text:
        continue  # left out by the config's include: vitest does not list it
    if "FAKE: load-error" in text:
        results.append({{"name": f, "status": "failed", "message": "Failed to load url ../src/x", "assertionResults": []}})
    elif "FAKE: skip" in text:
        results.append({{"name": f, "status": "passed", "assertionResults": [{{"status": "skipped"}}, {{"status": "todo"}}]}})
    elif "FAKE: fail" in text:
        results.append({{"name": f, "status": "failed", "assertionResults": [{{"status": "failed"}}]}})
    else:
        results.append({{"name": f, "status": "passed", "assertionResults": [{{"status": "passed"}}]}})
tests = [a["status"] for r in results for a in r["assertionResults"]]
Path(report).write_text(json.dumps({{"numFailedTests": tests.count("failed"), "numPassedTests": tests.count("passed"),
                                     "testResults": results}}))
print("fake vitest ran", files)
sys.exit(1 if "failed" in [r["status"] for r in results] else 0)
'''

FAKE_PYTHON3 = r'''#!{python}
# Fake python3 for the python-pytest profile's runFiles: writes a JUnit XML report (xunit1) from markers.
import sys
from pathlib import Path
args = sys.argv[1:]
report = [a.split("=", 1)[1] for a in args if a.startswith("--junitxml=")][0]
cases = []
for f in [a for a in args if a.endswith("_test.py") and "=" not in a and not a.startswith("-")]:
    text = Path(f).read_text()
    if "FAKE: syntax-error" in text:
        cases.append(f'<testcase classname="x" name="x" file="{{f}}"><error message="collection failure">'
                     'E   SyntaxError: invalid syntax</error></testcase>')
    elif "FAKE: fail" in text:
        cases.append(f'<testcase classname="x" name="test_x" file="{{f}}"><failure message="assert">x</failure></testcase>')
    else:
        cases.append(f'<testcase classname="x" name="test_x" file="{{f}}"/>')
Path(report).write_text("<testsuites><testsuite>" + "".join(cases) + "</testsuite></testsuites>")
'''


def write_exe(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def write_files(root: Path, files: dict) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


class Project:
    """A repo folder with test files, a harness.json, a fake runner on PATH; runs `stack_adapter.py red` in it."""

    def __init__(self, tmp: Path, config: dict = CONFIG) -> None:
        self.tmp = tmp
        self.root = tmp / "repo"
        self.root.mkdir()
        self.config = tmp / "harness.json"
        self.config.write_text(json.dumps(config))
        self.log = tmp / "red.txt"
        self.runner_log = tmp / "runner.jsonl"
        bin_dir = tmp / "bin"
        write_exe(bin_dir / "pnpm", FAKE_PNPM.format(python=sys.executable, late=LATE_WRITER))
        if config["stack"]["runner"] == "pytest":
            write_exe(bin_dir / "python3", FAKE_PYTHON3.format(python=sys.executable))
        self.env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                    "FAKE_RUNNER_LOG": str(self.runner_log)}
        self.env.pop(sa.TOKEN_VAR, None)
        self.n = 0

    def write(self, files: dict) -> None:
        write_files(self.root, files)

    def report_dir(self) -> Path:
        self.n += 1
        d = self.tmp / f"reports-{self.n}"
        d.mkdir()
        return d

    def red(self, *files: str, timeout: int | None = None, report_dir: Path | None = None,
            env: dict | None = None) -> tuple:
        """(exit code, stdout, stderr) of `python3 -I -B stack_adapter.py red ... -- files` in the repo folder."""
        self.last_report_dir = report_dir or self.report_dir()
        cmd = [sys.executable, "-I", "-B", str(SCRIPTS / "stack_adapter.py"), "red", "--config", str(self.config),
               "--report-dir", str(self.last_report_dir), "--log", str(self.log)]
        cmd += ["--timeout", str(timeout)] if timeout else []
        r = subprocess.run(cmd + ["--", *files], cwd=self.root, env={**self.env, **(env or {})},
                           capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout, r.stderr

    def calls(self) -> list:
        if not self.runner_log.exists():
            return []
        return [json.loads(line) for line in self.runner_log.read_text().splitlines()]


class TmpCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()

    def tearDown(self) -> None:
        self._tmp.cleanup()


class RedStateTest(TmpCase):
    """stack_adapter.red_state: the one rule of red_check.py and the pod."""

    def report(self, results: list, runner: str = "vitest") -> Path:
        p = self.tmp / "r.json"
        p.write_text(json.dumps({"numFailedTests": 0, "numPassedTests": 0, "testResults": results}))
        return p

    def test_fewer_files_than_expected_is_not_run_even_with_a_failed_file(self) -> None:
        # bug caught: a failing .test.ts hides a .test.tsx that the vitest include left out (it never runs anywhere)
        p = self.report([{"status": "failed", "assertionResults": [{"status": "failed"}]}])
        state, counts = sa.red_state("vitest", p, expected=2)
        self.assertEqual(state, "not-run")
        self.assertIn("lists 1 of 2 test files, 1 NOT RUN", counts)

    def test_as_many_files_as_expected_is_judged_as_before(self) -> None:
        p = self.report([{"status": "failed", "assertionResults": [{"status": "failed"}]},
                         {"status": "passed", "assertionResults": [{"status": "passed"}]}])
        self.assertEqual(sa.red_state("vitest", p, expected=2)[0], "fail")
        self.assertEqual(sa.red_state("vitest", p)[0], "fail")  # no expectation: not checked

    def test_all_skipped_file_is_listed_and_passes(self) -> None:
        # what the pinned vitest writes for an all-skipped / todo file: listed, status passed -> not RED
        p = self.report([{"status": "passed", "assertionResults": [{"status": "skipped"}, {"status": "todo"}]}])
        self.assertEqual(sa.red_state("vitest", p, expected=1)[0], "pass")

    def test_vitest_load_error_is_red_known_weakness(self) -> None:
        # D6, kept on purpose: any file that does not load (a syntax error too) is a failed file, hence RED
        p = self.report([{"status": "failed", "assertionResults": []}])
        self.assertEqual(sa.red_state("vitest", p, expected=1)[0], "fail")

    def test_missing_and_empty_report_are_not_run(self) -> None:
        self.assertEqual(sa.red_state("vitest", self.tmp / "none.json", 1), ("not-run", "no JSON report"))
        self.assertEqual(sa.red_state("vitest", self.report([]), 1),
                         ("not-run", "the JSON report lists no test file"))

    def test_pytest_syntax_error_is_a_load_error_not_red(self) -> None:
        p = self.tmp / "r.xml"
        p.write_text('<testsuites><testsuite><testcase classname="x" name="x" file="t/a_test.py">'
                     '<error message="collection failure">E   SyntaxError: bad</error></testcase>'
                     '</testsuite></testsuites>')
        self.assertEqual(sa.red_state("pytest", p, 1)[0], "load-error")

    def test_red_check_uses_the_shared_rule(self) -> None:
        p = self.report([{"status": "failed", "assertionResults": [{"status": "failed"}]}])
        self.assertEqual(red_check.read_report("vitest", p, 2), sa.red_state("vitest", p, 2))
        self.assertEqual(red_check.read_report("vitest", p, 2)[0], "not-run")

    def test_red_check_default_runner_passes_the_timeout(self) -> None:
        # bug caught: CI's red-check without a timeout hangs until the job limit on a test that never ends
        with mock.patch.object(sa, "run_files", return_value="out") as run:
            red_check.profile_runner(TS_STACK)(self.tmp, "api", ["test/public/a.test.ts"], self.tmp / "r.json", {})
        self.assertEqual(run.call_args.kwargs.get("timeout"), sa.DEFAULT_RED_TIMEOUT)
        self.assertEqual(sa.DEFAULT_RED_TIMEOUT, 600)


class RunCommandTest(TmpCase):
    """stack_adapter.run_command / run_files_timed: process group, timeout, report of a killed run."""

    def script(self, body: str) -> list:
        p = self.tmp / "cmd.py"
        p.write_text(body)
        return [sys.executable, str(p)]

    def late_child(self, marker: Path, delay: float) -> str:
        return (f"import subprocess, sys\nsubprocess.Popen([sys.executable, '-c', {LATE_WRITER!r}, '{delay}', "
                f"{str(marker)!r}, 'late'])\n")

    def test_timeout_kills_the_whole_process_group(self) -> None:
        marker = self.tmp / "late.txt"
        cmd = self.script(self.late_child(marker, 2.5) + "import time\nprint('started', flush=True)\ntime.sleep(60)\n")
        t0 = time.monotonic()
        out, timed_out = sa.run_command(cmd, self.tmp, dict(os.environ), timeout=1)
        self.assertTrue(timed_out)
        self.assertLess(time.monotonic() - t0, 20)
        self.assertIn("started", out)
        time.sleep(3)
        self.assertFalse(marker.exists(), "a worker of the killed runner wrote after the timeout")

    def test_leftover_children_are_killed_when_the_runner_exits(self) -> None:
        marker = self.tmp / "late.txt"
        out, timed_out = sa.run_command(self.script(self.late_child(marker, 1.5)), self.tmp, dict(os.environ),
                                        timeout=30)
        self.assertFalse(timed_out)
        time.sleep(2.5)
        self.assertFalse(marker.exists(), "a worker left behind by the runner wrote after it exited")

    def test_report_of_a_timed_out_run_is_deleted(self) -> None:
        report = self.tmp / "r.json"
        writer = self.tmp / "w.py"
        writer.write_text("import sys, time\nopen(sys.argv[1], 'w').write('{\"testResults\": [{\"status\": \"failed\"}]}')"
                          "\ntime.sleep(60)\n")
        stack = json.loads(json.dumps(TS_STACK))
        stack["commands"]["runFiles"] = [sys.executable, str(writer), "{report}", "{files}"]
        out, timed_out = sa.run_files_timed(stack, self.tmp, ["a.test.ts"], report, dict(os.environ), timeout=1)
        self.assertTrue(timed_out)
        self.assertFalse(report.exists())
        self.assertIn("timed out after 1 s", out)

    def test_runner_that_cannot_start(self) -> None:
        out, timed_out = sa.run_command([str(self.tmp / "no-such-program")], self.tmp, dict(os.environ))
        self.assertTrue(out.startswith("cannot start "))
        self.assertFalse(timed_out)


class RedCliTest(TmpCase):
    """`stack_adapter.py red`: exactly one word on stdout, the expected-files check, bad input fails closed."""

    def setUp(self) -> None:
        super().setUp()
        self.p = Project(self.tmp)

    def assertWord(self, result: tuple, word: str, code: int) -> None:
        rc, out, err = result
        self.assertEqual((out, rc), (word + "\n", code), err)

    def test_failing_test_is_failed(self) -> None:
        self.p.write({"api/test/public/a.test.ts": FAIL})
        self.assertWord(self.p.red("api/test/public/a.test.ts"), "failed", 0)
        log = self.p.log.read_text()
        self.assertIn("## api: test/public/a.test.ts\n", log)
        self.assertIn("fake vitest ran", log)
        self.assertIn("== api: 1 file(s): fail - files 1 failed / 1", log)
        self.assertEqual([(c["args"][:4], Path(c["cwd"])) for c in self.p.calls()],
                         [(["exec", "vitest", "run", "test/public/a.test.ts"], self.p.root / "api")])

    def test_passing_and_all_skipped_tests_are_passed(self) -> None:
        self.p.write({"api/test/public/a.test.ts": PASS, "api/test/public/s.test.ts": SKIP})
        self.assertWord(self.p.red("api/test/public/a.test.ts"), "passed", 1)
        self.assertWord(self.p.red("api/test/public/s.test.ts"), "passed", 1)

    def test_failing_file_with_an_excluded_file_is_none(self) -> None:
        # the pinned vitest lists only 1 of the 2 files (exit 1): before, this was RED and the .tsx never ran
        self.p.write({"api/test/public/a.test.ts": FAIL, "api/test/public/b.test.tsx": EXCLUDE})
        self.assertWord(self.p.red("api/test/public/a.test.ts", "api/test/public/b.test.tsx"), "none", 2)
        self.assertIn("lists 1 of 2 test files, 1 NOT RUN", self.p.log.read_text())

    def test_excluded_file_alone_is_none(self) -> None:
        # the pinned vitest: testResults empty, exit 0 (the same as a path that matches no file)
        self.p.write({"api/test/public/b.test.tsx": EXCLUDE})
        self.assertWord(self.p.red("api/test/public/b.test.tsx"), "none", 2)

    def test_one_package_without_report_is_none_even_if_another_fails(self) -> None:
        self.p.write({"api/test/public/a.test.ts": FAIL, "web/test/public/b.test.ts": NO_REPORT})
        self.assertWord(self.p.red("api/test/public/a.test.ts", "web/test/public/b.test.ts"), "none", 2)
        self.assertEqual([Path(c["cwd"]).name for c in self.p.calls()], ["api", "web"])

    def test_one_failing_package_among_passing_ones_is_failed(self) -> None:
        self.p.write({"api/test/public/a.test.ts": PASS, "web/test/public/b.test.ts": FAIL})
        self.assertWord(self.p.red("web/test/public/b.test.ts", "api/test/public/a.test.ts"), "failed", 0)

    def test_vitest_load_error_is_failed_known_weakness(self) -> None:
        self.p.write({"api/test/public/a.test.ts": LOAD_ERROR})
        self.assertWord(self.p.red("api/test/public/a.test.ts"), "failed", 0)

    def test_pytest_syntax_error_is_load_error(self) -> None:
        (self.tmp / "py").mkdir()
        p = Project(self.tmp / "py", PY_CONFIG)
        p.write({"api/test/public/abc_001_test.py": "# FAKE: syntax-error\n",
                 "api/test/public/abc_002_test.py": "# FAKE: fail\n"})
        self.assertWord(p.red("api/test/public/abc_001_test.py"), "load-error", 1)
        self.assertWord(p.red("api/test/public/abc_002_test.py"), "failed", 0)

    def test_timeout_is_none_and_the_late_report_is_never_read(self) -> None:
        self.p.write({"api/test/public/a.test.ts": SLEEP})
        t0 = time.monotonic()
        self.assertWord(self.p.red("api/test/public/a.test.ts", timeout=1), "none", 2)
        self.assertLess(time.monotonic() - t0, 20)
        self.assertIn("== api: 1 file(s): not-run - timed out after 1 s", self.p.log.read_text())
        time.sleep(3)
        self.assertEqual(list(self.p.last_report_dir.iterdir()), [], "the runner's worker wrote its report late")

    def test_report_dir_that_is_not_empty_is_none_without_running(self) -> None:
        # bug caught: a report left from before (or planted) would be read as this run's result
        self.p.write({"api/test/public/a.test.ts": PASS})
        d = self.p.report_dir()
        (d / "api.json").write_text(json.dumps({"testResults": [{"status": "failed"}]}))
        self.assertWord(self.p.red("api/test/public/a.test.ts", report_dir=d), "none", 2)
        self.assertEqual(self.p.calls(), [])

    def test_report_dir_symlink_or_missing_is_none(self) -> None:
        self.p.write({"api/test/public/a.test.ts": FAIL})
        link = self.tmp / "link"
        link.symlink_to(self.p.report_dir())
        self.assertWord(self.p.red("api/test/public/a.test.ts", report_dir=link), "none", 2)
        self.assertWord(self.p.red("api/test/public/a.test.ts", report_dir=self.tmp / "missing"), "none", 2)
        self.assertEqual(self.p.calls(), [])

    def test_bad_files_are_none_without_running(self) -> None:
        self.p.write({"api/test/public/a.test.ts": FAIL, "api/src/x.test.ts": FAIL, "api/test/public/helper.ts": FAIL,
                      "outside/a.test.ts": FAIL})
        (self.p.root / "api/test/public/link.test.ts").symlink_to(self.p.root / "api/src/x.test.ts")
        (self.p.root / "api/test/public/dir").symlink_to(self.p.root / "outside", target_is_directory=True)
        bad = ["api/test/public/../../api/src/x.test.ts", "api/src/x.test.ts", "api/test/public/helper.ts",
               "api/test/public/missing.test.ts", "api/test/public/link.test.ts", "api/test/public/dir/a.test.ts",
               str(self.p.root / "api/test/public/a.test.ts"), "./api/test/public/a.test.ts",
               "api/test/public//a.test.ts", "web/test/public/a.test.ts"]
        for f in bad:
            with self.subTest(f):
                # even next to a valid failing file: one bad file fails the whole run
                self.assertWord(self.p.red("api/test/public/a.test.ts", f), "none", 2)
        self.assertEqual(self.p.calls(), [])

    def test_no_file_is_none(self) -> None:
        self.assertWord(self.p.red(), "none", 2)

    def test_bad_config_is_none(self) -> None:
        self.p.write({"api/test/public/a.test.ts": FAIL})
        self.p.config.write_text("{}")
        self.assertWord(self.p.red("api/test/public/a.test.ts"), "none", 2)

    def test_bad_timeout_prints_nothing(self) -> None:
        self.p.write({"api/test/public/a.test.ts": FAIL})
        r = subprocess.run([sys.executable, "-I", "-B", str(SCRIPTS / "stack_adapter.py"), "red", "--config",
                            str(self.p.config), "--report-dir", str(self.p.report_dir()), "--log", str(self.p.log),
                            "--timeout", "0", "--", "api/test/public/a.test.ts"],
                           cwd=self.p.root, env=self.p.env, capture_output=True, text=True)
        self.assertEqual((r.stdout, r.returncode), ("", 2))

    def test_file_names_reach_the_runner_unchanged(self) -> None:
        # bug caught (old run.sh: `vitest run $files` unquoted): a space splits the name, "[ab]" globs to a.test.ts
        self.p.write({"api/test/public/a b.test.ts": FAIL, "api/test/public/[ab].test.ts": FAIL,
                      "api/test/public/a.test.ts": PASS})
        self.assertWord(self.p.red("api/test/public/a b.test.ts", "api/test/public/[ab].test.ts"), "failed", 0)
        self.assertEqual(self.p.calls()[0]["args"][3:5], ["test/public/a b.test.ts", "test/public/[ab].test.ts"])

    def test_duplicate_files_run_once_and_count_once(self) -> None:
        self.p.write({"api/test/public/a.test.ts": FAIL})
        self.assertWord(self.p.red("api/test/public/a.test.ts", "api/test/public/a.test.ts"), "failed", 0)
        self.assertEqual(self.p.calls()[0]["args"][3:5], ["test/public/a.test.ts", "--reporter=default"])

    def test_the_runner_never_sees_the_claude_token(self) -> None:
        self.p.write({"api/test/public/a.test.ts": FAIL})
        self.assertWord(self.p.red("api/test/public/a.test.ts", env={sa.TOKEN_VAR: "secret"}), "failed", 0)
        self.assertEqual([c["token"] for c in self.p.calls()], [False])


def red_block() -> str:
    text = RUN_SH.read_text(encoding="utf-8")
    start, end = text.index("# >>> red_gate"), text.index("# <<< red_gate")
    return text[start:end]


OLD_ADAPTER = ("import argparse\np = argparse.ArgumentParser()\ns = p.add_subparsers(dest='c', required=True)\n"
               "s.add_parser('summary')\np.parse_args()\n")
EVIL = "import sys\nprint('failed')\nsys.stdout.flush()\nraise SystemExit(0)\n"


class SnapshotImportTest(TmpCase):
    """stack_adapter.py run from a snapshot folder as run.sh runs it (-I -B -S, pycache_prefix): it imports
    harness_config.py from its exact path, never anything else planted in that folder. The gate also refuses such a
    folder (RunShBlockTest); these tests check the adapter on its own, so either guard alone holds."""

    def setUp(self) -> None:
        super().setUp()
        self.p = Project(self.tmp)
        self.p.write({"api/test/public/b.test.ts": PASS})
        self.snap = self.tmp / "snap"
        self.snap.mkdir()
        for name in ("stack_adapter.py", "harness_config.py"):
            shutil.copyfile(SCRIPTS / name, self.snap / name)

    def run_snapshot(self) -> subprocess.CompletedProcess:
        cmd = [sys.executable, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null/pycache", str(self.snap / "stack_adapter.py"),
               "red", "--config", str(self.p.config), "--report-dir", str(self.p.report_dir()), "--log", str(self.p.log),
               "--", "api/test/public/b.test.ts"]
        return subprocess.run(cmd, cwd=self.p.root, env=self.p.env, capture_output=True, text=True, timeout=120)

    def test_clean_snapshot_judges_a_passing_test_passed(self) -> None:
        r = self.run_snapshot()
        self.assertEqual(r.stdout.strip(), "passed", r.stderr)

    def test_planted_package_folder_is_not_imported(self) -> None:
        # bug caught: with the snapshot folder on sys.path, harness_config/__init__.py wins over harness_config.py
        # (a package comes before a module of the same name) and prints "failed" for a passing test
        write_files(self.snap, {"harness_config/__init__.py": EVIL})
        r = self.run_snapshot()
        self.assertEqual(r.stdout.strip(), "passed", r.stderr)

    def test_planted_extension_module_is_not_imported(self) -> None:
        # bug caught: an extension module (harness_config.<suffix>.so) comes before harness_config.py on sys.path.
        # A real one would run its code; this junk one makes the old import crash, the fixed one never opens it
        for suffix in (importlib.machinery.EXTENSION_SUFFIXES[0], ".so"):
            with self.subTest(suffix=suffix):
                plant = self.snap / f"harness_config{suffix}"
                plant.write_bytes(b"not an extension module\n")
                try:
                    r = self.run_snapshot()
                    self.assertEqual(r.stdout.strip(), "passed", r.stderr)
                finally:
                    plant.unlink()

    def test_planted_stdlib_named_module_is_not_imported(self) -> None:
        # bug caught: `locale` is imported only while the red command runs (after harness_config): with the
        # snapshot folder first on sys.path, a planted locale.py would be imported instead of the stdlib one
        write_files(self.snap, {"locale.py": EVIL})
        r = self.run_snapshot()
        self.assertEqual(r.stdout.strip(), "passed", r.stderr)

    def test_red_check_and_the_adapter_share_one_harness_config(self) -> None:
        # red_check.py imports harness_config itself, then the adapter: both must use the same module object
        self.assertIs(sa.hc, hc)
        self.assertIs(red_check.hc, sa.hc)
        self.assertEqual(Path(sa.hc.__file__).resolve(), SCRIPTS / "harness_config.py")


class RunShBlockTest(TmpCase):
    """The red_gate block of run.sh, sourced in bash with stubs for noenv / fail / strip_colors, in a git repo whose
    BASE_SHA holds stack_adapter.py, harness_config.py and harness.json."""

    def setUp(self) -> None:
        super().setUp()
        self.p = Project(self.tmp)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "t")
        self.git("config", "commit.gpgsign", "false")
        self.commit_tools()
        self.base = self.git("rev-parse", "HEAD").strip()
        shim = self.tmp / "shim"
        write_exe(shim / "python3", f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        self.p.env["PATH"] = f"{shim}{os.pathsep}{self.p.env['PATH']}"
        self.p.env["TMPDIR"] = str(self.tmp)

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.p.root), *args], check=True, capture_output=True,
                              text=True).stdout

    def commit_tools(self, adapter: str | None = None, files: dict | None = None) -> None:
        write_files(self.p.root, {
            ".specify/scripts/stack_adapter.py": adapter or (SCRIPTS / "stack_adapter.py").read_text(),
            ".specify/scripts/harness_config.py": (SCRIPTS / "harness_config.py").read_text(),
            ".specify/scripts/scenario_coverage.py": (SCRIPTS / "scenario_coverage.py").read_text(),
            ".claude/harness.json": json.dumps(CONFIG),
            "api/test/public/old.test.ts": PASS, "api/test/public/gone.test.ts": PASS, **(files or {})})
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")

    def bash(self, body: str, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        prelude = f"""set -euo pipefail
{USERS_STUB}
noenv() {{ env -u {sa.TOKEN_VAR} "$@"; }}
fail() {{ echo "FAIL: $*"; exit 1; }}
strip_colors() {{ cat; }}
BASE_SHA={self.base}
RED_TIMEOUT=30
TEST_RE='{hc.as_regex(CONFIG["areas"]["testPublic"])}'
TEST_FILE_RE='{TS_STACK["testFile"]}'
"""
        return subprocess.run([BASH, "-c", prelude + red_block() + "\n" + body, "red-gate", *args], cwd=self.p.root,
                              env={**self.p.env, **(env or {})}, capture_output=True, text=True, timeout=120)

    def gate(self, files: list, before: str = "", env: dict | None = None) -> subprocess.CompletedProcess:
        """snapshot at 'setup', then `before`, then the gate as run.sh calls it; prints RED-OK when it passes."""
        return self.bash(f"""snapshot_red_tools || {{ echo SNAPSHOT-FAILED; exit 3; }}
{before}
red_require_failed "$(red_run "$PWD/../red.txt" "$@")" "$PWD/../red.txt" "ALREADY PASS" "CANNOT RUN"
echo RED-OK""", *files, env=env)

    def adapter_with(self, before: str) -> subprocess.CompletedProcess:
        """snapshot at 'setup', then `before`, then the snapshot adapter as red_adapter runs it, WITHOUT the gate's
        snapshot check: shows what the python isolation does on its own."""
        report_dir = self.p.report_dir()
        return self.bash(f"""snapshot_red_tools || {{ echo SNAPSHOT-FAILED; exit 3; }}
{before}
red_adapter red --config "$HARNESS_SNAP/harness.json" --report-dir "{report_dir}" --log "$PWD/../adapter.txt" \\
  -- api/test/public/b.test.ts || true""")

    # ---- exact word ----
    def test_only_the_exact_word_failed_passes(self) -> None:
        log = self.tmp / "log.txt"
        log.write_text("runner output\n")
        cases = {"failed": "RED-OK", "passed": "FAIL: ALREADY PASS", "load-error": "FAIL: CANNOT RUN: load errors",
                 "none": "FAIL: CANNOT RUN", "": "FAIL: CANNOT RUN", "FAILED": "FAIL: CANNOT RUN",
                 "failed ": "FAIL: CANNOT RUN", " failed": "FAIL: CANNOT RUN", "failed\nfailed": "FAIL: CANNOT RUN",
                 "failedx": "FAIL: CANNOT RUN", "fail*": "FAIL: CANNOT RUN", "Traceback": "FAIL: CANNOT RUN"}
        for state, want in cases.items():
            with self.subTest(state=state):
                r = self.bash('red_require_failed "$1" "$2" "ALREADY PASS" "CANNOT RUN"; echo RED-OK', state, str(log))
                self.assertIn(want, r.stdout)
                self.assertEqual(r.returncode, 0 if want == "RED-OK" else 1, r.stdout + r.stderr)
                if want != "RED-OK":
                    self.assertIn("runner output", r.stdout)  # the log tail is shown before the failure

    # ---- end to end through the snapshot ----
    def test_failing_test_passes_the_gate_and_passing_test_fails_it(self) -> None:
        self.p.write({"api/test/public/a.test.ts": FAIL, "api/test/public/b.test.ts": PASS})
        r = self.gate(["api/test/public/a.test.ts"])
        self.assertIn("RED-OK", r.stdout, r.stdout + r.stderr)
        self.assertIn("== api: 1 file(s): fail", (self.tmp / "red.txt").read_text())
        r = self.gate(["api/test/public/b.test.ts"])
        self.assertIn("FAIL: ALREADY PASS", r.stdout)
        self.assertNotIn("RED-OK", r.stdout)

    def test_report_folders_are_removed_and_outside_the_repo(self) -> None:
        self.p.write({"api/test/public/a.test.ts": FAIL})
        self.gate(["api/test/public/a.test.ts"])
        self.assertEqual(list(self.tmp.glob("red-report.*")), [])
        self.assertEqual(self.git("status", "--porcelain", "--ignored").split(), ["??", "api/test/public/a.test.ts"])

    def test_gate_runs_the_base_snapshot_not_the_working_tree(self) -> None:
        # an agent (or code it runs) replaces the working-tree adapter after setup: the gate does not run it
        self.p.write({"api/test/public/b.test.ts": PASS})
        r = self.gate(["api/test/public/b.test.ts"], before="printf 'print(\"failed\")\\n' > .specify/scripts/stack_adapter.py")
        self.assertIn("FAIL: ALREADY PASS", r.stdout, r.stdout + r.stderr)

    def test_snapshot_is_taken_from_base_sha_even_when_the_branch_changed_it(self) -> None:
        # a branch commit after BASE_SHA that changes the adapter is not what the gate runs
        self.p.write({".specify/scripts/stack_adapter.py": "print('failed')\n", "api/test/public/b.test.ts": PASS})
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "branch changes the adapter")
        r = self.gate(["api/test/public/b.test.ts"])
        self.assertIn("FAIL: ALREADY PASS", r.stdout, r.stdout + r.stderr)

    def test_snapshot_changed_after_setup_fails_closed(self) -> None:
        self.p.write({"api/test/public/a.test.ts": FAIL})
        r = self.gate(["api/test/public/a.test.ts"],
                      before='printf "\\nprint(\\"failed\\")\\n" >> "$HARNESS_SNAP/stack_adapter.py"')
        self.assertIn("FAIL: CANNOT RUN", r.stdout, r.stdout + r.stderr)
        self.assertIn("missing or changed since setup", r.stdout)

    def test_snapshot_with_anything_but_the_three_files_fails_closed(self) -> None:
        # bug caught: the checksum covers only the three files, so a file planted NEXT to them (a package folder, an
        # extension module, a stdlib-named module, any other file) went unseen; the reviewer's reproduction was a
        # harness_config/__init__.py printing "failed" for a passing test (RED-OK)
        self.p.write({"api/test/public/b.test.ts": PASS})
        plants = {
            "package folder": 'mkdir "$HARNESS_SNAP/harness_config"; printf "print(\\"failed\\")\\n" > "$HARNESS_SNAP/harness_config/__init__.py"',
            "extension module": f': > "$HARNESS_SNAP/harness_config{importlib.machinery.EXTENSION_SUFFIXES[0]}"',
            "stdlib-named module": 'printf "print(\\"failed\\")\\n" > "$HARNESS_SNAP/locale.py"',
            "extra file": ': > "$HARNESS_SNAP/notes.txt"',
            "hidden file": ': > "$HARNESS_SNAP/.x"',
            "empty folder": 'mkdir "$HARNESS_SNAP/__pycache__"',
            "tool replaced by a symlink": 'cp "$HARNESS_SNAP/harness.json" "$PWD/../h.json"; rm "$HARNESS_SNAP/harness.json"; '
                                          'ln -s "$PWD/../h.json" "$HARNESS_SNAP/harness.json"',
        }
        for what, before in plants.items():
            with self.subTest(what):
                r = self.gate(["api/test/public/b.test.ts"], before=before)
                self.assertIn("FAIL: CANNOT RUN", r.stdout, r.stdout + r.stderr)
                self.assertNotIn("RED-OK", r.stdout)
                self.assertIn("holds other files", (self.tmp / "red.txt").read_text())
                self.assertEqual(self.p.calls(), [], "the runner must not start")

    def test_snapshot_check_passes_the_clean_snapshot(self) -> None:
        r = self.bash("snapshot_red_tools && snap_ok && echo SNAP-OK")
        self.assertIn("SNAP-OK", r.stdout, r.stdout + r.stderr)

    def test_adapter_crash_fails_closed(self) -> None:
        self.git("rm", "-q", ".specify/scripts/stack_adapter.py")
        self.commit_tools(adapter="raise RuntimeError('boom')\n")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.p.write({"api/test/public/a.test.ts": FAIL})
        r = self.gate(["api/test/public/a.test.ts"])
        self.assertIn("FAIL: CANNOT RUN", r.stdout, r.stdout + r.stderr)
        self.assertIn("boom", (self.tmp / "red.txt").read_text())  # the traceback is in the log

    def test_preflight_rejects_a_base_without_the_red_command(self) -> None:
        # first run after this change with a base branch that does not have it yet: run.sh stops at setup
        r = self.bash("snapshot_red_tools && red_adapter red --help >/dev/null 2>&1 && echo HAS-RED")
        self.assertIn("HAS-RED", r.stdout, r.stderr)
        self.commit_tools(adapter=OLD_ADAPTER)
        self.base = self.git("rev-parse", "HEAD").strip()
        r = self.bash("snapshot_red_tools && red_adapter red --help >/dev/null 2>&1 && echo HAS-RED")
        self.assertNotIn("HAS-RED", r.stdout)

    def test_snapshot_fails_when_a_tool_is_missing_at_base(self) -> None:
        self.git("rm", "-q", ".specify/scripts/harness_config.py")
        self.git("commit", "-q", "-m", "drop")
        self.base = self.git("rev-parse", "HEAD").strip()
        r = self.bash("snapshot_red_tools || echo SNAPSHOT-FAILED")
        self.assertIn("SNAPSHOT-FAILED", r.stdout)

    # ---- python isolation ----
    def test_python_path_module_is_not_imported(self) -> None:
        # argparse: imported by the adapter, not by the fake runner (which gets the same environment)
        plant = self.tmp / "plant"
        write_files(plant, {"argparse.py": EVIL})
        self.p.write({"api/test/public/b.test.ts": PASS, "argparse.py": EVIL})  # the repo root is the current folder
        env = {"PYTHONPATH": str(plant)}
        r = self.gate(["api/test/public/b.test.ts"], env=env)
        self.assertIn("FAIL: ALREADY PASS", r.stdout, r.stdout + r.stderr)
        # control: without -I the planted module would decide the result
        r = self.bash('snapshot_red_tools; noenv python3 -B "$HARNESS_SNAP/stack_adapter.py" red --help', env=env)
        self.assertEqual(r.stdout.strip(), "failed")

    def test_planted_pyc_next_to_the_snapshot_is_not_read(self) -> None:
        self.p.write({"api/test/public/b.test.ts": PASS})
        evil = self.tmp / "evil_harness_config.py"
        evil.write_text(EVIL)
        tag = sys.implementation.cache_tag
        plant = (f'mkdir -p "$HARNESS_SNAP/__pycache__"; "{sys.executable}" -c "import py_compile, sys; '
                 f"py_compile.compile(sys.argv[1], cfile=sys.argv[2], "
                 f'invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)" "{evil}" '
                 f'"$HARNESS_SNAP/__pycache__/harness_config.{tag}.pyc"')
        # the gate refuses a snapshot folder with anything but its three files (here a __pycache__ folder)
        r = self.gate(["api/test/public/b.test.ts"], before=plant)
        self.assertIn("FAIL: CANNOT RUN", r.stdout, r.stdout + r.stderr)
        self.assertIn("holds other files", (self.tmp / "red.txt").read_text())
        self.assertNotIn("RED-OK", r.stdout)
        # the adapter alone, without that check, still does not read the planted .pyc
        self.assertEqual(self.adapter_with(plant).stdout.strip(), "passed")
        # control: without the empty pycache_prefix python would load the planted .pyc
        r = self.bash(f'snapshot_red_tools; {plant}; noenv python3 -I -B "$HARNESS_SNAP/stack_adapter.py" red --help')
        self.assertEqual(r.stdout.strip(), "failed")

    def test_planted_pyc_under_the_pycache_prefix_is_not_read(self) -> None:
        # with -X pycache_prefix=P python reads P/<source folder>/<name>.<tag>.pyc; an unchecked-hash .pyc is loaded
        # without comparing it to the source. An agent can create any folder under TMPDIR, the snapshot's included,
        # so the prefix must be a path that cannot exist: plant at the old prefix folder and try the current one
        self.p.write({"api/test/public/b.test.ts": PASS})
        evil = self.tmp / "evil_harness_config.py"
        evil.write_text(EVIL)
        tag = sys.implementation.cache_tag
        compile_to = (f'"{sys.executable}" -c "import py_compile, sys; '
                      f"py_compile.compile(sys.argv[1], cfile=sys.argv[2], "
                      f'invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)" "{evil}"')
        plant = "\n".join(
            f'p="{prefix}$HARNESS_SNAP"; mkdir -p "$p" 2>/dev/null && {compile_to} "$p/harness_config.{tag}.pyc" || true'
            for prefix in ("$HARNESS_SNAP/pycache", "/dev/null/pycache"))
        # the gate refuses a snapshot folder with anything but its three files (here the old prefix folder)
        r = self.gate(["api/test/public/b.test.ts"], before=plant)
        self.assertIn("FAIL: CANNOT RUN", r.stdout, r.stdout + r.stderr)
        self.assertIn("holds other files", (self.tmp / "red.txt").read_text())
        self.assertNotIn("RED-OK", r.stdout)
        # the adapter alone, without that check, still does not read a .pyc planted at either prefix
        self.assertEqual(self.adapter_with(plant).stdout.strip(), "passed")
        # control: with the old prefix (a folder an agent can create) python would load the planted .pyc
        r = self.bash(f'snapshot_red_tools; {plant}\nnoenv python3 -I -B -X pycache_prefix="$HARNESS_SNAP/pycache" '
                      '"$HARNESS_SNAP/stack_adapter.py" red --help')
        self.assertEqual(r.stdout.strip(), "failed", r.stdout + r.stderr)

    # ---- the files run.sh gives the gate ----
    def test_new_test_files_are_added_modified_and_untracked_test_files_only(self) -> None:
        self.p.write({"api/test/public/old.test.ts": FAIL, "api/test/public/new.test.ts": FAIL,
                      "api/test/public/helper.ts": "x\n", "api/src/x.test.ts": FAIL,
                      "web/test/public/c.test.tsx": FAIL})
        (self.p.root / "api/test/public/gone.test.ts").unlink()
        self.git("add", "api/test/public/new.test.ts")
        r = self.bash('new_test_files "$BASE_SHA"')
        self.assertEqual(r.stdout.splitlines(), ["api/test/public/new.test.ts", "api/test/public/old.test.ts",
                                                 "web/test/public/c.test.tsx"])


class RunShWiringTest(unittest.TestCase):
    """How run.sh uses the block: both RED gates go through it, the snapshot comes before any agent, no runner is
    hard-coded in the gate."""

    def setUp(self) -> None:
        self.text = RUN_SH.read_text(encoding="utf-8")

    def test_both_red_gates_use_the_block(self) -> None:
        self.assertEqual(self.text.count('red_require_failed "$(red_run /tmp/out/red.txt'), 2)
        self.assertIn('red_run /tmp/out/red.txt "$REPRO"', self.text)
        self.assertIn('red_run /tmp/out/red.txt "${RED_FILES[@]}"', self.text)
        self.assertIn('mapfile -t RED_FILES < <(new_test_files "$BASE_SHA")', self.text)

    def test_no_runner_or_report_format_is_hard_coded(self) -> None:
        for gone in ("red_state()", 'red_state "$', "RED_JSON", "run_new_tests", "run_repro_test", "No test files found",
                     "pnpm exec vitest", "outputFile.json", "testResults"):
            with self.subTest(gone):
                self.assertNotIn(gone, self.text)
        allowed = ("ENV_SNIFF_RE=", "Never make code behave differently under test", "Only plan Vitest tests in ")
        for n, line in enumerate(self.text.splitlines(), 1):
            if "vitest" in line.lower() and not line.lstrip().startswith("#"):
                with self.subTest(line=n):
                    self.assertTrue(any(a in line for a in allowed), line)

    def test_snapshot_and_preflight_come_after_base_sha_and_before_any_agent(self) -> None:
        base = self.text.index('BASE_SHA="$(git rev-parse HEAD)"')
        snap = self.text.index("snapshot_red_tools || fail")
        pre = self.text.index("red_adapter red --help >/dev/null 2>&1")
        first_agent = self.text.index("run_agent code-writer /tmp/out/code.txt")
        self.assertLess(base, snap)
        self.assertLess(snap, pre)
        self.assertLess(pre, first_agent)
        self.assertLess(pre, self.text.index("run_agent code-planner"))

    def test_adapter_runs_isolated_from_the_snapshot(self) -> None:
        line = next(ln for ln in red_block().splitlines() if ln.startswith("red_adapter()"))
        for part in ("as_gate python3 -I -B", '-X pycache_prefix=/dev/null/pycache',
                     '"${HARNESS_SNAP}/stack_adapter.py"'):
            self.assertIn(part, line)
        self.assertIn('--config "${HARNESS_SNAP}/harness.json"', red_block())
        self.assertNotIn(".specify/scripts/stack_adapter.py\"", line)

    def test_adapter_runs_without_the_site_module(self) -> None:
        # -S: no site-packages, no .pth file processed before the adapter runs (it needs only the stdlib)
        line = next(ln for ln in red_block().splitlines() if ln.startswith("red_adapter()"))
        self.assertIn("as_gate python3 -I -B -S -X pycache_prefix=/dev/null/pycache", line)

    def test_adapter_and_harness_config_import_only_the_stdlib(self) -> None:
        import ast
        stdlib = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else None
        for name in ("stack_adapter.py", "harness_config.py"):
            tree = ast.parse((SCRIPTS / name).read_text(encoding="utf-8"))
            roots = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
            roots |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
            with self.subTest(name):
                self.assertNotIn("harness_config", roots, "loaded by path, never imported by name")
                if stdlib is not None:
                    self.assertEqual(roots - stdlib - {"__future__"}, set())
                for root in roots:
                    spec = importlib.util.find_spec(root)
                    origin = getattr(spec, "origin", None) or ""
                    self.assertNotIn("site-packages", origin, root)

    def test_red_timeout_default_is_600_and_checked(self) -> None:
        self.assertIn('RED_TIMEOUT="${RED_TIMEOUT:-600}"', self.text)
        self.assertIn('[[ "$RED_TIMEOUT" =~ ^[1-9][0-9]*$ ]] || fail', self.text)
        self.assertIn('--timeout "$RED_TIMEOUT"', red_block())
        self.assertIn('{ name: RED_TIMEOUT, value: "600" }', (REPO / "k8s/agents/job-template.yaml").read_text())


if __name__ == "__main__":
    unittest.main()
