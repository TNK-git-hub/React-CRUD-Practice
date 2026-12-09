"""Tests for stop-gate.sh and code-gate.sh, run as real subprocesses in a throwaway git repo with a fake `pnpm` on
PATH. The fake logs the arguments of every call, so the tests check the exact command lines of the TS profile
(the same ones the hooks ran before the stack profile).

Run: python3 -m unittest discover -s .claude/hooks
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / ".specify/scripts"))
import approval  # noqa: E402

COPIED = (".claude/hooks/stop-gate.sh", ".claude/hooks/code-gate.sh", ".specify/scripts/approval.py",
          ".specify/scripts/harness_config.py", ".claude/harness.json", approval.TEMPLATE)
BASH = shutil.which("bash") or "/bin/bash"  # absolute: some tests run the hook with a reduced PATH
POD_TASK_LINE = "POD_TASK_FILE=/task/task.md"  # the read-only task mount of an agent pod (k8s/agents/job-template.yaml)
POD = {"HARNESS_CI_GATE": "run.sh"}  # what run.sh puts on the `claude` command
BUG = "20261125-price-filter-ignores-max"
REPRO = "backend/test/public/price-filter.test.ts"
REPRO_TEST = "it('PROD-002-S2 max filters', () => { expect(filter(100)).toBe(3); });\n"
REPORT = f"""\
# Bug report: max ignored

## Expected

max 100 filters.

## Reproduction test

- Path: `{REPRO}`
- Name: `PROD-002-S2 max filters`
"""
INVESTIGATION = """\
# Investigation: 20261125-price-filter-ignores-max

## Evidence log

| 1 | test | fails |

## Root cause

- **Root cause:** the query builder drops `max`
- **Fix direction:** keep `max` in the builder

## Root cause gate

See approval.json.

## Stopped after 3 failed attempts

- Attempts: none yet
"""
# Fake pnpm: logs its arguments (one call per line), prints a few lines, exits with $FAKE_PNPM_EXIT, or with 1 when
# its arguments are exactly $FAKE_PNPM_FAIL_ON
FAKE_PNPM = """#!/bin/sh
echo "$*" >> "$FAKE_PNPM_MARKER"
echo "FAIL  backend/test/public/a.test.ts > ABC-001-S1"
echo "fake pnpm $*"
if [ -n "${FAKE_PNPM_FAIL_ON:-}" ] && [ "$*" = "$FAKE_PNPM_FAIL_ON" ]; then exit 1; fi
exit "${FAKE_PNPM_EXIT:-0}"
"""


class GateFixture(unittest.TestCase):
    """The throwaway repo and the helpers; no tests of its own."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name).resolve()
        self.root = base / "repo"
        self.bin = base / "bin"
        self.marker = base / "pnpm-called"
        for rel in COPIED:
            dst = self.root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / rel, dst)
        # The pod signal's second condition is the fixed path /task/task.md: point the copied hooks at a file of this
        # throwaway folder instead (not created here, see pod_task()), so no test depends on the machine's /task
        self.task_file = base / "task" / "task.md"
        for rel in (".claude/hooks/stop-gate.sh", ".claude/hooks/code-gate.sh"):
            hook = self.root / rel
            text = hook.read_text()
            self.assertEqual(text.count(f"\n{POD_TASK_LINE}\n"), 1, f"{rel} must set {POD_TASK_LINE} on one line")
            hook.write_text(text.replace(POD_TASK_LINE, f"POD_TASK_FILE={self.task_file}"))
        self.write("bugs/.gitkeep", "# bugs/\n")
        self.write("app.txt", "v1\n")
        self.bin.mkdir()
        pnpm = self.bin / "pnpm"
        pnpm.write_text(FAKE_PNPM)
        pnpm.chmod(0o755)
        self.git("init", "-q")
        self.commit("initial")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, rel: str, text: str) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                       cwd=self.root, check=True, capture_output=True)

    def commit(self, msg: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)

    HOOK = ".claude/hooks/stop-gate.sh"

    def run_gate(self, payload: dict | None = None, pnpm_exit: int = 1, **env: str) -> tuple[int, str]:
        e = {k: v for k, v in os.environ.items() if k not in ("SKIP_STOP_GATE", "HARNESS_CI_GATE")}
        e.update(CLAUDE_PROJECT_DIR=str(self.root), PATH=f"{self.bin}{os.pathsep}{e.get('PATH', '')}",
                 FAKE_PNPM_EXIT=str(pnpm_exit), FAKE_PNPM_MARKER=str(self.marker))
        e.update(env)
        r = subprocess.run([BASH, str(self.root / self.HOOK)], input=json.dumps(payload or {}),
                           cwd=self.root, env=e, capture_output=True, text=True)
        return r.returncode, r.stderr

    def pnpm_called(self) -> bool:
        return self.marker.exists()

    def pnpm_calls(self) -> list[str]:
        return self.marker.read_text().splitlines() if self.marker.exists() else []

    def set_stack(self, change) -> None:
        """Change the stack profile of the fake repo's harness.json (committed, so it is not a 'changed file')."""
        p = self.root / ".claude/harness.json"
        cfg = json.loads(p.read_text())
        change(cfg["stack"])
        p.write_text(json.dumps(cfg))
        self.commit("config")

    def pod_task(self) -> None:
        """The second condition of the pod signal: the task file of the pod's read-only mount exists."""
        self.task_file.parent.mkdir(parents=True, exist_ok=True)
        self.task_file.write_text("## Goal\nx\n")

    def with_app(self) -> None:
        self.write("package.json", '{"name": "app", "scripts": {"test": "x"}}\n')
        self.commit("app")

    def bug_record(self) -> Path:
        self.write(f"bugs/{BUG}/report.md", REPORT)
        self.write(f"bugs/{BUG}/investigation.md", INVESTIGATION)
        self.write(REPRO, REPRO_TEST)  # the reproduction test is part of the root-cause gate
        return self.root / "bugs" / BUG

    def approve_root_cause(self, folder: Path) -> None:
        """A valid approval.json built with approval.py's own functions (not the TTY-only approve command)."""
        mats = approval.materials(self.root, folder, "root-cause")
        entry = {"sha256": approval.digest(mats), "files": [label for label, _ in mats],
                 "at": "2026-11-25T00:00:00+00:00", "by": "terminal", "summary": "builder drops max"}
        (folder / approval.APPROVAL_FILE).write_text(json.dumps({"root-cause": entry}), encoding="utf-8")


