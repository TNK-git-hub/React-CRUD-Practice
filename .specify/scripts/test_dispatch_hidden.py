"""Characterisation tests of how k8s/agents/dispatch.sh keeps the hidden tests (areas.testPrivate) on this machine.

Run: python3 -m unittest discover -s .specify/scripts
They pin TODAY's behaviour, so a later change of dispatch.sh, run.sh or job-template.yaml that leaks the hidden tests
to the pod, or that stops running them on the PR's branch, fails here:
  1. GoldenRunPrivateTest   run_private end to end (blocks sourced from dispatch.sh, as in test_dispatch_private.py):
                            a real temporary git repo with a fake origin, fake gh / pnpm / date on PATH. The log and the
                            worktree go to the hidden-test log folder of a temporary XDG_STATE_HOME / HOME, never the
                            repo. HiddenRunFailureTest: a failed fetch or worktree add copies nothing, an rsync error goes
                            to the log only, SIGTERM / SIGHUP mid-run or right after mktemp leaves no folder, another
                            run's fetch (FETCH_HEAD overwritten) does not change the branch tested, the caller's EXIT
                            trap and exit code stay.
  2. PrivateWiringTest      a copy of dispatch.sh with a fake kubectl: --no-private, or a result line without pr=,
                            never starts the hidden run; the RESULT line stays last with the same exit code.
  3. DryRunCanaryTest       dispatch.sh --dry-run (plain, --change, --bug) with canary files in every hidden area:
                            no output line, ConfigMap value or tar listing names a hidden area or holds the canary;
                            a --bug whose reproduction test is in a hidden area is refused.
  4. PodManifestTest        job-template.yaml mounts only the script, task and CA ConfigMaps; the agent-script
                            ConfigMap is built from run.sh alone; run.sh and the template name no hidden-test runner.
  5. HiddenNotTrackedTest   git tracks no file under a hidden area.
The hidden areas are read from .claude/harness.json, never written out here. approval.py is replaced by a stub in the
temporary copies (verify passes, repro-path reads the report): approvals are not what these tests are about.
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
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_config as hc  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DISPATCH = REPO / "k8s/agents/dispatch.sh"
BASH = shutil.which("bash") or "/bin/bash"
CONFIG = json.loads((REPO / ".claude/harness.json").read_text(encoding="utf-8"))
HIDDEN: list[str] = hc.get(CONFIG, "areas.testPrivate")  # "<package>/<folder>", e.g. one per package
PUBLIC: list[str] = hc.get(CONFIG, "pod.testWritable")
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "init.defaultBranch=main",
       "-c", "commit.gpgsign=false"]
SCRIPTS = (".claude/harness.json", ".specify/scripts/harness_config.py", ".specify/scripts/stack_adapter.py",
           ".specify/scripts/spec_parse.py", ".specify/scripts/tiers.py", ".specify/scripts/runs_csv.py",
           "harness/tiers.yaml")


def block(name: str) -> str:
    text = DISPATCH.read_text(encoding="utf-8")
    m = re.search(rf"^# >>> {name}\b.*?$(.*?)^# <<< {name}$", text, re.S | re.M)
    assert m, f"block {name} not found in dispatch.sh"
    return m.group(1)


def function(name: str) -> str:
    m = re.search(rf"^{name}\(\) \{{$.*?^\}}$", DISPATCH.read_text(encoding="utf-8"), re.S | re.M)
    assert m, f"function {name} not found in dispatch.sh"
    return m.group(0)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run([*GIT, "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


def write(path: Path, text: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if mode is not None:
        path.chmod(mode)


def copy_into(root: Path, *rels: str) -> None:
    for rel in rels:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, root / rel)


def has_hidden(text: str) -> list[str]:
    """The hidden areas named in text (case folded: macOS and Windows file systems ignore case)."""
    low = text.casefold()
    return [d for d in HIDDEN if d.casefold() in low]


# "cwd" is the shell's $PWD (the path as dispatch.sh wrote it: on macOS mktemp gives /var/..., a link to /private/var/...)
FAKE_LOGGER = """#!{python}
import json, os, sys
with open(os.environ["FAKE_CALLS"], "a") as log:
    log.write(json.dumps({{"prog": "{prog}", "args": sys.argv[1:], "cwd": os.environ["PWD"]}}) + "\\n")
"""

# pnpm: install and typecheck:private pass; `exec vitest run <dir>` lists the files the hidden folder of the worktree
# holds at that moment (the worktree is gone afterwards) and writes a passing vitest report with one file per test file.
FAKE_PNPM = FAKE_LOGGER + """
import re
args = sys.argv[1:]
if args[:3] == ["exec", "vitest", "run"]:
    top = os.path.join(os.getcwd(), args[3])
    seen = sorted(os.path.relpath(os.path.join(d, f), top) for d, _, fs in os.walk(top) for f in fs)
    with open(os.environ["FAKE_SEEN"], "a") as log:
        log.write(json.dumps({{"cwd": os.environ["PWD"], "files": seen}}) + "\\n")
    tests = [f for f in seen if re.search(os.environ["FAKE_TEST_FILE"], os.path.basename(f))]
    report = {{"numFailedTests": 0, "numPassedTests": len(tests), "testResults": [
        {{"status": "passed", "assertionResults": [{{"status": "passed"}}]}} for _ in tests]}}
    out = [a.split("=", 1)[1] for a in args if a.startswith("--outputFile.json=")]
    open(out[0], "w").write(json.dumps(report))
