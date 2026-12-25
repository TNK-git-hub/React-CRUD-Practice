"""Tests of `dispatch.sh --hidden-only <PR>`: only the hidden tests, on a PR that is already open.

Run: python3 -m unittest discover -s .specify/scripts
The PR's code runs on the user's machine, so most cases are refusals: nothing may be installed or run. The real script
on a real temporary git repo with a bare origin; gh, pnpm and kubectl are fake (DispatchCopy of test_dispatch_hidden.py).
"""

from __future__ import annotations

import csv
import json
import shutil
import signal
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runs_csv  # noqa: E402
import test_dispatch_hidden as tdh  # noqa: E402
from test_tiers import FAKE_MKTEMP_HERE, FAKE_PNPM_CTRL_C  # noqa: E402

FAKE_GH = tdh.FAKE_LOGGER + """
a = sys.argv[1:]
if a[:2] == ["pr", "view"] and not os.environ.get("FAKE_GH_FAILS"):
    text = os.environ["FAKE_PR"]
    print(json.loads(text)["headRefName"] if a[a.index("--json") + 1] == "headRefName" else text)
    sys.exit(0)
sys.exit(1)
"""
FAILING = tdh.FAKE_PNPM.replace('"numFailedTests": 0, "numPassedTests": len(tests)',
                                '"numFailedTests": len(tests), "numPassedTests": 0').replace('"passed"', '"failed"')
# git that, right after the branch was fetched for this run, moves the branch on origin to FAKE_NEXT_SHA
FAKE_GIT_MOVES = tdh.FAKE_LOGGER + """
import subprocess
a = sys.argv[1:]
real = os.environ["FAKE_REAL_GIT"]
r = subprocess.run([real, *a])
if "fetch" in a and "refs/hidden-run/" in a[-1]:
    subprocess.run([real, "--git-dir", os.environ["FAKE_ORIGIN"], "update-ref", "refs/heads/" + os.environ["FAKE_BRANCH"],
                    os.environ["FAKE_NEXT_SHA"]], check=True)
sys.exit(r.returncode)
"""


