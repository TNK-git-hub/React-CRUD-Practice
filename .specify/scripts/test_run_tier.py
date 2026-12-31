"""Tests of how k8s/agents/run.sh handles the tier: the real script text, from PLAN to the end of REVIEW, with the agents
and the gates replaced by stubs. Item by item: which sessions run, which plan each prompt holds, and the numbers of the
METRICS line that dispatch.sh escalates on.

Run: python3 -m unittest discover -s .specify/scripts
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_run_gates import BASH, USERS_STUB, between, run_sh  # noqa: E402

# Everything the flow calls that is not under test. run_agent keeps each role's prompt and answers from answer.<role>
STUBS = """
set -euo pipefail
""" + USERS_STUB + """
T="$1"; JOB_ID=t; BUG=""; CHANGE=""; TASK=task; PR_TITLE=t; BASE_SHA=base; MODE=full; REVIEW_ROUNDS=0; CI_TIMEOUT=9; MUT_OK=1; MUT_TIMEOUT=0; SCN_OK=1
RULES_CODE=r; RULES_TEST=r; TEST_RE=x; SRC_RE=x; TEST_FILE_RE=x; ARBITRATED=0; ARB_NOTE=""; FIX_ROUNDS=0; REVIEW_DONE=0
SEC_SPEC_PROBLEM=0
TOOLS_PLANNER=(Read); TOOLS_REVIEWER=(Read); TOOLS_CODE_WRITER=(Read); TOOLS_TEST_WRITER=(Read)
log() { :; }; stage() { :; }; strip_colors() { cat; }
changed_since() { echo f; }; assert_only() { :; }; assert_no_env_sniff() { :; }; new_test_files() { echo f; }
type mapfile >/dev/null 2>&1 || mapfile() { RED_FILES=(f); }   # bash 3.2 of macOS
red_run() { :; }; red_require_failed() { :; }; scenario_gate() { :; }; commit_stage() { echo sha; }
git() { echo sha; }
: > /tmp/ci.log
noenv() { "$@"; }
fail() { echo "FAIL: $*"; exit 1; }
run_agent() {
  echo "$1" >> "$T/roles"; printf '%s' "$3" > "$T/prompt.$1"
  if [[ -f "$T/answer.$1" ]]; then cat "$T/answer.$1" > "$2"; else echo "VERDICT: APPROVE" > "$2"; fi
}
"""


class RunShTierTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        for d in ("plan", "out"):
            (self.tmp / d).mkdir()
        for f in ("red", "review", "mutation", "scenarios", "security-review"):
            (self.tmp / "out" / f"{f}.txt").write_text("")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def bash(self, *parts: str) -> str:
        script = "\n".join((STUBS, *parts)).replace("/tmp/", f"{self.tmp}/")
        r = subprocess.run([BASH, "-c", script, "x", str(self.tmp)], capture_output=True, text=True)
        self.assertEqual(r.stderr, "")
        return r.stdout

    def flow(self, tier: str, *, mut_ok: int = 1, late: int = 0, answers: dict | None = None) -> str:
        for role, text in {"code-planner": "PLANNER CODE", "test-planner": "PLANNER TEST", **(answers or {})}.items():
            (self.tmp / f"answer.{role}").write_text(text)
        text = run_sh()
        return self.bash(
            f"TIER={tier}; ci_gate() {{ :; }}; mutation_gate() {{ MUT_OK={mut_ok}; MUT_TIMEOUT={late}; }}",
            between(text, "verdict() ", "# ---------- setup"),
            "if true; then",
            between(text, "  # ---------- 1. PLAN", "# ---------- 5. EXPORT"),
            'echo "done mutation=${MUT_STATE}"')

    def roles(self) -> list[str]:
        return (self.tmp / "roles").read_text().split()

    def prompt(self, role: str) -> str:
        return (self.tmp / f"prompt.{role}").read_text()

    WRITERS = {"test-writer": "x\n## Plan\nTEST PLAN BY WRITER\n## Done\n", "code-writer": "## Plan\nCODE PLAN BY WRITER\n"}

    def test_fast_runs_no_planner_strong_runs_both(self) -> None:
        self.flow("fast", answers=self.WRITERS)
        self.assertEqual(self.roles(), ["test-writer", "code-writer", "code-reviewer", "test-critic", "security-reviewer"])
        (self.tmp / "roles").unlink()
        self.flow("strong", answers=self.WRITERS)
        self.assertEqual(self.roles()[:4], ["code-planner", "test-planner", "test-writer", "code-writer"])

    def test_fast_reviewers_get_the_writers_plan_not_the_writers_orders(self) -> None:
        # bug caught: reviewers were told "plan your part ..., then do it" in place of the plan
        self.flow("fast", answers=self.WRITERS)
        for role, plan in (("code-reviewer", "CODE PLAN BY WRITER"), ("test-critic", "TEST PLAN BY WRITER")):
            with self.subTest(role):
                self.assertIn(plan, self.prompt(role))
                self.assertNotIn("plan your part", self.prompt(role))
        for role in ("test-writer", "code-writer"):
            self.assertIn("plan your part", self.prompt(role))

    def test_a_writer_without_a_plan_is_reported_as_such(self) -> None:
        self.flow("fast", answers={"test-writer": "done", "code-writer": "## Plan\n\n## Done\n"})
        self.assertIn("(no plan: tier fast runs no planner, and the code-writer printed", self.prompt("code-reviewer"))
        self.assertIn("(no plan: tier fast runs no planner, and the test-writer printed", self.prompt("test-critic"))
        self.assertIn("(no plan", (self.tmp / "plan/code-plan.md").read_text())  # what the PR body shows

    def test_strong_keeps_the_planners_plans(self) -> None:
        self.flow("strong", answers=self.WRITERS)
        self.assertIn("PLANNER CODE", self.prompt("code-reviewer"))
        self.assertIn("PLANNER TEST", self.prompt("test-critic"))

    def test_the_mutation_state_follows_the_gate(self) -> None:
        self.assertIn("done mutation=ok", self.flow("fast", mut_ok=1, answers=self.WRITERS))
        self.assertIn("done mutation=low", self.flow("fast", mut_ok=0, answers=self.WRITERS))
        # bug caught: a run without a score reported as a low score, which dispatch.sh runs again with strong
        self.assertIn("done mutation=none", self.flow("fast", mut_ok=0, late=1, answers=self.WRITERS))

    def test_a_timeout_of_stryker_is_no_low_score(self) -> None:
        # per package: the status of stryker, then the status of the scoring (0 = enough, 3 = too low)
        for backend, frontend, want in (((124, 0), (0, 0), "ok=0 late=1"), ((124, 0), (0, 3), "ok=0 late=0"),
                                        ((0, 3), (124, 0), "ok=0 late=0"), ((124, 0), (1, 0), "ok=0 late=0"),
                                        ((0, 0), (0, 3), "ok=0 late=0"), ((0, 0), (0, 0), "ok=1 late=0")):
            with self.subTest(backend=backend, frontend=frontend):
                for pkg in ("backend", "frontend"):
                    (self.tmp / "gate" / pkg).mkdir(parents=True, exist_ok=True)
                (self.tmp / "pub").mkdir(exist_ok=True)
                out = self.bash(
                    f'cd "$T"; GATE="$T/gate"; PACKAGES="backend frontend"; STRYKER_TIMEOUT=9; MUTATION_MIN=70; gate_copy() {{ :; }}',
                    'git() { [[ "$*" != *--name-only* ]] || echo "${@: -1}/a.ts"; }',
                    f"timed() {{ if [[ $PWD == */backend ]]; then return {backend[0]}; else return {frontend[0]}; fi; }}",
                    f'as_gate() {{ if [[ "$*" == */backend/reports/* ]]; then return {backend[1]}; else return {frontend[1]}; fi; }}',
                    between(run_sh(), "mutation_gate() {", "# "), "mutation_gate", 'echo "ok=$MUT_OK late=$MUT_TIMEOUT"')
                self.assertIn(f"{want}\n", out)

    def test_metrics_count_every_red_ci_gate(self) -> None:
        # bug caught: with a count that stays 0, dispatch.sh never escalates a fast run
        text = run_sh()
        export = between(text, "export_artifact() ", "# <<< export")
        for failures, max_fix, want in ((9, 1, 2), (9, 2, 3), (1, 1, 1), (0, 1, 0)):
            with self.subTest(failures=failures, max_fix=max_fix):
                (self.tmp / "left").write_text(str(failures))
                out = self.bash(
                    'as_gate() { "$@"; }',  # the fake pnpm below is a function
                    between(text, "GATE_RED=", "\n"), f"TIER=fast; MAX_FIX_ATTEMPTS={max_fix}; RESULT=x; unset BASE_SHA",
                    'pnpm() { local n; n="$(cat "$T/left")"; (( n > 0 )) || return 0; echo $((n - 1)) > "$T/left"; return 1; }',
                    export, "trap on_exit EXIT", between(text, "ci_gate() {", "# >>> red_gate"), "ci_gate sha")
                self.assertIn(f"==> METRICS tier=fast gate_red={want} mutation=none limit_hits=0\n", out)
                self.assertEqual("FAIL: local CI still failing" in out, failures > max_fix)


if __name__ == "__main__":
    unittest.main()
