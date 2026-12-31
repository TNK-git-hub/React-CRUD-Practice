"""Tests for the CI de-duplication of k8s/agents/run.sh: in the pod, `pnpm ci:local` runs once per round, in ci_gate.

Run: python3 -m unittest discover -s .specify/scripts
- The writers' allowed tools hold neither `pnpm ci:local` nor a command that runs the whole suite (bare `pnpm test`,
  `pnpm --filter <pkg> test:*`): only `-t=<scenario ID>` and `test/public/<file>` forms, for every package.
- run_agent puts HARNESS_CI_GATE=run.sh (half of the pod signal of stop-gate.sh / code-gate.sh) on the `claude`
  command only, and SKIP_STOP_GATE=1 for the read-only roles. Checked by running the real function with a fake `claude`.
- No prompt or task text still tells an agent to run `pnpm ci:local` itself.
The hooks' side of the signal is tested in .claude/hooks/test_stop_gate.py.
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
import harness_config as hc  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
RUN_SH = REPO / "k8s/agents/run.sh"
BASH = shutil.which("bash") or "/bin/bash"
PACKAGES = hc.get(json.loads((REPO / ".claude/harness.json").read_text(encoding="utf-8")), "packages")
READ_ONLY = ("code-planner", "test-planner", "code-reviewer", "test-critic", "security-reviewer")
WRITERS = ("code-writer", "test-writer")


def run_sh() -> str:
    return RUN_SH.read_text(encoding="utf-8")


def between(text: str, start: str, end: str) -> str:
    """The lines of run.sh from the first line starting with `start` to the first later line starting with `end`."""
    m = re.search(rf"^{re.escape(start)}.*?(?=^{re.escape(end)})", text, re.S | re.M)
    assert m, f"block {start!r} .. {end!r} not found in {RUN_SH}"
    return m.group(0)


# The block "users" of run.sh needs root and Linux: it is tested in a container (k8s/agents/attacks/). The tests of the other
# blocks run as one user, in the working tree, with these stand-ins; as_gate keeps its one promise that matters to them:
# no Claude token.
USERS_STUB = """
AGENT_UID=2001; GATE_UID=2002; AGENT_ENV=" "; AGENT_HOME="${TMPDIR:-/tmp}"; GATE_WHY=""; DENY_REVIEWER=("Bash(pnpm test:*)"); REVIEW_NOTE=""
GATE="$PWD"; GATE_HOME="$(mktemp -d "${TMPDIR:-/tmp}/gate-home.XXXXXX")"
as_user() { shift 3; "$@"; }
as_gate() { env -u CLAUDE_CODE_OAUTH_TOKEN "$@"; }
in_gate() { as_gate "$@"; }
timed() { shift; "$@"; }
new_home() { rm -rf "$2"; mkdir -p "$2"; }
gate_copy() { new_home x "$GATE_HOME"; }
open_area() { :; }; close_area() { :; }; end_user() { :; }; has_token() { return 1; }; no_token() { :; }
quote() { sed 's/^/    : /'; }
"""


def tool_list(name: str) -> list[str]:
    """The array `name` of run.sh as bash builds it (the tool arrays are plain assignments, no command runs)."""
    block = between(run_sh(), "TASK_TEST_CMDS=(", "RULES_CODE=")
    out = subprocess.run([BASH, "-c", block + f'\nprintf "%s\\n" "${{{name}[@]}}"'],
                         capture_output=True, text=True, check=True).stdout
    return out.splitlines()


class WriterToolsTest(unittest.TestCase):
    def test_writers_cannot_run_ci_local_or_the_whole_suite(self) -> None:
        # bug caught: a writer that may run ci:local or `pnpm test` repeats the full run ci_gate does right after it
        for name in ("TOOLS_CODE_WRITER", "TOOLS_TEST_WRITER"):
            with self.subTest(name):
                tools = tool_list(name)
                self.assertNotIn("Bash(pnpm ci:local)", tools)
                self.assertNotIn("Bash(pnpm test)", tools)
                tests = [t for t in tools if re.search(r"\btest\b", t) and "typecheck" not in t]
                for t in tests:
                    self.assertRegex(t, r"^Bash\(pnpm --filter [A-Za-z0-9._-]+ test (-t=\*|test/public/\*)\)$")
                self.assertEqual(sorted(tests), sorted(
                    [f"Bash(pnpm --filter {p} test -t=*)" for p in PACKAGES]
                    + [f"Bash(pnpm --filter {p} test test/public/*)" for p in PACKAGES]))

    def test_writers_keep_lint_and_typecheck(self) -> None:
        # bug caught: narrowing the test commands also took away the cheap checks a writer runs before it stops
        for name in ("TOOLS_CODE_WRITER", "TOOLS_TEST_WRITER"):
            with self.subTest(name):
                tools = tool_list(name)
                self.assertIn("Bash(pnpm lint)", tools)
                self.assertIn("Bash(pnpm --filter frontend typecheck)", tools)
                for p in PACKAGES:
                    self.assertIn(f"Bash(pnpm --filter {p} typecheck:test)", tools)


FAKE_CLAUDE = """#!/bin/sh
{
  echo "args=$*"
  echo "HARNESS_CI_GATE=${HARNESS_CI_GATE-<unset>}"
  echo "SKIP_STOP_GATE=${SKIP_STOP_GATE-<unset>}"
} > "$FAKE_CLAUDE_LOG"
echo '{"type":"result","subtype":"success","result":"fake answer","modelUsage":{},"total_cost_usd":0}'
"""


class RunAgentEnvTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        (self.tmp / "bin").mkdir()
        fake = self.tmp / "bin" / "claude"
        fake.write_text(FAKE_CLAUDE)
        fake.chmod(0o755)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def call(self, role: str, exported: dict | None = None) -> dict:
        """Runs the real run_agent of run.sh for `role` with a fake claude; returns what claude saw, plus what the
        calling shell sees afterwards (`after`: HARNESS_CI_GATE in the script's own environment)."""
        func = between(run_sh(), "READ_ONLY_ROLES=", "# Files changed since a SHA")
        log = self.tmp / "claude.log"
        script = (USERS_STUB + "log() { :; }\nnoenv() { \"$@\"; }\nUSE_N=0; USE_UNKNOWN=0; USE_IN=0; USE_OUT=0; USE_COST=0; USE_MODELS=; USE_MATCH=yes\nJOB_ID=t\nMODEL=test-model; MAX_TURNS=7; MAX_USD=5; LIMIT_HITS=0\n" + func
                  + f'\nrun_agent {role} "{self.tmp}/out.txt" "the prompt" Read "Bash(pnpm lint)" >/dev/null\n'
                  + 'echo "after=${HARNESS_CI_GATE-<unset>}"\n')
        env = {k: v for k, v in os.environ.items() if k not in ("HARNESS_CI_GATE", "SKIP_STOP_GATE")}
        env.update(PATH=f"{self.tmp / 'bin'}{os.pathsep}{env.get('PATH', '')}", FAKE_CLAUDE_LOG=str(log))
        env.update(exported or {})
        r = subprocess.run([BASH, "-c", script], env=env, capture_output=True, text=True, check=True)
        seen = dict(line.split("=", 1) for line in log.read_text().splitlines())
        seen["after"] = r.stdout.strip().rsplit("after=", 1)[1]
        return seen

    def test_every_role_gets_the_pod_signal_on_the_claude_command_only(self) -> None:
        # bug caught: without it stop-gate runs the full suite in the pod again; exported, it would leak to the
        # commands the script runs itself
        for role in WRITERS + READ_ONLY:
            with self.subTest(role):
                seen = self.call(role)
                self.assertEqual(seen["HARNESS_CI_GATE"], "run.sh")
                self.assertEqual(seen["after"], "<unset>")
                self.assertTrue(seen["args"].startswith(f"-p --output-format json --model test-model --agent {role} --max-turns 7 --max-budget-usd 5 the prompt "
                                                        + ("--disallowedTools Bash(pnpm test:*) " if role in READ_ONLY else "")
                                                        + "--allowedTools Read"), seen["args"])

    def test_read_only_roles_skip_stop_gate_writers_do_not(self) -> None:
        # bug caught: test-critic arbitrating on a dirty tree got stop-gate's "tests are failing" block for code it
        # did not write; a writer that got SKIP_STOP_GATE by default would lose its gate outside the RED step
        for role in READ_ONLY:
            with self.subTest(role):
                self.assertEqual(self.call(role)["SKIP_STOP_GATE"], "1")
        for role in WRITERS:
            with self.subTest(role):
                self.assertEqual(self.call(role)["SKIP_STOP_GATE"], "<unset>")
                # the RED step still exports SKIP_STOP_GATE=1 around the test-writer: it reaches claude as before
                self.assertEqual(self.call(role, {"SKIP_STOP_GATE": "1"})["SKIP_STOP_GATE"], "1")

    def test_claude_runs_only_through_run_agent(self) -> None:
        # bug caught: a second `claude -p` call would start a session without the pod signal
        calls = [line for line in run_sh().splitlines()
                 if re.search(r"\bclaude -p\b", line) and not line.lstrip().startswith("#")]
        self.assertEqual(len(calls), 1, calls)
        self.assertIn('claude -p --output-format json --model "$MODEL" --agent "$agent" --max-turns "$MAX_TURNS" --max-budget-usd "$MAX_USD"', calls[0])
        # and only as the agents' user, with the signal set for that one command
        self.assertIn('(export "${agent_env[@]}"; as_user "$AGENT_UID" "$AGENT_HOME" "$AGENT_ENV" \\\n    claude -p ', run_sh())


class ReviewerRunsNoTestsTest(unittest.TestCase):
    """A test started by a reviewer runs as the same user as the reviewer's own `claude` and could replace its answer."""

    # settings.json rules (they hold in the pod too) that start no code of the repo's src or tests
    HARMLESS = ("pnpm lint", "git status", "git diff", "bash k8s/agents/watch-pr.sh", "gh ", "kubectl ",
                "python3 .specify/scripts/next_change.py", "python3 .specify/scripts/spec_check.py",
                "python3 .specify/scripts/approval.py verify", "bash .specify/scripts/bash/", ".specify/scripts/bash/")

    def denied(self) -> list[str]:
        """DENY_REVIEWER as run.sh has it after the clone, without "Bash(" and ":*)"."""
        text = run_sh()
        script = "\n".join([between(text, "DENY_REVIEWER=(", "REVIEW_NOTE="), between(text, "per_package() ", "# Folders tools write"),
                            f"PACKAGES='{' '.join(PACKAGES)}'",
                            "cfg_deny=(" + " ".join(f"'{d}'" for d in hc.get(hc.load(REPO), "stack.pod.reviewerDeny")) + ")",
                            next(ln for ln in text.splitlines() if "DENY_REVIEWER+=" in ln), 'printf "%s\\n" "${DENY_REVIEWER[@]}"'])
        out = subprocess.run([BASH, "-c", script], capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertTrue(all(re.fullmatch(r"Bash\(.+:\*\)", d) for d in out), out)
        return [d[5:-3] for d in out]

    def test_every_test_command_the_settings_allow_is_denied(self) -> None:
        # bug caught: red_check.py is allowed by settings.json and runs the tests; leaving it out of TOOLS_REVIEWER is not
        # enough. A new rule in settings.json must be put in HARMLESS here or denied in run.sh / stack.pod.reviewerDeny
        allow = json.loads((REPO / ".claude/settings.json").read_text(encoding="utf-8"))["permissions"]["allow"]
        denied = self.denied()
        for rule in (re.sub(r":\*$", "", r[5:-1]) for r in allow if r.startswith("Bash(")):
            with self.subTest(rule):
                self.assertNotEqual(rule.startswith(self.HARMLESS), rule.startswith(tuple(denied)), denied)

    def test_the_writers_test_commands_are_denied_and_the_reviewers_tools_are_not(self) -> None:
        denied = tuple(self.denied())
        for t in tool_list("TASK_TEST_CMDS"):
            self.assertTrue(t[5:].startswith(denied), t)
        tools = [t[5:] for t in tool_list("TOOLS_REVIEWER") if t.startswith("Bash(")]
        self.assertIn("pnpm lint)", tools)
        self.assertEqual([t for t in tools if t.startswith(denied)], [])

    def test_the_reviewers_are_told_and_the_agent_files_agree(self) -> None:
        note = between(run_sh(), 'REVIEW_NOTE="', "TOOLS_REVIEWER=")
        self.assertIn("You cannot run tests, Stryker or ci:local here", note)
        for f in ("code-reviewer", "test-critic"):
            self.assertIn("In the agent pod", (REPO / f".claude/agents/{f}.md").read_text(encoding="utf-8"), f)


class NoAgentRunsCiLocalTest(unittest.TestCase):
    STALE = "`pnpm ci:local` prints CI PASSED."

    def test_prompts_do_not_tell_agents_to_run_ci_local(self) -> None:
        # bug caught: a prompt that asks for ci:local makes the agent try a denied command, or run it if allowed
        rules = between(run_sh(), "RULES_CODE=", "RULES_TEST=")
        self.assertNotIn("run \\`pnpm ci:local\\` (exactly that command)", rules)
        self.assertIn("Before you finish, run only the tests of this task", rules)
        self.assertIn("run only the tests you wrote or changed",
                      between(run_sh(), "RULES_TEST=", "# ---------- helper").lower())

    def test_task_texts_say_the_pipeline_runs_ci_local(self) -> None:
        for rel in ("k8s/agents/dispatch.sh", "k8s/agents/tasks/EXAMPLE.md", ".claude/skills/dispatch-agents/SKILL.md"):
            with self.subTest(rel):
                text = (REPO / rel).read_text(encoding="utf-8").replace("\\`", "`")
                self.assertNotIn(f"- {self.STALE}", text)
                self.assertNotIn(f'"{self.STALE}"', text)
                self.assertIn("run by the pipeline after each agent, prints CI PASSED", text)

    def test_agent_files_do_not_ask_for_the_whole_suite(self) -> None:
        cw = (REPO / ".claude/agents/code-writer.md").read_text(encoding="utf-8")
        tw = (REPO / ".claude/agents/test-writer.md").read_text(encoding="utf-8")
        self.assertNotIn("End with the latest output of `pnpm lint`, `pnpm --filter frontend typecheck`, `pnpm test`.", cw)
        self.assertNotIn("End with the output of the latest `pnpm test`", tw)
        self.assertIn("run only the tests of your task", cw)
        self.assertIn("Run only the tests you wrote or changed", tw)


if __name__ == "__main__":
    unittest.main()
