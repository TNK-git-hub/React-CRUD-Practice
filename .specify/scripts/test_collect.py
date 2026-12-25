"""Tests of k8s/agents/collect.sh: opening the PR of a pod run, and running it again when the push or gh failed.

Run: python3 -m unittest discover -s .specify/scripts
The real script on a real temporary git repo with a bare origin; gh and kubectl are fake (DispatchCopy of
test_dispatch_hidden.py). DispatchPrFailureTest runs it through the real dispatch.sh.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import shlex
import shutil
import subprocess
import sys
import tarfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runs_csv  # noqa: E402
import test_dispatch_hidden as tdh  # noqa: E402

FAKE_GH = tdh.FAKE_LOGGER + """
a = sys.argv[1:]
if a[:2] == ["pr", "list"]:
    print(os.environ.get("FAKE_PRS", "[]"))
    sys.exit(int(os.environ.get("FAKE_LIST_RC", "0")))
if a[:2] == ["pr", "create"]:
    if os.environ.get("FAKE_CREATE_FAILS"):
        sys.stderr.write("pull request create failed: HTTP 403\\n")
        sys.exit(1)
    print("https://example.invalid/o/r/pull/7")
    sys.exit(0)
sys.exit(1)
"""
PR = "https://example.invalid/o/r/pull/7"


class CollectSandbox(tdh.DispatchCopy):
    JOB = "job"
    BRANCH = "agent/job-1700000000"

    def setUp(self) -> None:
        super().setUp()
        tdh.copy_into(self.root, "k8s/agents/collect.sh")
        self.fake("gh", FAKE_GH)
        self.log = self.tmp / "pod run.log"  # a space: the printed command must quote it
        self.sha = self.artifact()

    def artifact(self, files: dict[str, str] | None = None, draft: bool = False, bug: str = "") -> str:
        """Writes the log of a pod whose branch changes `files`; returns the commit of the branch."""
        pod = self.tmp / f"pod{len(list(self.tmp.glob('pod*')))}"
        subprocess.run([*tdh.GIT, "clone", "-q", "-b", self.BASE, str(self.origin), str(pod)], check=True)
        base = tdh.git(pod, "rev-parse", "HEAD").strip()
        for rel, text in (files or {"backend/src/a.ts": f"// {pod.name}\n"}).items():
            tdh.write(pod / rel, text)
        tdh.git(pod, "add", "-A")
        tdh.git(pod, "commit", "-q", "-m", f"work of {pod.name}")
        tdh.git(pod, "bundle", "create", "-q", str(pod / "branch.bundle"), f"{base}..HEAD")
        meta = {"job_id": self.JOB, "branch": self.BRANCH, "base_branch": self.BASE, "base_sha": base, "title": "Add a",
                "draft": draft, "result_reason": "review not approved" if draft else "", "bug": bug}
        tar = io.BytesIO()
        with tarfile.open(fileobj=tar, mode="w:gz") as t:
            for name, data in (("branch.bundle", (pod / "branch.bundle").read_bytes()),
                               ("meta.json", json.dumps(meta).encode()), ("pr-body.md", b"body\n")):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
        result = "FAILED reason=review not approved" if draft else "SUCCESS"
        self.log.write_text(f"==> METRICS tier=fast gate_red=0 mutation=ok\n==> ARTIFACT BEGIN {self.JOB}\n"
                            + base64.encodebytes(tar.getvalue()).decode()
                            + f"==> ARTIFACT END {self.JOB}\n==> RESULT: {result} artifact=ready\n")
        return tdh.git(pod, "rev-parse", "HEAD").strip()

    def collect(self, *args: str, **env: str) -> tuple[int, list[str]]:
        r = subprocess.run([tdh.BASH, str(self.root / "k8s/agents/collect.sh"), self.JOB, "--log", str(self.log), *args],
                           cwd=self.root, env={**self.env, **env}, capture_output=True, text=True)
        self.text = r.stdout + r.stderr
        return r.returncode, r.stdout.splitlines()

    def on_origin(self) -> str:
        out = tdh.git(self.root, "ls-remote", "origin", f"refs/heads/{self.BRANCH}")
        return out.split()[0] if out else ""

    def gh(self, sub: str) -> list[list[str]]:
        return [c["args"] for c in self.calls("gh") if c["args"][:2] == ["pr", sub]]

    def prs(self, **change: object) -> str:
        return json.dumps([{"url": PR.replace("/7", "/5"), "headRefOid": self.sha, "isCrossRepository": False, **change}])


class CollectTest(CollectSandbox):
    def assert_no_scratch_ref(self) -> None:
        self.assertEqual(tdh.git(self.root, "for-each-ref", "refs/collect"), "")

    def test_first_run_pushes_and_opens_the_pr(self) -> None:
        code, lines = self.collect()
        self.assertEqual((code, lines[-1]), (0, f"RESULT: SUCCESS pr={PR}"), self.text)
        self.assertEqual(self.on_origin(), self.sha)
        self.assertEqual(len(self.gh("create")), 1)
        self.assertIn("the hidden tests have NOT run", self.text)
        self.assertIn(f"  bash k8s/agents/dispatch.sh --hidden-only {PR}", lines)
        self.assert_no_scratch_ref()

    def test_the_hidden_tests_command_names_the_bug_and_another_base(self) -> None:
        self.artifact({"bugs/20260102-x/fix.md": "x\n"}, bug="20260102-x")
        tdh.write(self.root / "CLAUDE.md", "- Base branch: `main`.\n")
        code, lines = self.collect("--base", self.BASE)
        self.assertEqual(code, 0, self.text)
        self.assertIn(f"  bash k8s/agents/dispatch.sh --hidden-only {PR} --base {self.BASE} --bug 20260102-x", lines)

    def test_run_again_after_gh_failed(self) -> None:
        code, lines = self.collect(FAKE_CREATE_FAILS="1")
        self.assertEqual((code, lines[-1]), (1, f"RESULT: FAILED reason=gh pr create failed (branch {self.BRANCH} is pushed)"))
        self.assertIn("The hidden tests have NOT run on this branch", self.text)
        command = shlex.split(next(line for line in lines if line.startswith("  bash ")))
        self.assertEqual(command, ["bash", "k8s/agents/collect.sh", self.JOB, "--log", str(self.log), "--base", self.BASE])
        # the printed command, as it is
        r = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.stdout.splitlines()[-1], f"RESULT: SUCCESS pr={PR}", r.stdout + r.stderr)
        self.assertIn("already on origin at this commit: no push", r.stdout)
        self.assertEqual(self.on_origin(), self.sha)

    def test_the_pod_log_is_saved_when_it_came_from_kubectl(self) -> None:
        # bug caught: a printed --log that points to a temporary file, while the Job is gone 10 minutes later
        self.env["FAKE_POD_LOG"] = self.log.read_text()
        r = subprocess.run([tdh.BASH, "k8s/agents/collect.sh", self.JOB], cwd=self.root,
                           env={**self.env, "FAKE_CREATE_FAILS": "1"}, capture_output=True, text=True)
        command = shlex.split(next(line for line in r.stdout.splitlines() if line.startswith("  bash ")))
        self.assertEqual(Path(command[4]).parent, self.root / "k8s/agents/logs")
        r = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.stdout.splitlines()[-1], f"RESULT: SUCCESS pr={PR}", r.stdout + r.stderr)

    def test_run_again_after_the_push_failed(self) -> None:
        hook = self.origin / "hooks/pre-receive"
        tdh.write(hook, "#!/bin/sh\nexit 1\n", 0o755)
        code, lines = self.collect()
        self.assertEqual((code, lines[-1], self.on_origin()), (1, f"RESULT: FAILED reason=git push origin {self.BRANCH} failed", ""))
        hook.unlink()
        self.assertEqual(self.collect()[0], 0, self.text)
        self.assertEqual(self.on_origin(), self.sha)

    def test_another_commit_on_origin_is_never_overwritten(self) -> None:
        self.collect(FAKE_CREATE_FAILS="1")
        first, self.sha = self.sha, self.artifact()
        self.assertNotEqual(first, self.sha)
        for local in ("kept", "deleted"):
            with self.subTest(local_branch=local):
                if local == "deleted":
                    tdh.git(self.root, "branch", "-D", self.BRANCH)
                creates = len(self.gh("create"))
                code, lines = self.collect()
                self.assertEqual(code, 1)
                self.assertIn("already exists on origin at another commit", lines[-1])
                self.assertEqual(self.on_origin(), first)
                self.assertEqual(len(self.gh("create")), creates)

    def test_a_branch_that_appears_just_before_the_push_is_kept(self) -> None:
        # bug caught: a forced push. The ls-remote check cannot see this branch: only a push that is not forced keeps it
        other = self.artifact()
        pod = max(self.tmp.glob("pod[0-9]*"))
        tdh.git(pod, "push", "-q", "origin", "HEAD:refs/heads/elsewhere")  # the commit is on origin, the branch is not yet
        self.sha = self.artifact()
        self.assertEqual(self.on_origin(), "")
        real, raced = shlex.quote(shutil.which("git") or "git"), self.tmp / "raced"
        # git, except that someone else creates the branch right before `git push` runs
        self.fake("git", f'''#!/bin/sh
for a in "$@"; do
  if [ "$a" = push ]; then
    {real} --git-dir={shlex.quote(str(self.origin))} update-ref refs/heads/{self.BRANCH} {other} && : > {shlex.quote(str(raced))}
  fi
done
exec {real} "$@"
''')
        code, lines = self.collect()
        self.assertTrue(raced.exists(), self.text)
        self.assertEqual((code, lines[-1]), (1, f"RESULT: FAILED reason=git push origin {self.BRANCH} failed"), self.text)
        self.assertEqual(self.on_origin(), other)
        self.assertEqual(self.gh("create"), [])

    def test_a_local_branch_at_another_commit_is_kept(self) -> None:
        tdh.git(self.root, "branch", self.BRANCH, self.BASE)
        code, lines = self.collect()
        self.assertEqual(code, 1)
        self.assertIn("local branch", lines[-1])
        self.assertEqual(self.on_origin(), "")

    def test_an_open_pr_is_returned_not_opened_twice(self) -> None:
        self.collect(FAKE_CREATE_FAILS="1")
        code, lines = self.collect(FAKE_PRS=self.prs())
        self.assertEqual((code, lines[-1]), (0, f"RESULT: SUCCESS pr={PR.replace('/7', '/5')}"), self.text)
        self.assertEqual(len(self.gh("create")), 1)  # only the first, failed one
        listed = self.gh("list")[0]
        for flag, value in (("--head", self.BRANCH), ("--base", self.BASE), ("--state", "open")):
            self.assertEqual(listed[listed.index(flag) + 1], value)

    def test_a_pr_that_is_not_this_one_is_not_used(self) -> None:
        self.collect(FAKE_CREATE_FAILS="1")
        for name, change in (("another commit", {"headRefOid": "0" * 40}), ("a fork", {"isCrossRepository": True})):
            with self.subTest(name):
                self.assertEqual(self.collect(FAKE_PRS=self.prs(**change))[1][-1], f"RESULT: SUCCESS pr={PR}")

    def test_an_unknown_answer_about_prs_opens_nothing(self) -> None:
        self.collect(FAKE_CREATE_FAILS="1")
        for name, env in (("gh fails", {"FAKE_LIST_RC": "1"}), ("not JSON", {"FAKE_PRS": "<html>403</html>"})):
            with self.subTest(name):
                code, lines = self.collect(**env)
                self.assertEqual((code, lines[-1].startswith("RESULT: FAILED reason=gh pr list")), (1, True), self.text)
                self.assertEqual(len(self.gh("create")), 1)

    def test_the_checks_run_again_too(self) -> None:
        # a branch already on origin at the same commit does not skip the area check
        self.sha = self.artifact({"backend/src/a.ts": "x\n", ".claude/settings.json": "{}\n"})
        pod = sorted(self.tmp.glob("pod[0-9]*"))[-1]
        tdh.git(pod, "push", "-q", "origin", f"HEAD:refs/heads/{self.BRANCH}")
        code, lines = self.collect()
        self.assertEqual((code, lines[-1]), (1, "RESULT: FAILED reason=branch touches files outside the agent areas: .claude/settings.json"))
        self.assertEqual(self.calls("gh"), [])
        self.assertEqual(tdh.git(self.root, "branch", "--list", self.BRANCH), "")
        self.assert_no_scratch_ref()

    def test_a_failed_run_stays_failed_when_its_draft_pr_exists(self) -> None:
        self.sha = self.artifact(draft=True)
        self.collect(FAKE_CREATE_FAILS="1")
        code, lines = self.collect(FAKE_PRS=self.prs())
        self.assertEqual((code, lines[-1]), (1, f"RESULT: FAILED reason=review not approved pr={PR.replace('/7', '/5')}"))

    def test_dry_run_changes_nothing(self) -> None:
        for pushed in (False, True):
            with self.subTest(pushed=pushed):
                before = tdh.git(self.root, "for-each-ref"), self.on_origin()
                code, lines = self.collect("--dry-run")
                self.assertEqual((code, lines[-1].startswith("RESULT: DRY-RUN")), (0, True), self.text)
                self.assertEqual("DRY-RUN: no push" in self.text, pushed)
                self.assertEqual((tdh.git(self.root, "for-each-ref"), self.on_origin()), before)
                self.collect(FAKE_CREATE_FAILS="1")


class DispatchPrFailureTest(CollectSandbox):
    def run_dispatch(self) -> list[str]:
        r = self.dispatch(self.JOB, "task.md", "--title", "T", "--tier", "fast", pod_log=self.log.read_text())
        self.text = r.stdout + r.stderr
        return r.stdout.splitlines()

    def rows(self) -> list[dict]:
        with (self.root / runs_csv.REL).open(newline="") as f:
            return list(csv.DictReader(f))

    def outcome(self) -> list[tuple]:
        return [(r["tier"], r["result"], r["pod_result"], r["pr_result"], r["escalated"]) for r in self.rows()]

    def test_a_pr_that_cannot_be_opened_is_not_a_failure_of_the_pod(self) -> None:
        # bug caught: a good fast run counted as FAILED, or run again with strong, because a proxy refused the PR
        self.env["FAKE_CREATE_FAILS"] = "1"
        lines = self.run_dispatch()
        self.assertTrue(lines[-1].startswith("RESULT: FAILED reason=gh pr create failed"), self.text)
        self.assertNotIn("ESCALATE:", self.text)
        self.assertEqual(self.outcome(), [("fast", "FAILED", "SUCCESS", "failed", "")])
        self.assertIn("The hidden tests have NOT run on this branch", self.text)
        # the command it prints works with the log dispatch.sh saved
        command = shlex.split(next(line for line in lines if line.startswith("  bash ")))
        del self.env["FAKE_CREATE_FAILS"]
        r = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.stdout.splitlines()[-1], f"RESULT: SUCCESS pr={PR}", r.stdout + r.stderr)
        self.assertIn("the hidden tests have NOT run", r.stdout)

    def test_the_other_outcomes(self) -> None:
        lines = self.run_dispatch()
        self.assertEqual(lines[-1], f"RESULT: SUCCESS pr={PR}", self.text)
        self.assertNotIn("hidden tests have NOT run", self.text)  # dispatch.sh runs them itself
        self.assertEqual(self.outcome(), [("fast", "SUCCESS", "SUCCESS", "opened", "")])

    def test_a_draft_pr(self) -> None:
        self.artifact(draft=True)
        self.run_dispatch()
        self.assertEqual(self.outcome(), [("fast", "FAILED", "FAILED", "opened", "")])

    def test_a_pod_without_a_branch(self) -> None:
        self.log.write_text("==> RESULT: FAILED reason=agent made no changes\n")
        self.run_dispatch()
        self.assertEqual(self.outcome(), [("fast", "FAILED", "FAILED", "none", "")])


if __name__ == "__main__":
    unittest.main()
