"""Tests for docs/harness/governance.md (the control table) and for control G-22, pinned versions.

Run: python3 -m unittest discover -s .specify/scripts
"""

from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TABLE = REPO / "docs/harness/governance.md"
FILE_RE = re.compile(r"`((?:\.claude|\.specify|harness|docs|k8s)/[A-Za-z0-9._/-]+|\.gitignore)`")


def rows() -> list[list[str]]:
    return [[c.strip() for c in line.strip("|").split("|")]
            for line in TABLE.read_text(encoding="utf-8").splitlines() if line.startswith("| G-")]


def unpinned(name: str, text: str) -> list[str]:
    """The lines that fetch something without an exact version or digest."""
    bad = []
    for n, line in enumerate(text.splitlines(), 1):
        code = line.split(" #")[0].strip()
        if code.startswith("#"):
            continue
        image = re.match(r"(?:- )?image:\s*(\S+)", code)
        uses = re.match(r"(?:- )?uses:\s*(\S+)", code)
        npm = re.search(r"npm install -g\s+\"?(@?[^\s\"@]+)(@[^\s\"]+)?", code)
        pip = re.search(r"pip install\s+(\S+)", code)
        if ((image and not re.search(r"@sha256:[0-9a-f]{64}$", image.group(1)))
                or (uses and not re.search(r"@[0-9a-f]{40}$", uses.group(1)))
                or (npm and (npm.group(2) or "@latest") in ("@latest", "@stable", "@next"))
                or (pip and "==" not in pip.group(1))):
            bad.append(f"{name}:{n}: {code}")
    return bad


class TableTest(unittest.TestCase):
    def test_every_control_once_in_order(self) -> None:
        self.assertEqual([r[0] for r in rows()], [f"G-{i:02}" for i in range(1, 25)])

    def test_status_and_what_is_missing(self) -> None:
        for r in rows():
            with self.subTest(r[0]):
                self.assertEqual(len(r), 7)
                self.assertIn(r[5], ("met", "partial", "todo"))
                self.assertEqual(r[6] == "—", r[5] == "met", "an open control says what is missing, a met one nothing")

    def test_named_files_exist(self) -> None:
        # bug caught: a renamed test leaves a control that nobody checks any more
        for r in rows():
            for path in FILE_RE.findall(" ".join(r[3:5])):
                with self.subTest(control=r[0], path=path):
                    self.assertTrue((REPO / path).is_file())


class PinnedVersionsTest(unittest.TestCase):
    def test_nothing_floats(self) -> None:
        tracked = subprocess.run(["git", "-C", str(REPO), "ls-files", "k8s", "ci", ".github"], check=True,
                                 capture_output=True, text=True).stdout.split("\n")
        files = [f for f in tracked if f.endswith((".yaml", ".yml", ".sh"))]
        self.assertIn("k8s/agents/run.sh", files)
        self.assertEqual([b for f in files for b in unpinned(f, (REPO / f).read_text(encoding="utf-8"))], [])

    def test_the_rule_sees_floating_versions(self) -> None:
        for line in ("image: node:22-bookworm", "- uses: actions/checkout@v7", "npm install -g @anthropic-ai/claude-code",
                     "npm install -g x@latest", "run: python -m pip install pytest"):
            with self.subTest(line):
                self.assertEqual(len(unpinned("f", line)), 1)

    def test_the_claude_code_version_is_exact(self) -> None:
        text = (REPO / "k8s/agents/run.sh").read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^CLAUDE_CODE_VERSION=\d+\.\d+\.\d+\b")


if __name__ == "__main__":
    unittest.main()
