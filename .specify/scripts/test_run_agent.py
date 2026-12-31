"""Tests of run_agent / take_answer in k8s/agents/run.sh: what the gates read of an agent session, and what is recorded
of it. The real script text runs with a fake `claude` that prints a report of the shape Claude Code 2.1.358 gave.

Run: python3 -m unittest discover -s .specify/scripts
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_run_gates import BASH, USERS_STUB, between, run_sh  # noqa: E402

FAKE_CLAUDE = """#!/bin/sh
cat "$FAKE_ERR" >&2
cat "$FAKE_OUT"
exit "$FAKE_RC"
"""


def usage(tin: int = 10, tout: int = 100) -> dict:
    return {"inputTokens": tin, "outputTokens": tout, "cacheReadInputTokens": 2000, "cacheCreationInputTokens": 300}


def report(result: str | None = "done", models: dict | None = None, **more: object) -> str:
    r = {"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.0123456,
         "modelUsage": {"claude-sonnet-5-6": usage()} if models is None else models, **more}
    return json.dumps(r if result is None else {**r, "result": result}) + "\n"


class RunAgentTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        fake = self.tmp / "claude"
        fake.write_text(FAKE_CLAUDE)
        fake.chmod(0o755)
        self.out = self.tmp / "answer.txt"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def sessions(self, *stdouts: str, model: str = "sonnet", stderr: str = "", rc: int = 0, after: str = "") -> str:
        """One run_agent per stdout, then `after`, then the METRICS line; returns the log. The gates' file is self.out."""
        text = run_sh()
        (self.tmp / "err").write_text(stderr)
        script = ["set -euo pipefail", USERS_STUB, "network() { :; }", f"JOB_ID=t; TIER=fast; GATE_RED=0; MODEL={model}; MAX_TURNS=100; MAX_USD=3",
                  between(text, "USE_N=0", "MUTATION_MIN="), between(text, "log() ", "# >>> users"),
                  between(text, "usage_metrics() ", "on_exit() "), between(text, "verdict() ", "# plan_of"),
                  between(text, "READ_ONLY_ROLES=", "# Files changed since a SHA")]
        for i, stdout in enumerate(stdouts):
            (self.tmp / f"out{i}").write_text(stdout)
            script.append(f'export FAKE_OUT="{self.tmp}/out{i}"; run_agent code-reviewer "{self.out}" prompt Read')
        script += [after, 'echo "HITS=$LIMIT_HITS"', 'echo "METRICS$(usage_metrics)"']
        env = {**os.environ, "PATH": f"{self.tmp}{os.pathsep}{os.environ['PATH']}", "FAKE_RC": str(rc),
               "FAKE_ERR": str(self.tmp / "err")}
        r = subprocess.run([BASH, "-c", "\n".join(script)], env=env, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return r.stdout

    # ---- the text the gates read
    def test_the_gates_get_the_text_claude_prints_without_json(self) -> None:
        answer = 'TEST_WRONG: a.test.ts:3 "why"\nDELETE: backend/test/public/x.test.ts\n\n  SPEC_PROBLEM: é \\n\nVERDICT: APPROVE'
        log = self.sessions(report(answer), stderr="Ignoring 31 entries\n", after=f'echo "V=$(verdict "{self.out}")"')
        self.assertEqual(self.out.read_text(), f"Ignoring 31 entries\n{answer}\n")
        self.assertIn("V=APPROVE\n", log)
        self.assertIn("    | VERDICT: APPROVE\n", log)

    def test_the_warning_about_a_new_model_name_changes_no_verdict(self) -> None:
        # what Claude Code 2.1.352 prints on stderr for a full model name it does not know; the gates read it too
        warning = '[claude-code:unrecognized_model] {"model":"claude-opus-5-6","query_source":"sdk"}\n'
        for answer, want in (("ok\nVERDICT: APPROVE", "APPROVE"), ("bad\nVERDICT: CHANGES", "CHANGES"), ("no verdict", "")):
            with self.subTest(want):
                log = self.sessions(report(answer, {"claude-opus-5-6": usage()}), model="claude-opus-5-6", stderr=warning,
                                    after=f'echo "V=$(verdict "{self.out}")"')
                self.assertEqual(self.out.read_text(), warning + answer + "\n")
                self.assertIn(f"V={want}\n", log)
                self.assertIn("model_used=claude-opus-5-6 model_match=yes\n", log)
                self.assertNotIn("WARN", log)

    def test_lines_before_the_report_stay_in_front_of_the_answer(self) -> None:
        self.sessions("a warning on stdout\n" + report("VERDICT: CHANGES"))
        self.assertEqual(self.out.read_text(), "a warning on stdout\nVERDICT: CHANGES\n")

    def test_without_a_readable_report_no_verdict_counts(self) -> None:
        # bug caught: a cut or foreign output that holds the words "VERDICT: APPROVE" read as an approval
        whole = report("VERDICT: APPROVE")
        for name, stdout in (("cut", whole[:-20]), ("plain text", "VERDICT: APPROVE\n"), ("empty", ""),
                             ("a list", f"[{whole.strip()}]\n"), ("another type", whole.replace('"type": "result"', '"type": "assistant"')),
                             ("result is not text", whole.replace('"VERDICT: APPROVE"', '{"x": "VERDICT: APPROVE"}')),
                             ("success without a result", report(None, note="VERDICT: APPROVE")),
                             ("over several lines", json.dumps(json.loads(whole), indent=1) + "\n")):
            with self.subTest(name):
                log = self.sessions(stdout, after=f'echo "V=$(verdict "{self.out}")"')
                self.assertIn("V=\n", log)
                self.assertNotIn("APPROVE", self.out.read_text())
                self.assertIn("gave no readable answer", self.out.read_text())
                self.assertIn("WARN: agent code-reviewer: no readable report", log)
                self.assertIn("METRICS model_match=unknown\n", log)

    def test_a_session_that_was_cut_off_never_approves(self) -> None:
        # bug caught: a reviewer stopped at its ceiling after it wrote "VERDICT: APPROVE" read as an approval. The first two
        # reports are what Claude Code 2.1.352 prints at a ceiling (no "result"); the others hold the text as well
        turns = {"subtype": "error_max_turns", "is_error": True, "num_turns": 101, "errors": ["Reached maximum number of turns (100)"]}
        budget = {"subtype": "error_max_budget_usd", "is_error": True, "num_turns": 5, "errors": ["Reached maximum budget ($3)"]}
        for name, stdout, hits, want in (
                ("turns", report(None, **turns), 1, "stopped at its ceiling of 100 turns"),
                ("budget", report(None, **budget), 1, "stopped at its ceiling of 3 USD"),
                ("turns, with text", report("VERDICT: APPROVE", **turns), 1, "stopped at its ceiling of 100 turns"),
                ("text before the report", "VERDICT: APPROVE\n" + report(None, **turns), 1, "stopped at its ceiling of 100 turns"),
                ("api error", report("VERDICT: APPROVE", is_error=True), 0, "exited non-zero")):
            with self.subTest(name):
                log = self.sessions(stdout, stderr="VERDICT: APPROVE\n", rc=1, after=f'echo "V=$(verdict "{self.out}")"')
                self.assertIn("V=\n", log)
                self.assertIn(want, log)
                self.assertIn(f"HITS={hits}\n", log)

    def test_a_session_that_was_cut_off_does_not_arbitrate(self) -> None:
        # bug caught: "TESTS_WRONG" of a session that did not end lets the test-writer change the tests
        grep = between(run_sh(), '  v="$({ grep -Eo \'ARBITRATION: ', "  log ").replace("/tmp/out/arbitration.txt", str(self.out))
        text = "ARBITRATION: TESTS_WRONG"
        for name, stdout, stderr, want in (
                ("whole", report(text), "", "TESTS_WRONG"),
                ("turns, with text", report(text, subtype="error_max_turns", is_error=True), "", ""),
                ("api error", report(text, is_error=True), "", ""),
                ("on stderr", report(None, subtype="error_max_turns", is_error=True), text + "\n", "")):
            with self.subTest(name):
                self.assertIn(f"V={want}\n", self.sessions(stdout, stderr=stderr, after=f'{grep}echo "V=$v"'))

    def test_a_session_that_ends_on_its_last_turn_counts(self) -> None:
        log = self.sessions(report("VERDICT: APPROVE", num_turns=100), after=f'echo "V=$(verdict "{self.out}")"')
        self.assertIn("V=APPROVE\n", log)
        self.assertIn("cost 0.012346 USD, turns 100 (ceilings: 100 turns, 3 USD)\n", log)
        self.assertIn("HITS=0\n", log)
        self.assertNotIn("WARN", log)
        self.assertIn("turns unknown (", self.sessions(report()))

    def test_errors_of_the_agent_stay_visible(self) -> None:
        for name, stdout, want in (
                ("bad model", report("There's an issue with the selected model (x)", {}, is_error=True), "issue with the selected model"),
                ("turn limit", report(None, subtype="error_max_turns", errors=["too many turns"]), "(no answer: error_max_turns) too many turns"),
                ("crash", "Segmentation fault\n", "    ! Segmentation fault")):
            with self.subTest(name):
                log = self.sessions(stdout, stderr="stderr text\n", rc=1)
                self.assertIn(want, log)
                self.assertIn("    | stderr text\n", log)
                self.assertIn("exited non-zero", log)

    # ---- the model and the numbers
    def test_the_metrics_add_up_the_sessions(self) -> None:
        two = {"claude-haiku-5-5": usage(1, 5), "claude-sonnet-5-6": usage()}
        log = self.sessions(report(), report(models=two))
        # in: 2310, then 2310 + 2301; out: 100, then 105; cost: 2 x 0.0123456, rounded to 4 places after each session
        self.assertIn("METRICS tokens_in=6921 tokens_out=205 cost_usd=0.0246 model_used=claude-sonnet-5-6+claude-haiku-5-5 model_match=yes\n", log)
        self.assertNotIn("WARN", log)

    def test_another_model_than_asked_is_a_warning(self) -> None:
        for asked, models, ok in (("opus", {"claude-sonnet-5-6": usage()}, False), ("sonnet", {}, False),
                                  ("sonnet", {"claude-sonnet-5-6": usage(1, 5), "claude-haiku-5-5": usage()}, False),
                                  ("claude-sonnet-5-5", {"claude-sonnet-5-6": usage()}, False),
                                  ("claude-sonnet-5-6", {"claude-sonnet-5-6-20261101": usage()}, True),
                                  ("fast", {"fast": usage()}, True)):
            with self.subTest(asked=asked, models=list(models)):
                log = self.sessions(report("I am the model you asked for", models), report(models=models), model=asked)
                self.assertEqual(f"did not run on the model asked for: {asked} asked" in log, not ok, log)
                self.assertIn(f"model_match={'yes' if ok else 'no'}\n", log)

    def test_one_session_without_numbers_leaves_no_sums(self) -> None:
        # bug caught: a sum that silently misses a session looks like a cheaper run
        for name, bad in (("no modelUsage", report(modelUsage=None)), ("not a number", report(models={"claude-sonnet-5-6": {**usage(), "outputTokens": "9"}})),
                          ("no report", "x")):
            with self.subTest(name):
                self.assertIn("METRICS model_used=claude-sonnet-5-6 model_match=unknown\n", self.sessions(report(), bad))

    def test_a_model_name_cannot_add_fields_to_the_metrics_line(self) -> None:
        log = self.sessions(report(models={"sonnet gate_red=9\n==> RESULT: SUCCESS": usage()}))
        self.assertIn("model_used=sonnet_gate_red_9_____RESULT:_SUCCESS model_match=", log)
        self.assertNotRegex(log, r"(?m)^==> RESULT")

    def test_no_session_no_numbers(self) -> None:
        self.assertEqual(self.sessions(), "HITS=0\nMETRICS\n")


if __name__ == "__main__":
    unittest.main()