sys.exit(0)
"""
FAKE_GH_BRANCH = FAKE_LOGGER + """
if sys.argv[1:3] == ["pr", "view"]:
    print(os.environ["FAKE_BRANCH"])
    sys.exit(0)
sys.exit(1)
"""
FAKE_GH_FAILS = FAKE_LOGGER + "sys.exit(1)\n"
FAKE_DATE = FAKE_LOGGER + "print('2026-01-02T03-04-05')\n"
# rsync that copies nothing (records the call); FAKE_RSYNC_ERR: also prints that text on stderr and exits 23
FAKE_RSYNC = FAKE_LOGGER + """
err = os.environ.get("FAKE_RSYNC_ERR")
if err:
    sys.stderr.write(err + "\\n")
    sys.exit(23)
sys.exit(0)
"""
# git that fails `worktree add` and runs the real git (FAKE_REAL_GIT) for everything else
FAKE_GIT_NO_WORKTREE = FAKE_LOGGER + """
a = sys.argv[1:]
if "worktree" in a and a[a.index("worktree") + 1:a.index("worktree") + 2] == ["add"]:
    sys.stderr.write("fatal: fake worktree add failure\\n")
    sys.exit(128)
os.execv(os.environ["FAKE_REAL_GIT"], [os.environ["FAKE_REAL_GIT"], *a])
"""
# pnpm whose `exec vitest run` sends FAKE_KILL_SIG (TERM, HUP) to the shell that runs run_private (FAKE_KILL_PID), mid-run
FAKE_PNPM_KILL = FAKE_LOGGER + """
import signal
if sys.argv[1:4] == ["exec", "vitest", "run"]:
    os.kill(int(os.environ["FAKE_KILL_PID"]), getattr(signal, "SIG" + os.environ["FAKE_KILL_SIG"]))
sys.exit(0)
"""
# mktemp that makes the worktree folder (real mktemp, FAKE_REAL_MKTEMP), prints it, then sends SIGTERM to the shell
# (FAKE_KILL_PID): a signal that arrives as soon as the folder exists, before run_private has even stored its name
FAKE_MKTEMP_KILL = FAKE_LOGGER + """
import signal, subprocess
r = subprocess.run([os.environ["FAKE_REAL_MKTEMP"], *sys.argv[1:]], capture_output=True, text=True)
sys.stdout.write(r.stdout)
sys.stdout.flush()
if any("/worktree." in a for a in sys.argv[1:]):
    os.kill(int(os.environ["FAKE_KILL_PID"]), signal.SIGTERM)
sys.exit(r.returncode)
"""
# git that runs the real git (FAKE_REAL_GIT) and, right after each successful fetch, fetches FAKE_OTHER_BRANCH too: the
# fetch of a second dispatch run in parallel, which overwrites the repo's FETCH_HEAD before this run's worktree add
FAKE_GIT_RACE = FAKE_LOGGER + """
import subprocess
a = sys.argv[1:]
real = os.environ["FAKE_REAL_GIT"]
r = subprocess.run([real, *a])
if r.returncode == 0 and "fetch" in a:
    subprocess.run([real, *a[:a.index("fetch")], "fetch", "-q", "origin", os.environ["FAKE_OTHER_BRANCH"]], check=True)
sys.exit(r.returncode)
"""
# git that records every call and runs the real git (FAKE_REAL_GIT)
FAKE_GIT_PASS = FAKE_LOGGER + """
os.execv(os.environ["FAKE_REAL_GIT"], [os.environ["FAKE_REAL_GIT"], *sys.argv[1:]])
"""
# pnpm (FAKE_PNPM) that also records, on `install`, the MARK file of the worktree it runs in (which branch is checked out)
FAKE_PNPM_MARK = FAKE_PNPM.replace("args = sys.argv[1:]\n", """args = sys.argv[1:]
if args[:1] == ["install"]:
    with open(os.environ["FAKE_MARKS"], "a") as log:
        log.write(open("MARK").read() if os.path.exists("MARK") else "(no MARK)\\n")
""", 1)
HIDDEN_LOG_PARTS = ("ai-native-harness", "hidden-test-logs")  # under ${XDG_STATE_HOME:-$HOME/.local/state}

# kubectl: `create configmap … --dry-run=client -o yaml` prints the data the way kubectl does (literals and file
# contents) and records it; get / logs answer as a pod that ended; everything else succeeds silently.
FAKE_KUBECTL = FAKE_LOGGER + """
args = sys.argv[1:]
if args[:2] == ["create", "configmap"]:
    data = {{}}
    for a in args[3:]:
        for flag in ("--from-literal=", "--from-file="):
            if a.startswith(flag):
                k, v = a[len(flag):].split("=", 1)
                data[k] = v if flag == "--from-literal=" else open(v, "rb").read().decode("utf-8", "replace")
    with open(os.environ["FAKE_CONFIGMAPS"], "a") as log:
        log.write(json.dumps({{"name": args[2], "data": data}}) + "\\n")
    if "--dry-run=client" in args:
        print("apiVersion: v1\\nkind: ConfigMap\\nmetadata:\\n  name: " + args[2] + "\\ndata:")
        for k, v in data.items():
            print("  " + k + ": |\\n" + "".join("    " + line + "\\n" for line in v.splitlines()), end="")