class StopGateTest(GateFixture):
    # ---- unchanged exits ----
    def test_no_package_json(self) -> None:
        self.write("app.txt", "v2\n")
        code, _ = self.run_gate()
        self.assertEqual(code, 0)
        self.assertFalse(self.pnpm_called())

    def test_no_changed_file(self) -> None:
        self.with_app()
        code, _ = self.run_gate()
        self.assertEqual(code, 0)
        self.assertFalse(self.pnpm_called())

    def test_stop_hook_active(self) -> None:
        self.with_app()
        self.write("app.txt", "v2\n")
        code, _ = self.run_gate({"stop_hook_active": True})
        self.assertEqual(code, 0)
        self.assertFalse(self.pnpm_called())

    def test_skip_stop_gate(self) -> None:
        self.with_app()
        self.write("app.txt", "v2\n")
        code, _ = self.run_gate(SKIP_STOP_GATE="1")
        self.assertEqual(code, 0)
        self.assertFalse(self.pnpm_called())

    # ---- failing tests, no bug pending ----
    def test_failing_tests_block_with_no_weakening_message(self) -> None:
        self.with_app()
        self.write("app.txt", "v2\n")
        code, err = self.run_gate()
        self.assertEqual(code, 2)
        self.assertTrue(self.pnpm_called())
        self.assertIn("pnpm test is failing", err)
        self.assertIn("Do NOT edit, weaken, skip or delete tests to make them pass", err)
        self.assertIn("waiting for the user to decide", err)
        self.assertIn("FAIL  backend/test/public/a.test.ts > ABC-001-S1", err)

    def test_passing_tests(self) -> None:
        self.with_app()
        self.write("app.txt", "v2\n")
        code, _ = self.run_gate(pnpm_exit=0)
        self.assertEqual(code, 0)
        self.assertTrue(self.pnpm_called())

    # ---- the stack profile ----
    def test_runs_exactly_pnpm_test(self) -> None:
        # the TS profile's stack.commands.test is the command stop-gate ran before: `pnpm test`, nothing else
        self.with_app()
        self.write("app.txt", "v2\n")
        self.run_gate(pnpm_exit=0)
        self.assertEqual(self.pnpm_calls(), ["test"])

    def test_command_and_message_come_from_the_profile(self) -> None:
        self.set_stack(lambda s: s["commands"].update(test=["pnpm", "run", "unit", "--silent"]))
        self.with_app()
        self.write("app.txt", "v2\n")
        code, err = self.run_gate()
        self.assertEqual(code, 2)
        self.assertEqual(self.pnpm_calls(), ["run unit --silent"])
        self.assertIn("pnpm run unit --silent is failing", err)
        self.assertIn("Do NOT edit, weaken, skip or delete tests to make them pass", err)

    def test_app_marker_comes_from_the_profile(self) -> None:
        self.set_stack(lambda s: s.update(appMarker="pyproject.toml"))
        self.with_app()  # package.json is not this profile's marker
        self.write("app.txt", "v2\n")
        self.assertEqual(self.run_gate()[0], 0)
        self.assertFalse(self.pnpm_called())
        self.write("pyproject.toml", "[project]\nname = 'app'\n")
        self.assertEqual(self.run_gate()[0], 2)
        self.assertTrue(self.pnpm_called())

    def test_invalid_config_blocks(self) -> None:
        # fail-closed: harness.json invalid -> exit 2, even before the app marker is looked at
        for body in ("{not json", json.dumps({"version": 1})):
            with self.subTest(body=body):
                self.write(".claude/harness.json", body)
                code, err = self.run_gate()
                self.assertEqual(code, 2)
                self.assertIn(".claude/harness.json missing or invalid", err)
                self.assertFalse(self.pnpm_called())
        code, _ = self.run_gate({"stop_hook_active": True})
        self.assertEqual(code, 0)  # the second stop goes through

    def test_no_python_blocks(self) -> None:
        self.with_app()
        self.write("app.txt", "v2\n")
        no_python = self.root.parent / "no-python-bin"
        no_python.mkdir()
        for tool in ("cat", "grep", "git"):  # the commands the hook needs before it looks for python3
            os.symlink(shutil.which(tool), no_python / tool)
        code, err = self.run_gate(PATH=f"{self.bin}{os.pathsep}{no_python}")
        self.assertEqual(code, 2)
        self.assertIn("python3 not found", err)
        self.assertFalse(self.pnpm_called())

    # ---- agent pod: run.sh's ci_gate runs ci:local after the session ----
    def test_pod_signal_skips_tests_and_says_so(self) -> None:
        # bug caught: in the pod the full suite runs twice per round (here and in run.sh's ci_gate)
        self.with_app()
        self.write("app.txt", "v2\n")
        self.pod_task()
        code, err = self.run_gate(**POD)
        self.assertEqual(code, 0)
        self.assertFalse(self.pnpm_called())
        self.assertIn("[stop-gate] run.sh runs the full gate (ci:local) after this session: skipping pnpm test here.", err)

    def test_signal_needs_both_conditions(self) -> None:
        # bug caught: one condition alone (an env var exported on a developer machine, or a stray /task) would switch
        # the gate off outside the pod, where no ci_gate follows
        self.with_app()
        self.write("app.txt", "v2\n")
        for name, env, task in (("env only", POD, False), ("task file only", {}, True),
                                ("other value", {"HARNESS_CI_GATE": "1"}, True)):
            with self.subTest(name):
                if task:
                    self.pod_task()
                elif self.task_file.exists():
                    self.task_file.unlink()
                self.marker.unlink(missing_ok=True)
                code, err = self.run_gate(**env)
                self.assertEqual(code, 2)
                self.assertEqual(self.pnpm_calls(), ["test"])
                self.assertIn("pnpm test is failing", err)

    def test_pod_signal_does_not_skip_config_validation(self) -> None:
        # bug caught: an invalid harness.json would be let through in the pod instead of failing closed
        self.with_app()
        self.write("app.txt", "v2\n")
        self.pod_task()
        self.write(".claude/harness.json", "{not json")
        code, err = self.run_gate(**POD)
        self.assertEqual(code, 2)
        self.assertIn(".claude/harness.json missing or invalid", err)
        self.assertFalse(self.pnpm_called())

    # ---- bug flow: waiting for the root-cause approval ----
    def test_bug_without_root_cause_gate_skips_tests(self) -> None:
        self.with_app()
        self.bug_record()
        code, err = self.run_gate()
        self.assertEqual(code, 0)
        self.assertFalse(self.pnpm_called())
        self.assertIn(f"[stop-gate] bug {BUG} is waiting for the user to approve the root cause", err)

    def test_bug_with_matching_gate_runs_tests(self) -> None:
        self.with_app()
        self.approve_root_cause(self.bug_record())
        code, _ = self.run_gate()
        self.assertEqual(code, 2)
        self.assertTrue(self.pnpm_called())

    def test_bug_gate_changed_after_approval_skips_tests(self) -> None:
        self.with_app()
        self.approve_root_cause(self.bug_record())
        self.write(f"bugs/{BUG}/investigation.md",
                   INVESTIGATION.replace("keep `max` in the builder", "clamp `max` in the controller"))
        code, err = self.run_gate()
        self.assertEqual(code, 0)
        self.assertFalse(self.pnpm_called())
        self.assertIn(BUG, err)

    def test_reproduction_test_changed_after_approval_skips_tests(self) -> None:
        self.with_app()
        self.approve_root_cause(self.bug_record())
        self.write(REPRO, REPRO_TEST.replace("toBe(3)", "toBe(4)"))
        code, err = self.run_gate()
        self.assertEqual(code, 0)
        self.assertFalse(self.pnpm_called())
        self.assertIn(BUG, err)

    def test_reproduction_test_missing_runs_tests(self) -> None:
        self.with_app()
        self.bug_record()
        (self.root / REPRO).unlink()
        self.assert_tests_ran()

    def test_old_committed_bug_does_not_switch_gate_off(self) -> None:
        self.with_app()
        self.bug_record()  # no gate, but committed and unchanged
        self.commit("old bug record")
        self.write("app.txt", "v2\n")
        code, _ = self.run_gate()
        self.assertEqual(code, 2)
        self.assertTrue(self.pnpm_called())

    def test_only_gitkeep_changed_runs_tests(self) -> None:
        self.with_app()
        self.write("bugs/.gitkeep", "# bugs/ changed\n")
        code, _ = self.run_gate()
        self.assertEqual(code, 2)
        self.assertTrue(self.pnpm_called())

    # ---- fail-closed: an incomplete record or an approval.py error never switches the gate off ----
    def assert_tests_ran(self) -> None:
        code, err = self.run_gate()
        self.assertEqual(code, 2, err)
        self.assertTrue(self.pnpm_called())
        self.assertNotIn("skipping pnpm test", err)

    def test_bug_with_notes_only_runs_tests(self) -> None:
        self.with_app()
        self.write(f"bugs/{BUG}/notes.md", "first notes\n")
        self.assert_tests_ran()

    def test_bug_with_report_only_runs_tests(self) -> None:
        self.with_app()
        self.write(f"bugs/{BUG}/report.md", REPORT)
        self.assert_tests_ran()

    def test_bug_without_root_cause_section_runs_tests(self) -> None:
        self.with_app()
        self.write(f"bugs/{BUG}/report.md", REPORT)
        self.write(f"bugs/{BUG}/investigation.md", INVESTIGATION.replace("## Root cause\n", "## Findings\n"))
        self.assert_tests_ran()

    def test_broken_approval_json_runs_tests(self) -> None:
        self.with_app()
        folder = self.bug_record()
        (folder / approval.APPROVAL_FILE).write_text("{not json", encoding="utf-8")
        self.assert_tests_ran()

    def test_folder_not_named_like_a_bug_id_runs_tests(self) -> None:
        self.with_app()
        self.write("bugs/notes/todo.md", "x\n")
        code, _ = self.run_gate()
        self.assertEqual(code, 2)
        self.assertTrue(self.pnpm_called())


    # ---- approval.py crashed: exit 1 counts as pending only with this bug's pending line first ----
    # A stand-in approval.py: prints $STUB_STDOUT / $STUB_STDERR and exits $STUB_EXIT (the real one is in the tests
    # above; these pin how stop-gate reads verify's answer, whatever produced it)
    STUB_APPROVAL = (
        "import os, sys\n"
        "sys.stdout.write(os.environ.get('STUB_STDOUT', ''))\n"
        "sys.stderr.write(os.environ.get('STUB_STDERR', ''))\n"
        "sys.exit(int(os.environ.get('STUB_EXIT', '0')))\n"
    )
    PENDING_LINE = f"FAIL bugs/{BUG}: gate root-cause is not approved"

    def stub_approval(self) -> None:
        self.with_app()
        self.bug_record()
        self.write(".specify/scripts/approval.py", self.STUB_APPROVAL)

    def assert_blocked_as_crash(self, code: int, err: str) -> None:
        self.assertEqual(code, 2, err)
        self.assertIn(f"[stop-gate] approval.py verify --bug {BUG} crashed", err)
        self.assertNotIn("is waiting for the user", err)
        self.assertFalse(self.pnpm_called())  # blocked before the tests: the message is about approval.py

    def test_approval_py_import_crash_blocks(self) -> None:
        # bug caught: Python exits 1 on a failed import before main(); the old gate read that as "pending" and
        # skipped the tests in silence
        self.with_app()
        self.bug_record()
        real = (self.root / ".specify/scripts/approval.py").read_text()
        self.assertEqual(real.count("\nimport argparse\n"), 1)
        self.write(".specify/scripts/approval.py",
                   real.replace("\nimport argparse\n", "\nimport argparse\nimport module_that_does_not_exist\n"))
        code, err = self.run_gate()
        self.assert_blocked_as_crash(code, err)
        self.assertIn("exit 1", err)
        self.assertIn("ModuleNotFoundError", err)  # the traceback's last line is shown

    def test_exit_1_with_another_first_line_blocks(self) -> None:
        # bug caught: the pending line further down (after a stray print) would still count as pending
        self.stub_approval()
        code, err = self.run_gate(STUB_EXIT="1", STUB_STDOUT=f"debug: hello\n{self.PENDING_LINE}\n")
        self.assert_blocked_as_crash(code, err)
        self.assertIn("First line: debug: hello", err)

    def test_exit_1_with_pending_line_on_stderr_only_blocks(self) -> None:
        # bug caught: stdout and stderr read together, so a traceback or warning text decides the gate
        self.stub_approval()
        code, err = self.run_gate(STUB_EXIT="1", STUB_STDERR=self.PENDING_LINE + "\n")
        self.assert_blocked_as_crash(code, err)
        self.assertIn("First line: (none)", err)

    def test_exit_1_with_a_longer_first_line_blocks(self) -> None:
        # bug caught: a prefix match instead of equality
        self.stub_approval()
        code, err = self.run_gate(STUB_EXIT="1", STUB_STDOUT=self.PENDING_LINE + " yet\n")
        self.assert_blocked_as_crash(code, err)

    def test_exit_1_with_another_bugs_pending_line_blocks(self) -> None:
        # bug caught: the pending line of a different bug id (here one that starts like this id) switches this
        # bug's gate off
        self.stub_approval()
        for other in (f"FAIL bugs/{BUG}-2: gate root-cause is not approved",
                      "FAIL bugs/20261126-other-bug: gate root-cause changed since approval"):
            with self.subTest(other):
                code, err = self.run_gate(STUB_EXIT="1", STUB_STDOUT=other + "\n")
                self.assert_blocked_as_crash(code, err)

    def test_other_exit_codes_block(self) -> None:
        # bug caught: an exit code other than 0 / 1 / 2 (killed, a wrapper's 127...) runs the tests as if verify
        # had answered; it did not, so block and say approval.py crashed
        self.stub_approval()
        for rc in ("3", "127", "120"):
            with self.subTest(exit=rc):
                code, err = self.run_gate(STUB_EXIT=rc, STUB_STDOUT=self.PENDING_LINE + "\n")
                self.assert_blocked_as_crash(code, err)
                self.assertIn(f"exit {rc}", err)

    def test_id_with_regex_characters_does_not_match_another_bugs_line(self) -> None:
        # bug caught: a pattern built from the id ("a.b" matches "axb", "a+b" matches "aab"). The bug-id filter
        # of the hook lets no "." or "+" through, so the copied hook's filter is widened here to reach the check
        hook = self.root / self.HOOK
        text = hook.read_text()
        narrow = "[a-z0-9]+(-[a-z0-9]+)*)/"
        self.assertEqual(text.count(narrow), 1, "the bug-id filter of stop-gate.sh moved")
        hook.write_text(text.replace(narrow, "[a-z0-9.+]+(-[a-z0-9.+]+)*)/"))
        self.with_app()
        self.write(".specify/scripts/approval.py", self.STUB_APPROVAL)
        for id_, other in (("20261125-a.b", "20261125-axb"), ("20261125-a+b", "20261125-aab")):
            with self.subTest(id=id_):
                self.write(f"bugs/{id_}/report.md", REPORT)
                code, err = self.run_gate(STUB_EXIT="1",
                                          STUB_STDOUT=f"FAIL bugs/{other}: gate root-cause is not approved\n")
                self.assertEqual(code, 2, err)
                self.assertIn(f"[stop-gate] approval.py verify --bug {id_} crashed", err)
                self.assertFalse(self.pnpm_called())
                self.commit(id_)  # the next id is the only changed record
        # the widened filter still finds a pending record: the id itself does match its own line
        self.write("bugs/20261125-a.b/notes.md", "x\n")
        code, err = self.run_gate(STUB_EXIT="1", STUB_STDOUT="FAIL bugs/20261125-a.b: gate root-cause is not approved\n")
        self.assertEqual(code, 0, err)
        self.assertIn("[stop-gate] bug 20261125-a.b is waiting for the user", err)

    def test_id_with_glob_characters_does_not_match_another_bugs_line(self) -> None:
        # bug caught: a glob built from the id ([[ $first == ...$id... ]] with $id unquoted: "a?b" matches "axb").
        # The regex test above misses it ("." and "+" are literal in a glob). The bug-id filter of the hook lets no
        # "?" through, so the copied hook's filter is widened here to reach the check, as in the regex test
        hook = self.root / self.HOOK
        text = hook.read_text()
        narrow = "[a-z0-9]+(-[a-z0-9]+)*)/"
        self.assertEqual(text.count(narrow), 1, "the bug-id filter of stop-gate.sh moved")
        hook.write_text(text.replace(narrow, "[a-z0-9?]+(-[a-z0-9?]+)*)/"))
        self.with_app()
        self.write(".specify/scripts/approval.py", self.STUB_APPROVAL)
        id_ = "20261125-a?b"
        self.write(f"bugs/{id_}/report.md", REPORT)
        code, err = self.run_gate(STUB_EXIT="1",
                                  STUB_STDOUT="FAIL bugs/20261125-axb: gate root-cause is not approved\n")
        self.assertEqual(code, 2, err)
        self.assertIn(f"[stop-gate] approval.py verify --bug {id_} crashed", err)
        self.assertNotIn("is waiting for the user", err)
        self.assertFalse(self.pnpm_called())

    def test_pending_line_with_crlf_blocks(self) -> None:
        # bug caught: a match that lets text through after the pending line (a trailing "*" in a pattern, a strip
        # of the line): with CRLF output the first line is "...not approved\r", not the pending line
        self.stub_approval()
        code, err = self.run_gate(STUB_EXIT="1", STUB_STDOUT=self.PENDING_LINE + "\r\n")
        self.assert_blocked_as_crash(code, err)

    def test_pending_line_with_trailing_space_blocks(self) -> None:
        # bug caught: as above, with "...not approved " (a trailing space) as the first line
        self.stub_approval()
        code, err = self.run_gate(STUB_EXIT="1", STUB_STDOUT=self.PENDING_LINE + " \n")
        self.assert_blocked_as_crash(code, err)

