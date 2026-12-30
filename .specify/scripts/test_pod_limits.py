"""Tests of the limits of an agent pod: CPU, memory and time of the Job (G-14), the time limits of the
gates (G-11). With real users and processes: k8s/agents/attacks/ (runs slow-ci, slow-stryker).

Run: python3 -m unittest discover -s .specify/scripts
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_run_gates import BASH, between, run_sh  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = (REPO / "k8s/agents/job-template.yaml").read_text(encoding="utf-8")


class ManifestTest(unittest.TestCase):
    def test_the_pod_has_all_three_limits(self) -> None:
        # bug caught: a limit lost in an edit of the template; one agent pod then takes the whole machine
        self.assertEqual(re.findall(r"(?m)^ {12}limits: (.*)$", TEMPLATE), ['{ cpu: "2", memory: 3Gi }'])
        self.assertEqual(TEMPLATE.count("- name: agent\n"), 1)
        self.assertRegex(TEMPLATE, r"(?m)^  activeDeadlineSeconds: __DEADLINE__\b")
        self.assertIn("at most 2 CPUs and 3 GiB", (REPO / "k8s/agents/README.md").read_text(encoding="utf-8"))

    def test_the_gates_have_a_time_limit(self) -> None:
        for name, value in (("CI_TIMEOUT", "900"), ("STRYKER_TIMEOUT", "1200"), ("RED_TIMEOUT", "600")):
            with self.subTest(name):
                self.assertIn(f'{{ name: {name}, value: "{value}" }}', TEMPLATE)
                self.assertIn(f'{name}="${{{name}:-{value}}}"', run_sh())
                self.assertIn(f'[[ "${name}" =~ ^[1-9][0-9]*$ ]] || fail', run_sh())


class TimedTest(unittest.TestCase):
    """`timed` of run.sh; end_user of the gate user is a stand-in that kills the one process of the test."""

    def timed(self, seconds: int, command: str) -> tuple[str, float]:
        script = "\n".join(["set -euo pipefail", "GATE_UID=2002; P=$(mktemp)", 'end_user() { kill -KILL "$(cat "$P")"; }',
                            between(run_sh(), "timed() {", "quote() "), f"cmd() {{ bash -c 'echo $$ > \"$0\"; {command}' \"$P\"; }}",
                            f"rc=0; timed {seconds} cmd || rc=$?", 'echo "rc=$rc"; rm -f "$P"'])
        start = time.monotonic()
        r = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
        return r.stdout, time.monotonic() - start

    def test_the_status_of_a_command_that_ends_in_time(self) -> None:
        # also: nothing waits for the rest of the time
        for command, want in (("exit 0", "rc=0\n"), ("exit 3", "rc=3\n"), ("exit 124", "rc=1\n")):
            with self.subTest(command):
                out, seconds = self.timed(30, command)
                self.assertEqual(out, want)
                self.assertLess(seconds, 10)

    def test_a_command_that_ignores_term_is_stopped(self) -> None:
        out, seconds = self.timed(1, 'trap "" TERM; for i in $(seq 1 40); do sleep 0.5; done; exit 0')
        self.assertEqual(out, "rc=124\n")
        self.assertLess(seconds, 10)


if __name__ == "__main__":
    unittest.main()