elif args[:1] == ["apply"]:
    sys.stdin.read()
elif args[:2] == ["get", "pods"]:
    print("agent-pod-1")
elif args[:2] == ["get", "pod"]:
    print("10.244.0.9" if "podIP" in args[-1] else "Succeeded")
elif args[:1] == ["logs"]:
    print(os.environ["FAKE_POD_LOG"])
sys.exit(0)
"""

# approval.py stub: verify passes; repro-path prints the Path of the bug's report.md, as spec_parse.py reads it.
FAKE_APPROVAL = """import subprocess, sys
from pathlib import Path
a = sys.argv[1:]
if a[0] == "verify":
    sys.exit(0)
if a[0] == "repro-path":
    root = Path(a[a.index("--root") + 1])
    report = root / "bugs" / a[a.index("--bug") + 1] / "report.md"
    sys.exit(subprocess.call([sys.executable, str(root / ".specify/scripts/spec_parse.py"), "bug-report",
                              str(report), "--field", "repro_path"]))
sys.exit(2)
"""


class Sandbox(unittest.TestCase):
    """A temporary git repo (root) with a bare origin, fake programs on PATH and every call they get logged."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.root = self.tmp / "root"
        self.root.mkdir()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.tmp / "mktemp").mkdir()
        (self.tmp / "home").mkdir()
        self.calls_log = self.tmp / "calls.log"
        # a temporary HOME and XDG_STATE_HOME: the hidden run never writes to the real ones
        self.env = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
                    "TMPDIR": str(self.tmp / "mktemp"), "FAKE_CALLS": str(self.calls_log),
                    "HOME": str(self.tmp / "home"), "XDG_STATE_HOME": str(self.tmp / "state"),
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    # no __pycache__ beside the harness scripts (git ignores it): tree() compares every path of the repo
                    "PYTHONDONTWRITEBYTECODE": "1"}
        self.state = self.tmp.joinpath("state", *HIDDEN_LOG_PARTS)
        self.origin = self.tmp / "origin.git"
        subprocess.run([*GIT, "init", "-q", "--bare", str(self.origin)], check=True)
        git(self.root, "init", "-q")
        git(self.root, "remote", "add", "origin", str(self.origin))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def fake(self, prog: str, body: str) -> None:
        write(self.bin / prog, body.format(python=sys.executable, prog=prog), 0o755)

    def calls(self, prog: str | None = None) -> list[dict]:
        if not self.calls_log.exists():
            return []
        rows = [json.loads(line) for line in self.calls_log.read_text().splitlines()]
        return [r for r in rows if prog is None or r["prog"] == prog]

    def commit_all(self, message: str) -> None:
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", message)

    def plant_hidden(self, name: str, content: str) -> None:
        """In every hidden area: a test file, a helper, a nested test and a quarantined test, all holding content."""
        for d in HIDDEN:
            for rel in (f"ABC-001-{name}.test.ts", f"helper-{name}.ts", f"nested/ABC-002-{name}.test.ts",
                        f"_stale/ABC-003-{name}.test.ts"):
                write(self.root / d / rel, f"// {content}\n")


# ---------------------------------------------------------------------------------------------------------------- 1
class PrivateRunSandbox(Sandbox):
    """run_private sourced from dispatch.sh, on a PR branch pushed to a fake origin."""

    BRANCH = "agent/golden-20260102"
    STAMP = "2026-01-02T03-04-05"

    def setUp(self) -> None:
        super().setUp()
        copy_into(self.root, *SCRIPTS)
        write(self.root / "README.md", "base\n")
        self.commit_all("base")
        git(self.root, "checkout", "-q", "-b", self.BRANCH)
        for pkg in CONFIG["packages"]:
            write(self.root / pkg / "package.json", "{}\n")
        self.commit_all("agent work")
        git(self.root, "push", "-q", "origin", self.BRANCH)
        git(self.root, "checkout", "-q", "main")
        (self.root / "k8s/agents/logs").mkdir(parents=True)  # dispatch.sh makes it before run_private
        self.plant_hidden("golden", "hidden test body")
        self.seen_log = self.tmp / "seen.log"
        self.fake("pnpm", FAKE_PNPM)
        self.fake("gh", FAKE_GH_BRANCH)
        self.fake("date", FAKE_DATE)
        self.env |= {"FAKE_BRANCH": self.BRANCH, "FAKE_SEEN": str(self.seen_log),
                     "FAKE_TEST_FILE": CONFIG["stack"]["testFile"]}

    def run_private(self, before: str = "", after: str = "") -> subprocess.CompletedProcess:
        # before / after: shell lines around the call (a trap of the caller, an exit code), as dispatch.sh has them
        script = (f'set -euo pipefail\nROOT="$1"; DIR="$1/k8s/agents"; JOB_ID=golden\n'
                  f"{block('private_package')}\n{block('copy_private_tests')}\n{function('hidden_log_dir')}\n{function('run_private')}\n"
                  f"{before}\n"
                  'run_private "$2" || echo "PRIVATE: SKIPPED (error while running hidden tests)"\n'
                  f"{after}\n")
        return subprocess.run([BASH, "-c", script, "x", str(self.root), "https://example.invalid/pull/7"],
                              cwd=self.tmp, env=self.env, capture_output=True, text=True)

    @property
    def plog(self) -> Path:
        return self.state / f"golden-private-{self.STAMP}.log"

    def tree(self) -> list[str]:
        """Every path under the repo, .git/ left out, plus the worktrees git has registered there."""
        paths = sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*") if ".git" not in p.parts)
        wts = self.root / ".git/worktrees"
        return paths + sorted(f".git/worktrees/{p.name}" for p in (wts.iterdir() if wts.exists() else []))

    def assert_clean(self) -> None:
        """Nothing is left but the log: no worktree folder, no worktree git knows of, no temp folder, no hidden-run ref."""
        self.assertEqual(sorted(p.name for p in self.state.iterdir()), [self.plog.name])
        listed = [line for line in git(self.root, "worktree", "list", "--porcelain").splitlines()
                  if line.startswith("worktree ")]
        self.assertEqual(listed, [f"worktree {self.root}"])
        self.assertEqual(list((self.tmp / "mktemp").iterdir()), [])
        self.assertEqual(git(self.root, "for-each-ref", "refs/hidden-run"), "")


