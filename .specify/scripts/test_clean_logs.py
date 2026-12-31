"""Tests of k8s/agents/clean-logs.py and of its call in dispatch.sh (G-16): which old logs go, and what never goes.

Run: python3 -m unittest discover -s .specify/scripts
Everything happens in temporary folders; the real log folders of this machine are never named here.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dispatch_hidden as tdh  # noqa: E402  (module import: its own test classes are not collected again)

SCRIPT = tdh.REPO / "k8s/agents/clean-logs.py"
spec = importlib.util.spec_from_file_location("clean_logs", SCRIPT)
clean_logs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(clean_logs)

DAY = 86400
STAMP = "2026-01-02T03-04-05"
JOB = f"task-1-{STAMP}.log"
HIDDEN = f"task-1-private-{STAMP}.log"


def old_file(path: Path, days: float = 31, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.utime(path, (time.time() - days * DAY,) * 2)
    return path


class CleanTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.logs = self.tmp / "logs"
        self.logs.mkdir()

    def run_script(self, *args: object) -> subprocess.CompletedProcess:
        r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True, cwd=self.tmp)
        self.assertNotIn("Traceback", r.stderr)
        return r

    def names(self) -> list[str]:
        return sorted(p.name for p in self.logs.iterdir())

    def test_only_logs_older_than_the_limit_go(self) -> None:
        old_file(self.logs / JOB, 30.01)
        young = old_file(self.logs / f"a-{STAMP}.log", 29.99)
        r = self.run_script(30, "job", self.logs)
        self.assertEqual((r.returncode, r.stdout), (0, f"Deleted 1 log(s) older than 30 days from {self.logs}\n"))
        self.assertEqual(self.names(), [young.name])
        self.assertEqual(self.run_script(30, "job", self.logs).stdout, "")  # nothing to say when nothing goes

    def test_a_file_of_exactly_the_limit_stays(self) -> None:
        now = 2_000_000_000
        f = old_file(self.logs / JOB)
        for age, gone in ((30 * DAY, 0), (30 * DAY + 1, 1)):
            os.utime(f, (now - age,) * 2)
            with mock.patch.object(clean_logs.time, "time", return_value=float(now)):
                self.assertEqual(clean_logs.clean(str(self.logs), clean_logs.NAMES["job"], 30), (gone, 0))

    def test_a_name_that_only_looks_like_a_log_stays(self) -> None:
        near = [f"{JOB}.gz", f"x {JOB}", f" {JOB}", f"{JOB}\n", f"a\n{JOB}", f"Task-1-{STAMP}.log", f"-{STAMP}.log", f"{STAMP}.log",
                f"task_1-{STAMP}.log", "task-1-2026-01-02.log", "task-1-2026-01-02T03-04-05x.log", "task-1.log", "notes.txt", ".gitkeep",
                f"{'a' * 43}-{STAMP}.log", f"upper-{STAMP}.LOG", "task-1-\u0662026-01-02T03-04-05.log"]
        for n in near:
            old_file(self.logs / n)
        before = self.names()
        self.assertEqual(len(before), len(near))
        self.assertEqual(self.run_script(30, "job", self.logs, "hidden", self.logs).stdout, "")
        self.assertEqual(self.names(), before)

    def test_the_hidden_folder_loses_hidden_logs_only(self) -> None:
        old_file(self.logs / JOB), old_file(self.logs / HIDDEN)
        self.run_script(30, "hidden", self.logs)
        self.assertEqual(self.names(), [JOB])

    def test_links_folders_and_subfolders_stay(self) -> None:
        outside = old_file(self.tmp / "outside" / JOB)
        (self.logs / f"link-{STAMP}.log").symlink_to(outside)
        (self.logs / f"gone-{STAMP}.log").symlink_to(self.tmp / "nowhere")
        for n in (f"link-{STAMP}.log", f"gone-{STAMP}.log"):
            os.utime(self.logs / n, (0, 0), follow_symlinks=False)
        old_file(self.logs / "sub" / JOB)
        (self.logs / f"dir-{STAMP}.log").mkdir()
        os.mkfifo(self.logs / f"pipe-{STAMP}.log")
        for n in ("dir", "pipe"):
            os.utime(self.logs / f"{n}-{STAMP}.log", (0, 0))
        before = self.names()
        self.assertEqual(self.run_script(30, "job", self.logs).stdout, "")
        self.assertEqual(self.names(), before)
        self.assertTrue(outside.exists() and (self.logs / "sub" / JOB).exists())

    def test_a_log_folder_that_is_a_link_is_left_alone(self) -> None:
        old_file(self.logs / JOB)
        link = self.tmp / "link"
        link.symlink_to(self.logs)
        r = self.run_script(30, "job", link)
        self.assertEqual(r.returncode, 0)
        self.assertRegex(r.stdout, r"^WARN: old logs of .*/link not deleted: ")
        self.assertEqual(self.names(), [JOB])

    def test_a_missing_folder_is_no_error_and_the_next_one_is_done(self) -> None:
        old_file(self.logs / HIDDEN)
        r = self.run_script(30, "job", self.tmp / "none", "hidden", self.logs)
        self.assertEqual((r.returncode, r.stdout), (0, f"Deleted 1 log(s) older than 30 days from {self.logs}\n"))

    def test_a_tracked_file_stays(self) -> None:
        tdh.git(self.tmp, "init", "-q")
        kept, gone = old_file(self.logs / JOB), old_file(self.logs / f"b-{STAMP}.log")
        tdh.git(self.tmp, "add", "-f", f"logs/{kept.name}")
        self.run_script(30, "job", self.logs)
        self.assertEqual(self.names(), [kept.name])
        self.assertFalse(gone.exists())
        # git is there but cannot tell: nothing goes
        old_file(gone)
        (self.tmp / ".git/index").write_text("broken")
        r = self.run_script(30, "job", self.logs)
        self.assertEqual((r.returncode, self.names()), (0, [gone.name, kept.name]))
        self.assertIn("not deleted: git cannot tell", r.stdout)

    def test_a_file_that_cannot_be_deleted_is_counted(self) -> None:
        old_file(self.logs / JOB)
        with mock.patch.object(clean_logs.os, "unlink", side_effect=PermissionError):
            self.assertEqual(clean_logs.clean(str(self.logs), clean_logs.NAMES["job"], 30), (0, 1))
        with mock.patch.object(clean_logs.os, "unlink", side_effect=FileNotFoundError):  # another dispatch took it
            self.assertEqual(clean_logs.clean(str(self.logs), clean_logs.NAMES["job"], 30), (0, 0))

    def test_a_wrong_call_deletes_nothing(self) -> None:
        old_file(self.logs / JOB)
        for args in ((), (30,), (30, "job"), ("0", "job", self.logs), ("-1", "job", self.logs), ("", "job", self.logs),
                     ("30d", "job", self.logs), (30, "other", self.logs), (30, "job", self.logs, "hidden")):
            with self.subTest(args):
                self.assertEqual(self.run_script(*args).returncode, 2)
        self.assertEqual(self.names(), [JOB])


class DispatchCleansTest(tdh.DispatchCopy):
    """The real dispatch.sh in a temporary repo, with its temporary HOME and XDG_STATE_HOME."""

    def setUp(self) -> None:
        super().setUp()
        self.job = old_file(self.root / "k8s/agents/logs" / JOB)
        self.hidden = old_file(self.state / HIDDEN, text="secret-canary")

    def go(self, *flags: str) -> subprocess.CompletedProcess:
        return self.dispatch("clean", "task.md", "--title", "T", *flags, pod_log="==> RESULT: FAILED reason=x")

    def left(self) -> list[bool]:
        return [self.job.exists(), self.hidden.exists()]

    def test_a_dispatch_deletes_the_old_logs_of_both_folders(self) -> None:
        for flags in (("--no-wait",), ()):
            with self.subTest(flags):
                old_file(self.job), old_file(self.hidden, text="secret-canary")
                r = self.go(*flags)
                self.assertEqual(self.left(), [False, False], r.stdout + r.stderr)
                self.assertEqual(r.stdout.count("Deleted 1 log(s) older than 30 days from "), 2)
                for text in ("secret-canary", HIDDEN):
                    self.assertNotIn(text, r.stdout + r.stderr)
        self.assertEqual(len(list(self.job.parent.iterdir())), 1)  # the log of this run stays

    def test_a_dry_run_or_a_refused_dispatch_deletes_nothing(self) -> None:
        self.assertIn("RESULT: DRY-RUN", self.go("--dry-run").stdout)
        self.assertIn("invalid --mode", self.go("--mode", "x").stdout)
        self.assertEqual(self.left(), [True, True])

    def test_an_error_does_not_stop_the_dispatch(self) -> None:
        want = self.go().stdout.splitlines()[-1]
        old_file(self.job)
        tdh.write(self.root / "k8s/agents/clean-logs.py", "raise SystemExit(3)\n")
        lines = self.go().stdout.splitlines()
        self.assertIn("WARN: old logs not deleted (see above)", lines)
        self.assertEqual((want, lines[-1]), ("RESULT: FAILED reason=x",) * 2)

    def test_without_an_absolute_home_only_the_job_logs_are_cleaned(self) -> None:
        self.env.pop("XDG_STATE_HOME"), self.env.pop("HOME")
        self.assertIn("RESULT: FAILED reason=x", self.go().stdout)
        self.assertEqual(self.left(), [False, True])


if __name__ == "__main__":
    unittest.main()