class CodeGateTest(GateFixture):
    """code-gate.sh (code-writer's SubagentStop hook): the gate steps of the stack profile, in order."""

    HOOK = ".claude/hooks/code-gate.sh"

    def test_unchanged_exits(self) -> None:
        self.write("app.txt", "v2\n")
        self.assertEqual(self.run_gate()[0], 0)  # no package.json (the TS appMarker)
        self.commit("v2")
        self.with_app()
        self.assertEqual(self.run_gate()[0], 0)  # no changed file
        self.write("app.txt", "v3\n")
        self.assertEqual(self.run_gate({"stop_hook_active": True})[0], 0)
        self.assertFalse(self.pnpm_called())

    def test_runs_the_three_ts_steps_in_order(self) -> None:
        # the TS profile's gate is what code-gate ran before: pnpm lint; pnpm --filter frontend typecheck; pnpm test
        self.with_app()
        self.write("app.txt", "v2\n")
        code, _ = self.run_gate(pnpm_exit=0)
        self.assertEqual(code, 0)
        self.assertEqual(self.pnpm_calls(), ["lint", "--filter frontend typecheck", "test"])

    def test_first_failing_step_blocks_with_its_label(self) -> None:
        self.with_app()
        self.write("app.txt", "v2\n")
        code, err = self.run_gate(pnpm_exit=0, FAKE_PNPM_FAIL_ON="--filter frontend typecheck")
        self.assertEqual(code, 2)
        self.assertIn("typecheck frontend is failing. Make it pass before you report the task as done:", err)
        self.assertEqual(self.pnpm_calls(), ["lint", "--filter frontend typecheck"])  # pnpm test not run

    def test_steps_come_from_the_profile(self) -> None:
        self.set_stack(lambda s: s["commands"].update(gate=[{"label": "unit tests", "argv": ["pnpm", "unit"]}]))
        self.with_app()
        self.write("app.txt", "v2\n")
        code, err = self.run_gate()
        self.assertEqual(code, 2)
        self.assertIn("unit tests is failing", err)
        self.assertEqual(self.pnpm_calls(), ["unit"])

    def test_invalid_config_blocks_the_gate(self) -> None:
        self.write(".claude/harness.json", "{not json")
        code, err = self.run_gate()
        self.assertEqual(code, 2)
        self.assertIn("[code-gate] .claude/harness.json missing or invalid", err)
        self.assertFalse(self.pnpm_called())

    def test_pod_signal_skips_the_gate_and_says_so(self) -> None:
        # bug caught: once /work is trusted in the pod, lint + typecheck + tests would run here and again in ci_gate
        self.with_app()
        self.write("app.txt", "v2\n")
        self.pod_task()
        code, err = self.run_gate(**POD)
        self.assertEqual(code, 0)
        self.assertFalse(self.pnpm_called())
        self.assertIn("[code-gate] run.sh runs the full gate (ci:local) after this session: skipping the 3 gate steps here.",
                      err)

    def test_signal_needs_both_conditions(self) -> None:
        # bug caught: one condition alone would switch the gate off on a developer machine, where no ci_gate follows
        self.with_app()
        self.write("app.txt", "v2\n")
        for name, env, task in (("env only", POD, False), ("task file only", {}, True),
                                ("other value", {"HARNESS_CI_GATE": "1"}, True)):
            with self.subTest(name):
                if task:
                    self.pod_task()
                self.marker.unlink(missing_ok=True)
                code, _ = self.run_gate(pnpm_exit=0, **env)
                self.assertEqual(code, 0)
                self.assertEqual(self.pnpm_calls(), ["lint", "--filter frontend typecheck", "test"])

    def test_pod_signal_does_not_skip_config_validation(self) -> None:
        self.pod_task()
        self.write(".claude/harness.json", "{not json")
        code, err = self.run_gate(**POD)
        self.assertEqual(code, 2)
        self.assertIn("[code-gate] .claude/harness.json missing or invalid", err)
        self.assertFalse(self.pnpm_called())

    # ---- what code-gate does NOT skip (stop-gate does) ----
    def test_ignores_skip_stop_gate(self) -> None:
        # bug caught: SKIP_STOP_GATE (RED step of the test-writer) moved into code-gate would switch off the
        # code-writer's lint + typecheck + tests whenever the variable leaks into its session
        self.with_app()
        self.write("app.txt", "v2\n")
        code, _ = self.run_gate(pnpm_exit=0, SKIP_STOP_GATE="1")
        self.assertEqual(code, 0)
        self.assertEqual(self.pnpm_calls(), ["lint", "--filter frontend typecheck", "test"])
        self.marker.unlink()
        code, err = self.run_gate(SKIP_STOP_GATE="1")
        self.assertEqual(code, 2)
        self.assertIn("pnpm lint is failing", err)

    def test_ignores_a_pending_bug_record(self) -> None:
        # bug caught: the bug-flow skip copied into code-gate would let the code-writer report a fix as done with
        # failing gate steps while a bug record waits for its root-cause approval
        self.with_app()
        self.bug_record()
        # precondition: the record is pending, so stop-gate skips its tests here
        self.HOOK = StopGateTest.HOOK
        code, err = self.run_gate()
        self.assertEqual(code, 0)
        self.assertIn(f"[stop-gate] bug {BUG} is waiting for the user to approve the root cause", err)
        self.assertFalse(self.pnpm_called())
        self.HOOK = CodeGateTest.HOOK
        code, err = self.run_gate(pnpm_exit=0)
        self.assertEqual(code, 0)
        self.assertEqual(self.pnpm_calls(), ["lint", "--filter frontend typecheck", "test"])
        self.assertNotIn("waiting for the user", err)


if __name__ == "__main__":
    unittest.main()