class GoldenRunPrivateTest(PrivateRunSandbox):
    """run_private, end to end: the exact lines, pnpm calls and clean-up."""

    def test_golden_run(self) -> None:
        before = self.tree()
        r = self.run_private()
        self.assertEqual(r.returncode, 0, r.stderr)
        each = "files 2, load errors 0, tests 0 fail / 2 pass, type errors 0"  # ABC-001 + nested/ABC-002
        joined = "; ".join(f"{d.split('/')[0]}: {each}" for d in HIDDEN)
        self.assertEqual(r.stdout.splitlines(), [
            f"Running hidden tests on {self.BRANCH} -> {self.plog}",
            f"PRIVATE: PASS ({joined})",
        ])
        self.assertTrue(self.plog.is_file())
        # the folder is the user's only (0700), the log too (0600)
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.plog.stat().st_mode & 0o777, 0o600)
        # nothing of the hidden run is written under the repo (no log, no worktree, no registered worktree)
        self.assertEqual(self.tree(), before)
        self.assert_clean()

        self.assertEqual([c["args"] for c in self.calls("gh")],
                         [["pr", "view", "https://example.invalid/pull/7", "--json", "headRefName", "-q", ".headRefName"]])
        pnpm = self.calls("pnpm")
        wt = Path(pnpm[0]["cwd"])
        # a fresh folder inside the hidden-test log folder, outside the repo
        self.assertEqual(wt.parent, self.state)
        self.assertNotIn(self.root, wt.parents)
        want = [{"prog": "pnpm", "args": ["install", "--frozen-lockfile", "--prefer-offline"], "cwd": str(wt)}]
        for d in HIDDEN:
            pkg, sub = d.split("/", 1)
            want += [
                {"prog": "pnpm", "cwd": str(wt / pkg),
                 "args": ["exec", "vitest", "run", sub, "--passWithNoTests", "--reporter=default", "--reporter=json",
                          f"--outputFile.json={wt}/private-{pkg}.json"]},
                {"prog": "pnpm", "cwd": str(wt / pkg), "args": ["typecheck:private"]},
            ]
        self.assertEqual(pnpm, want)

        # what the runner found in each hidden folder of the worktree: everything but _stale/
        seen = [json.loads(line) for line in self.seen_log.read_text().splitlines()]
        self.assertEqual(seen, [{"cwd": str(wt / d.split("/")[0]),
                                 "files": ["ABC-001-golden.test.ts", "helper-golden.ts",
                                           "nested/ABC-002-golden.test.ts"]} for d in HIDDEN])

        # the worktree is gone and git knows only the main one; the hidden tests stay where they were
        self.assertFalse(wt.exists())
        listed = [line for line in git(self.root, "worktree", "list", "--porcelain").splitlines()
                  if line.startswith("worktree ")]
        self.assertEqual(listed, [f"worktree {self.root}"])
        for d in HIDDEN:
            self.assertTrue((self.root / d / "_stale/ABC-003-golden.test.ts").is_file())

    def test_without_xdg_state_home_the_folder_is_under_home(self) -> None:
        del self.env["XDG_STATE_HOME"]
        self.state = self.tmp.joinpath("home", ".local", "state", *HIDDEN_LOG_PARTS)
        r = self.run_private()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], f"Running hidden tests on {self.BRANCH} -> {self.plog}")
        self.assertTrue(r.stdout.splitlines()[1].startswith("PRIVATE: PASS ("), r.stdout)
        self.assertFalse((self.tmp / "state").exists())
        self.assert_clean()

    def test_relative_xdg_state_home_is_ignored(self) -> None:
        # XDG Base Directory spec: a relative XDG_STATE_HOME is invalid and ignored, HOME/.local/state is used
        self.env["XDG_STATE_HOME"] = "rel-state"
        self.state = self.tmp.joinpath("home", ".local", "state", *HIDDEN_LOG_PARTS)
        r = self.run_private()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], f"Running hidden tests on {self.BRANCH} -> {self.plog}")
        self.assertTrue(r.stdout.splitlines()[1].startswith("PRIVATE: PASS ("), r.stdout)
        self.assertFalse((self.tmp / "rel-state").exists())  # not made in the folder dispatch.sh runs from
        self.assertFalse((self.root / "rel-state").exists())
        self.assert_clean()

    def test_no_absolute_state_folder_is_skipped(self) -> None:
        base = dict(self.env)
        for label, change in (("HOME unset", {"HOME": None, "XDG_STATE_HOME": None}),
                              ("HOME unset, XDG_STATE_HOME relative", {"HOME": None, "XDG_STATE_HOME": "rel-state"}),
                              ("HOME relative", {"HOME": "home", "XDG_STATE_HOME": None})):
            with self.subTest(label):
                self.env = {k: v for k, v in base.items() if change.get(k, v) is not None}
                self.env |= {k: v for k, v in change.items() if v is not None}
                if self.calls_log.exists():
                    self.calls_log.unlink()
                r = self.run_private()
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.splitlines(), ["PRIVATE: SKIPPED (no absolute state folder)"])
                self.assertEqual(self.calls("pnpm"), [])
                for where in (self.tmp, self.root):  # nothing made relative to the folder it runs from
                    self.assertFalse((where / "rel-state").exists())
                    self.assertFalse((where / "home" / ".local").exists())
                    self.assertFalse((where / ".local").exists())
                self.assertFalse((self.tmp / "state").exists())

    def test_ref_is_per_job_and_process(self) -> None:
        # two dispatches of the same job id (a re-dispatch while the first still runs) must not share the ref
        self.env["FAKE_REAL_GIT"] = shutil.which("git") or "/usr/bin/git"
        self.fake("git", FAKE_GIT_PASS)
        r = self.run_private(before='echo "PID=$$"')
        self.assertEqual(r.returncode, 0, r.stderr)
        pid = r.stdout.splitlines()[0].removeprefix("PID=")
        ref = f"refs/hidden-run/golden.{pid}"
        fetch = [c["args"] for c in self.calls("git") if "fetch" in c["args"]]
        self.assertEqual([a[-1] for a in fetch], [f"+refs/heads/{self.BRANCH}:{ref}"])
        adds = [c["args"] for c in self.calls("git") if "worktree" in c["args"] and "add" in c["args"]]
        self.assertEqual([a[-1] for a in adds], [ref])
        self.assert_clean()  # the ref is deleted again (for-each-ref refs/hidden-run is empty)