class HiddenOnlyTest(tdh.DispatchCopy):
    PR = "https://example.invalid/o/r/pull/9"
    BRANCH = "agent/late-1700000000"
    CANARY = "secret-canary"

    def setUp(self) -> None:
        super().setUp()
        for pkg in tdh.CONFIG["packages"]:
            tdh.write(self.root / pkg / "package.json", "{}\n")
        self.commit_all("app")
        tdh.git(self.root, "push", "-q", "origin", self.BASE)
        self.plant_hidden("late", self.CANARY)
        self.fake("gh", FAKE_GH)
        self.fake("pnpm", tdh.FAKE_PNPM)
        self.fake("mktemp", FAKE_MKTEMP_HERE)
        self.env |= {"FAKE_BRANCH": self.BRANCH, "FAKE_SEEN": str(self.tmp / "seen.log"), "FAKE_ORIGIN": str(self.origin),
                     "FAKE_TEST_FILE": tdh.CONFIG["stack"]["testFile"], "FAKE_MARKS": str(self.tmp / "marks"),
                     "FAKE_REAL_GIT": shutil.which("git") or "/usr/bin/git",
                     "FAKE_REAL_MKTEMP": shutil.which("mktemp") or "/usr/bin/mktemp"}
        self.sha = self.push({"backend/src/a.ts": "// 1\n"})

    def push(self, files: dict[str, str | None], branch: str = BRANCH, start: str = "") -> str:
        """A commit with `files` (None: deleted) on top of `start` (the base branch), pushed as `branch`; its id."""
        work = self.tmp / "agent"
        subprocess.run(["rm", "-rf", str(work)], check=True)
        subprocess.run([*tdh.GIT, "clone", "-q", "-b", self.BASE, str(self.origin), str(work)], check=True)
        if start:
            tdh.git(work, "checkout", "-q", "--detach", start)
        for rel, text in files.items():
            if text is None:
                (work / rel).unlink()
            else:
                tdh.write(work / rel, text)
        tdh.git(work, "add", "-A")
        tdh.git(work, "commit", "-q", "-m", "agent work")
        tdh.git(work, "push", "-q", "--force", "origin", f"HEAD:refs/heads/{branch}")
        return tdh.git(work, "rev-parse", "HEAD").strip()

    def go(self, *args: str, pr: str = "9", raw: str | None = None, **change: object) -> tuple[int, list[str]]:
        answer = {"state": "OPEN", "isCrossRepository": False, "headRefName": self.BRANCH, "headRefOid": self.sha,
                  "baseRefName": self.BASE, "url": self.PR, **change}
        self.env["FAKE_PR"] = json.dumps(answer) if raw is None else raw
        self.calls_log.unlink(missing_ok=True)
        r = self.dispatch("--hidden-only", pr, *args)
        self.text = r.stdout + r.stderr
        self.assertEqual(self.calls("kubectl"), [])  # never a Job
        self.assertNotIn("ESCALATE", self.text)
        self.assertNotIn(self.CANARY, self.text)
        self.assertNotIn("ABC-00", self.text)  # nor a name of a hidden test file
        return r.returncode, r.stdout.splitlines()

    def rows(self) -> list[dict]:
        path = self.root / runs_csv.REL
        if not path.exists():
            return []
        with path.open(newline="") as f:
            return list(csv.DictReader(f))

    def assert_clean(self) -> None:
        left = [p.name for p in self.state.iterdir() if not p.name.endswith(".log")] if self.state.exists() else []
        self.assertEqual(left, [])
        self.assertEqual(tdh.git(self.root, "worktree", "list", "--porcelain").count("worktree "), 1)
        self.assertEqual(tdh.git(self.root, "for-each-ref", "refs/hidden-run"), "")
        self.assertEqual(list((self.tmp / "mktemp").iterdir()), [])

    def assert_refused(self, code: int, lines: list[str], why: str) -> None:
        self.assertEqual((code, lines[-1].startswith("RESULT: FAILED reason=")), (1, True), self.text)
        self.assertIn(why, "\n".join(lines))
        self.assertEqual(self.calls("pnpm"), [])  # nothing of the PR was installed or run
        self.assertNotIn("PASS", self.text)
        self.assert_clean()

    # ---- the three outcomes
    def test_pass(self) -> None:
        runs_csv.append(self.root, {"job": "late", "runtime": "claude", "hidden": "SKIPPED", "result": "SUCCESS"})
        before = (self.root / runs_csv.REL).read_text()
        for pr in ("9", self.PR):
            with self.subTest(pr):
                code, lines = self.go(pr=pr)
                self.assertEqual((code, lines[-1]), (0, f"RESULT: HIDDEN-PASS pr={self.PR} commit={self.sha}"), self.text)
                self.assertIn(f"PR {self.PR}: branch {self.BRANCH}, commit {self.sha}", lines)
                self.assertEqual(len([line for line in lines if line.startswith("PRIVATE: PASS (")]), 1)
                self.assert_clean()
        self.assertTrue((self.root / runs_csv.REL).read_text().startswith(before))  # the old row is as it was
        row = self.rows()[1]
        self.assertEqual({k: v for k, v in row.items() if v and k not in ("date", "seconds")},
                         {"job": "late", "runtime": "hidden-only", "hidden": "PASS", "reason": f"commit {self.sha}", "pr": self.PR})

    def test_fail(self) -> None:
        self.assertNotIn('"passed"', FAILING)
        self.fake("pnpm", FAILING)
        code, lines = self.go()
        self.assertEqual((code, lines[-1]), (1, f"RESULT: FAILED reason=hidden tests failed on commit {self.sha} pr={self.PR}"))
        self.assertEqual([(r["hidden"], r["result"], r["pod_result"]) for r in self.rows()], [("FAIL", "", "")])
        self.assert_clean()

    def test_skipped_is_not_a_pass(self) -> None:
        want = f"RESULT: FAILED reason=hidden tests did NOT run on commit {self.sha} (not a pass) pr={self.PR}"
        self.fake("pnpm", tdh.FAKE_LOGGER + "sys.exit(1)\n")
        code, lines = self.go()
        self.assertEqual((code, lines[-1]), (1, want))
        self.assertIn("PRIVATE: SKIPPED (pnpm install failed", self.text)
        for d in tdh.HIDDEN:
            shutil.rmtree(self.root / d)
        code, lines = self.go()
        self.assertEqual((code, lines[-1]), (1, want))
        self.assertIn("PRIVATE: SKIPPED (no hidden tests on this machine)", lines)
        self.assertEqual([r["hidden"] for r in self.rows()], ["SKIPPED", "SKIPPED"])
        self.assert_clean()

    # ---- refusals, from what gh says about the PR
    def test_prs_that_are_refused(self) -> None:
        for name, change, why in (
                ("fork", {"isCrossRepository": True}, "comes from a fork"),
                ("closed", {"state": "CLOSED"}, "is not open"),
                ("merged", {"state": "MERGED"}, "is not open"),
                ("not an agent branch", {"headRefName": "001-feature"}, "is not on an agent/"),
                ("agent/ inside the name", {"headRefName": "x/agent/late-1"}, "is not on an agent/"),
                ("no number at the end", {"headRefName": "agent/late"}, "is not on an agent/"),
                ("a path in the name", {"headRefName": "agent/../../x-1"}, "is not on an agent/"),
                ("another base", {"baseRefName": "main"}, "goes into another branch"),
                ("no commit", {"headRefOid": "HEAD"}, "gave no commit"),
                ("fork unknown", {"isCrossRepository": None}, "unexpected answer"),
                ("another number", {"url": self.PR.replace("/9", "/8")}, "unexpected answer")):
            with self.subTest(name):
                code, lines = self.go(**change)
                self.assert_refused(code, lines, why)
                self.assertFalse(self.state.exists())  # it never got to the hidden run
        self.assertEqual(self.rows(), [])

    def test_a_pr_of_another_repo(self) -> None:
        code, lines = self.go(pr="https://example.invalid/other/r/pull/9")
        self.assert_refused(code, lines, "is not a PR of this repo")
        self.assertEqual(self.calls("gh")[0]["args"][2], "9")  # gh is asked about this repo's PR 9, not about the URL

    def test_no_answer_from_gh(self) -> None:
        for raw in ("", "<html>403</html>", "[]", '{"state": "OPEN"}'):
            with self.subTest(raw):
                self.assert_refused(*self.go(raw=raw), "unexpected answer")
        self.env["FAKE_GH_FAILS"] = "1"
        self.assert_refused(*self.go(), "cannot read PR")

    def test_arguments(self) -> None:
        for args, pr in (((), "x; id"), ((), "--base"), (("--tier", "strong"), "9"), (("--escalate", "x"), "9"),
                         (("--no-private",), "9"), (("--bug", "../x"), "9")):
            with self.subTest(args=args, pr=pr):
                code, _ = self.go(*args, pr=pr)
                self.assertNotEqual(code, 0)
                self.assertEqual(self.calls(), [])

    # ---- refusals, from the commit itself
    def test_files_outside_the_agent_areas(self) -> None:
        for name, files, bad in (
                ("a script pnpm install would run", {"package.json": "{}\n", "backend/src/a.ts": "x\n"}, "package.json"),
                ("a package file", {"backend/package.json": '{"scripts": {}}\n'}, "backend/package.json"),
                ("a deleted file", {"backend/package.json": None}, "backend/package.json"),
                ("wider areas for itself", {".claude/harness.json": "{}\n"}, ".claude/harness.json"),
                ("a planted hidden test", {tdh.HIDDEN[0] + "/x.ts": "x\n"}, tdh.HIDDEN[0] + "/x.ts")):
            with self.subTest(name):
                self.sha = self.push(files)
                code, lines = self.go()
                self.assert_refused(code, lines, f"PRIVATE: SKIPPED (files outside the agent areas: {bad})")

    def test_the_areas_are_those_of_the_base_commit(self) -> None:
        # bug caught: areas read from the working tree of this machine
        self.sha = self.push({"backend/docs/x.md": "x\n"})
        path = self.root / ".claude/harness.json"
        cfg = json.loads(path.read_text())
        cfg["areas"]["src"].append("backend/docs")
        path.write_text(json.dumps(cfg))
        self.assert_refused(*self.go(), "files outside the agent areas: backend/docs/x.md")

    def test_a_bug_record_needs_its_id(self) -> None:
        bug = "20260102-late"
        self.sha = self.push({f"bugs/{bug}/fix.md": "x\n", "backend/src/a.ts": "x\n"})
        self.assert_refused(*self.go(), f"files outside the agent areas: bugs/{bug}/fix.md")
        self.assert_refused(*self.go("--bug", "20260102-other"), f"files outside the agent areas: bugs/{bug}/fix.md")
        self.assertEqual(self.go("--bug", bug)[0], 0, self.text)

    def test_a_branch_that_moved_before_the_fetch(self) -> None:
        now = self.push({"backend/src/a.ts": "// 2\n"})
        self.assertNotEqual(now, self.sha)
        code, lines = self.go()  # gh answered with the commit before
        self.assert_refused(code, lines, f"the branch is now at {now[:12]}, not at the PR's commit {self.sha[:12]}")

    def test_a_branch_that_moves_after_the_check(self) -> None:
        # bug caught: one commit checked, another one run
        self.sha = self.push({"backend/src/MARK": "checked"})
        self.env["FAKE_NEXT_SHA"] = self.push({"package.json": "{}\n", "backend/src/MARK": "moved"}, "elsewhere")
        self.fake("git", FAKE_GIT_MOVES)
        self.fake("pnpm", tdh.FAKE_PNPM_MARK.replace('"MARK"', '"backend/src/MARK"'))
        code, lines = self.go()
        self.assertEqual((code, lines[-1]), (0, f"RESULT: HIDDEN-PASS pr={self.PR} commit={self.sha}"), self.text)
        self.assertEqual((self.tmp / "marks").read_text(), "checked")
        self.assertEqual(tdh.git(self.origin, "rev-parse", self.BRANCH).strip(), self.env["FAKE_NEXT_SHA"])

    # ---- interrupted
    def test_a_signal_leaves_nothing_behind(self) -> None:
        self.fake("pnpm", FAKE_PNPM_CTRL_C)
        self.go(state="CLOSED")  # sets FAKE_PR
        self.env["FAKE_PR"] = self.env["FAKE_PR"].replace("CLOSED", "OPEN")
        for sig, want in (("INT", 130), ("TERM", 143), ("HUP", 129)):
            with self.subTest(sig):
                r = subprocess.run([tdh.BASH, "-c", 'export FAKE_KILL_PID=$$; exec "$0" "$@"', tdh.BASH,
                                    str(self.root / "k8s/agents/dispatch.sh"), "--hidden-only", "9"], cwd=self.root,
                                   env={**self.env, "FAKE_KILL_SIG": sig}, capture_output=True, text=True,
                                   start_new_session=True,
                                   preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
                self.assertEqual(r.returncode, want, r.stdout + r.stderr)
                self.assertIn("\nRunning hidden tests on ", r.stdout)
                self.assertNotRegex(r.stdout, r"(?m)^(PRIVATE|RESULT):")
                self.assertEqual(self.rows(), [])
                self.assert_clean()


if __name__ == "__main__":
    unittest.main()
