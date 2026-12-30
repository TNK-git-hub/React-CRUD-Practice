"""Tests of the limits of an agent pod: CPU, memory and time of the Job (G-14).

Run: python3 -m unittest discover -s .specify/scripts
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = (REPO / "k8s/agents/job-template.yaml").read_text(encoding="utf-8")


class ManifestTest(unittest.TestCase):
    def test_the_pod_has_all_three_limits(self) -> None:
        # bug caught: a limit lost in an edit of the template; one agent pod then takes the whole machine
        self.assertEqual(re.findall(r"(?m)^ {12}limits: (.*)$", TEMPLATE), ['{ cpu: "2", memory: 3Gi }'])
        self.assertEqual(TEMPLATE.count("- name: agent\n"), 1)
        self.assertRegex(TEMPLATE, r"(?m)^  activeDeadlineSeconds: __DEADLINE__\b")
        self.assertIn("at most 2 CPUs and 3 GiB", (REPO / "k8s/agents/README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