class HiddenRunFailureTest(PrivateRunSandbox):
    """What run_private does when a step fails or the run is killed: copy nothing, leave nothing, keep the caller."""

    def assert_nothing_copied(self, r: subprocess.CompletedProcess, reason: str) -> None:
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [f"Running hidden tests on {self.BRANCH} -> {self.plog}",
                                                 f"PRIVATE: SKIPPED ({reason})"])
        self.assertEqual(r.stderr, "")  # git's own errors go to the log
        self.assertEqual(self.calls("rsync"), [])
        self.assertEqual(self.calls("pnpm"), [])
        self.assert_clean()

    def test_fetch_failure_is_skipped_and_copies_nothing(self) -> None:
        # a FETCH_HEAD from an earlier fetch is still there: it must not be checked out in place of the PR branch
        git(self.root, "fetch", "-q", "origin", self.BRANCH)
        self.BRANCH = "agent/never-pushed"
        self.env["FAKE_BRANCH"] = self.BRANCH
        self.fake("rsync", FAKE_RSYNC)
        r = self.run_private()
        self.assert_nothing_copied(r, f"cannot fetch {self.BRANCH}")

    def test_worktree_add_failure_copies_nothing(self) -> None:
        self.env["FAKE_REAL_GIT"] = shutil.which("git") or "/usr/bin/git"
        self.fake("git", FAKE_GIT_NO_WORKTREE)
        self.fake("rsync", FAKE_RSYNC)
        r = self.run_private()
        self.assert_nothing_copied(r, f"cannot create a worktree of {self.BRANCH}")
        self.assertIn("fake worktree add failure", self.plog.read_text())

    def test_rsync_error_goes_to_the_log_only(self) -> None:
        canary = f"rsync-canary-{uuid.uuid4().hex}"
        self.env["FAKE_RSYNC_ERR"] = canary
        self.fake("rsync", FAKE_RSYNC)
        r = self.run_private()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(canary, r.stdout + r.stderr)
        self.assertIn(canary, self.plog.read_text())
        self.assertEqual(r.stdout.splitlines(), [f"Running hidden tests on {self.BRANCH} -> {self.plog}",
                                                 "PRIVATE: SKIPPED (cannot copy the hidden tests)"])
        self.assertEqual(self.calls("pnpm"), [])
        self.assert_clean()

    def test_signal_mid_run_leaves_no_folder(self) -> None:
        for sig, code in (("TERM", 143), ("HUP", 129)):  # 128 + the signal's number, not the 7 of a normal end
            with self.subTest(sig=sig):
                if self.calls_log.exists():
                    self.calls_log.unlink()
                self.env["FAKE_KILL_SIG"] = sig
                self.fake("pnpm", FAKE_PNPM_KILL)
                r = self.run_private(before="export FAKE_KILL_PID=$$\ntrap 'echo CALLER-EXIT-TRAP' EXIT", after="exit 7")
                vitest = [c for c in self.calls("pnpm") if c["args"][:3] == ["exec", "vitest", "run"]]
                self.assertEqual(len(vitest), 1, self.calls("pnpm"))  # killed during the first package
                self.assertEqual(r.returncode, code, r.stdout + r.stderr)
                self.assertFalse(Path(vitest[0]["cwd"]).parent.exists())  # the worktree folder
                self.assertFalse(any(line.startswith("PRIVATE:") for line in r.stdout.splitlines()), r.stdout)
                self.assertEqual(r.stdout.splitlines()[-1], "CALLER-EXIT-TRAP")  # the caller's EXIT trap still ran
                self.assert_clean()

    def test_signal_right_after_mktemp_leaves_no_folder(self) -> None:
        # the traps are set before mktemp: a signal that comes once the folder exists, before its name is stored, still
        # removes it
        self.env |= {"FAKE_REAL_MKTEMP": shutil.which("mktemp") or "/usr/bin/mktemp"}
        self.fake("mktemp", FAKE_MKTEMP_KILL)
        r = self.run_private(before="export FAKE_KILL_PID=$$")
        made = [c for c in self.calls("mktemp") if any("/worktree." in a for a in c["args"])]
        self.assertEqual(len(made), 1, self.calls("mktemp"))
        self.assertEqual(r.returncode, 143, r.stdout + r.stderr)
        self.assertEqual(self.calls("pnpm"), [])
        self.assertFalse(any(line.startswith("PRIVATE:") for line in r.stdout.splitlines()), r.stdout)
        self.assert_clean()

    def test_parallel_fetch_does_not_change_the_branch_tested(self) -> None:
        # the PR branch and another one (a second dispatch's PR) each hold a MARK file naming them
        git(self.root, "checkout", "-q", self.BRANCH)
        write(self.root / "MARK", "pr-branch\n")
        git(self.root, "add", "MARK")  # only MARK: the hidden tests planted by setUp stay untracked
        git(self.root, "commit", "-q", "-m", "mark the PR branch")
        git(self.root, "push", "-q", "origin", self.BRANCH)
        git(self.root, "checkout", "-q", "-b", "agent/other-20260102", "main")
        write(self.root / "MARK", "other-branch\n")
        git(self.root, "add", "MARK")  # only MARK: the hidden tests planted by setUp stay untracked
        git(self.root, "commit", "-q", "-m", "mark the other branch")
        git(self.root, "push", "-q", "origin", "agent/other-20260102")
        git(self.root, "checkout", "-q", "main")
        marks = self.tmp / "marks.log"
        self.env |= {"FAKE_REAL_GIT": shutil.which("git") or "/usr/bin/git",
                     "FAKE_OTHER_BRANCH": "agent/other-20260102", "FAKE_MARKS": str(marks)}
        self.fake("git", FAKE_GIT_RACE)
        self.fake("pnpm", FAKE_PNPM_MARK)
        r = self.run_private()
        # the other run's fetch did happen (FETCH_HEAD names the other branch now) ...
        self.assertIn("agent/other-20260102", (self.root / ".git/FETCH_HEAD").read_text())
        # ... and this run still installed and tested its own branch
        self.assertEqual(marks.read_text() if marks.exists() else "(install never ran)", "pr-branch\n",
                         r.stdout + r.stderr)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"\nPRIVATE: PASS \(")
        self.assert_clean()

    def test_caller_trap_and_exit_code_are_kept(self) -> None:
        r = self.run_private(before="trap 'echo CALLER-EXIT-TRAP' EXIT", after='trap -p EXIT; exit 7')
        self.assertEqual(r.returncode, 7, r.stderr)
        lines = r.stdout.splitlines()
        self.assertTrue(lines[1].startswith("PRIVATE: PASS ("), r.stdout)
        # after run_private the caller's EXIT trap is exactly its own again, and runs at the end
        self.assertEqual(lines[2:], ["trap -- 'echo CALLER-EXIT-TRAP' EXIT", "CALLER-EXIT-TRAP"])
        self.assert_clean()


# ------------------------------------------------------------------------------------------------------- 2 and 3
# k8s/egress/egress.sh of a cluster whose network is closed (the real one: k8s/egress/scripts.test.mjs)
FAKE_EGRESS = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_EGRESS_LOG"
case "$1" in
  check) printf '%b' "${FAKE_CHECK-EGRESS_STATE=a-1:0\\nEGRESS_PROXY=http://10.96.7.7:3128\\nEGRESS_CLOSED=1.1.1.1:443 10.96.0.1:443\\nEGRESS_LIST_SHA=$(printf '0%.0s' {1..64})\\n}"
    exit "${FAKE_CHECK_RC:-0}" ;;
  state) echo "${FAKE_STATE-a-1:0}"; exit "${FAKE_STATE_RC:-0}" ;;
  denied) echo "2 gitlab.com:443 reason=not-in-allowlist" ;;
  *) exit 9 ;;
esac
"""


class DispatchCopy(Sandbox):
    """A copy of dispatch.sh (same bytes) in a temporary repo whose base branch is pushed to a fake origin."""

    BASE = "harness-base"

    def setUp(self) -> None:
        super().setUp()
        copy_into(self.root, *SCRIPTS, "k8s/agents/dispatch.sh", "k8s/agents/run.sh", "k8s/agents/job-template.yaml",
                  "k8s/agents/clean-logs.py",
                  "k8s/egress/preflight.mjs")
        write(self.root / "k8s/egress/egress.sh", FAKE_EGRESS)
        write(self.root / ".specify/scripts/approval.py", FAKE_APPROVAL)
        write(self.root / "CLAUDE.md", f"## Branches\n- Base branch: `{self.BASE}`. Change branches start from it.\n")
        write(self.root / "task.md", "## Goal\nDo the thing.\n")
        git(self.root, "checkout", "-q", "-b", self.BASE)
        self.commit_all("base")
        git(self.root, "push", "-q", "origin", self.BASE)
        self.configmaps = self.tmp / "configmaps.log"
        self.fake("kubectl", FAKE_KUBECTL)
        self.egress = self.tmp / "egress.log"
        self.env |= {"FAKE_CONFIGMAPS": str(self.configmaps), "FAKE_EGRESS_LOG": str(self.egress)}

    def dispatch(self, *args: str, pod_log: str = "") -> subprocess.CompletedProcess:
        return subprocess.run([BASH, str(self.root / "k8s/agents/dispatch.sh"), *args], cwd=self.root,
                              env={**self.env, "FAKE_POD_LOG": pod_log}, capture_output=True, text=True)

    def configmap_values(self) -> list[dict]:
        if not self.configmaps.exists():
            return []
        return [json.loads(line) for line in self.configmaps.read_text().splitlines()]


class PrivateWiringTest(DispatchCopy):
    PR = "https://example.invalid/pull/9"

    def setUp(self) -> None:
        super().setUp()
        self.plant_hidden("wiring", "hidden")  # run_private would go on to gh if it were called
        self.fake("gh", FAKE_GH_FAILS)

    def check(self, result: str, flags: tuple, started: bool) -> None:
        r = self.dispatch("wiring", "task.md", "--title", "T", *flags, pod_log=f"==> {result}")
        lines = r.stdout.splitlines()
        self.assertEqual(lines[-1], result, r.stdout + r.stderr)
        self.assertEqual(r.returncode, 0 if result.startswith("RESULT: SUCCESS") else 1)
        private = [line for line in lines if line.startswith("PRIVATE:") or line.startswith("Running hidden tests")]
        if started:
            # the positive control: same setup, the hidden run starts (and is skipped by the failing gh)
            self.assertEqual(private, ["PRIVATE: SKIPPED (cannot read PR branch)"])
            self.assertEqual(len(self.calls("gh")), 1)
        else:
            self.assertEqual(private, [])
            self.assertEqual(self.calls("gh"), [])
            self.assertEqual(sorted(p.name for p in (self.root / "k8s/agents/logs").iterdir()
                                    if "-private-" in p.name), [])
            self.assertFalse(self.state.exists())  # the hidden-test log folder is not even made

    def test_success_with_pr_starts_the_hidden_run(self) -> None:
        self.check(f"RESULT: SUCCESS pr={self.PR}", (), started=True)

    def test_failed_with_draft_pr_starts_the_hidden_run(self) -> None:
        self.check(f"RESULT: FAILED reason=review pr={self.PR}", (), started=True)

    def test_no_private_never_starts_it(self) -> None:
        self.check(f"RESULT: SUCCESS pr={self.PR}", ("--no-private",), started=False)

    def test_no_private_with_draft_pr_never_starts_it(self) -> None:
        self.check(f"RESULT: FAILED reason=review pr={self.PR}", ("--no-private",), started=False)

    def test_result_without_pr_never_starts_it(self) -> None:
        self.check("RESULT: FAILED reason=ci failed", (), started=False)

    def test_success_without_pr_never_starts_it(self) -> None:
        self.check("RESULT: SUCCESS branch=agent/x", (), started=False)


class DryRunCanaryTest(DispatchCopy):
    CHANGE = "001-canary"
    BUG = "20260102-canary"

    def setUp(self) -> None:
        super().setUp()
        self.canary = f"canary-{uuid.uuid4().hex}"
        self.plant_hidden(self.canary, self.canary)
        cdir = self.root / "specs/changes" / self.CHANGE
        write(cdir / "spec.md", "---\nkind: delta\nstatus: approved\n---\n# Spec\n")
        write(cdir / "tasks.md", "# Tasks\n\n- [ ] T001 do it — Scenarios: ABC-001-S1 — tier: fast (1 file)\n")
        self.repro = f"{PUBLIC[0]}/ABC-001-repro.test.ts"
        write(self.root / self.repro, "// public reproduction test\n")
        self.write_bug(self.repro)

    def write_bug(self, repro: str) -> None:
        bdir = self.root / "bugs" / self.BUG
        write(bdir / "report.md", "# Bug\n\n- **Violated scenario:** `ABC-001-S1`\n\n## Reproduction test\n\n"
                                  f"- Path: `{repro}`\n- Name: `ABC-001-S1 reproduces the bug`\n")
        write(bdir / "investigation.md", "# Investigation\n\n## Root cause\nx\n")

    def assert_no_leak(self, r: subprocess.CompletedProcess) -> None:
        for line in (r.stdout + r.stderr).splitlines():
            self.assertEqual(has_hidden(line), [], line)
            self.assertNotIn(self.canary, line)
        for cm in self.configmap_values():
            for key, value in cm["data"].items():
                self.assertEqual(has_hidden(value), [], key)
                self.assertNotIn(self.canary, value, key)
        # a dry run creates nothing: every kubectl call is a client-side dry run
        self.assertTrue(all("--dry-run=client" in c["args"] for c in self.calls("kubectl")), self.calls("kubectl"))

    def dry(self, *args: str) -> subprocess.CompletedProcess:
        r = self.dispatch(*args, "--title", "T", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.splitlines()[-1].startswith("RESULT: DRY-RUN "), r.stdout)
        return r

    def tar_listing(self, r: subprocess.CompletedProcess, name: str) -> list[str]:
        lines = r.stdout.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith(f"# {name} ("))
        out = []
        for line in lines[start + 1:]:
            if not line.startswith("#   "):
                break
            out.append(line[4:])
        return out

    def test_plain(self) -> None:
        r = self.dry("canary", "task.md")
        self.assert_no_leak(r)
        self.assertEqual([c["name"] for c in self.configmap_values()], ["task-canary"])

    def test_change(self) -> None:
        r = self.dry("canary", "-", "--change", self.CHANGE)
        self.assert_no_leak(r)
        listing = self.tar_listing(r, "spec.tgz")
        self.assertIn(f"specs/changes/{self.CHANGE}/tasks.md", listing)  # the listing really is there
        self.assertTrue(all(p.startswith("specs") for p in listing), listing)

    def test_bug(self) -> None:
        r = self.dry("canary", "-", "--bug", self.BUG)
        self.assert_no_leak(r)
        self.assertEqual(sorted(self.tar_listing(r, "bug.tgz")),
                         sorted([f"bugs/{self.BUG}/", f"bugs/{self.BUG}/report.md",
                                 f"bugs/{self.BUG}/investigation.md", self.repro]))

    def test_bug_with_a_hidden_reproduction_test_is_refused(self) -> None:
        for d in HIDDEN:
            with self.subTest(area=d):
                repro = f"{d}/ABC-001-repro.test.ts"
                write(self.root / repro, f"// {self.canary}\n")
                self.write_bug(repro)
                r = self.dispatch("canary", "-", "--bug", self.BUG, "--title", "T", "--dry-run")
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stdout.splitlines(), [
                    f"RESULT: FAILED reason=bugs/{self.BUG}/report.md: reproduction test '{repro}' is not a test file "
                    f"({CONFIG['stack']['testFile']}) under {hc.as_regex(PUBLIC)}"])
                self.assertNotIn(self.canary, r.stdout + r.stderr)
                self.assertEqual(self.calls("kubectl"), [])


# ---------------------------------------------------------------------------------------------------------------- 4
HIDDEN_RUNNER_WORDS = [*HIDDEN, "test:private", "typecheck:private", "tsconfig.private", "testPrivate",
                       "run_private", "private_package", "copy_private_tests", "argv private", "argv privateTypecheck"]


class PodManifestTest(unittest.TestCase):
    TEMPLATE = (REPO / "k8s/agents/job-template.yaml").read_text(encoding="utf-8")

    def test_volumes_are_script_task_and_ca_only(self) -> None:
        m = re.search(r"^      volumes:\n((?:        .*\n)+)", self.TEMPLATE, re.M)
        self.assertIsNotNone(m)
        volumes = re.findall(r"^        - name: (\S+)\n          (\w+):\n            name: (\S+)$", m.group(1), re.M)
        self.assertEqual(volumes, [("script", "configMap", "agent-script"), ("task", "configMap", "task-__JOB_ID__"),
                                   ("mwg-ca", "configMap", "mwg-ca")])
        self.assertEqual(len(re.findall(r"^        - ", m.group(1), re.M)), 3)  # nothing else in the list
        mounts = re.findall(r"- \{ name: (\S+), mountPath: (\S+) \}", self.TEMPLATE)
        self.assertEqual(mounts, [("script", "/scripts"), ("task", "/task"),
                                  ("mwg-ca", "/usr/local/share/ca-certificates/mwg")])
        for word in ("hostPath", "persistentVolumeClaim", "emptyDir", "nfs:", "csi:", "local:"):
            self.assertNotIn(word, self.TEMPLATE)

    def test_agent_script_configmap_is_run_sh_and_preflight_only(self) -> None:
        lines = [line for line in DISPATCH.read_text(encoding="utf-8").splitlines() if "agent-script" in line]
        self.assertEqual([line.split(" --dry-run")[0] for line in lines],
                         ['kubectl create configmap agent-script --from-file=run.sh="$DIR/run.sh" '
                          '--from-file=preflight.mjs="$ROOT/k8s/egress/preflight.mjs"'])

    def test_pod_files_name_no_hidden_test_runner(self) -> None:
        for rel in ("k8s/agents/run.sh", "k8s/agents/job-template.yaml"):
            text = (REPO / rel).read_text(encoding="utf-8").casefold()
            for word in HIDDEN_RUNNER_WORDS:
                with self.subTest(file=rel, word=word):
                    self.assertNotIn(word.casefold(), text)


# ---------------------------------------------------------------------------------------------------------------- 5
class HiddenNotTrackedTest(unittest.TestCase):
    def test_git_tracks_nothing_in_a_hidden_area(self) -> None:
        tracked = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"], check=True, capture_output=True,
                                 text=True).stdout.split("\0")
        self.assertGreater(len(tracked), 10)  # the listing works
        for d in HIDDEN:
            with self.subTest(area=d):
                self.assertEqual([f for f in tracked if f.casefold().startswith(d.casefold() + "/")], [])
                self.assertEqual(subprocess.run(["git", "-C", str(REPO), "ls-files", "--", d], check=True,
                                                capture_output=True, text=True).stdout, "")


if __name__ == "__main__":
    unittest.main()
