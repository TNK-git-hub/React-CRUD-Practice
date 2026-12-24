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


# a command that downloads a package, up to the end of that command; group 1 = its arguments
FETCH = [
    (re.compile(r"\b(?:npm|pnpm|yarn|bun)\s+(?:i|install|add)\b((?=[^;&|]*\s(?:-g|--global)\b)[^;&|>]*)"), "npm"),
    (re.compile(r"\b(?:npm|pnpm|yarn|bun)\s+(?:-g|--global)\s+(?:i|install|add)\b([^;&|>]*)"), "npm"),
    (re.compile(r"(?:^|[\s;&|(])(?:npx|pnpx|bunx|pnpm\s+dlx|yarn\s+dlx)\s+([^;&|>]*)"), "npx"),
    (re.compile(r"\bpip3?\s+install\b([^;&|>]*)"), "pip"),
]
EXACT = {"npm": r"@?[^@]+@\d+\.\d+\.\d+", "npx": r"@?[^@]+@\d+\.\d+\.\d+", "pip": r"[\w.\[\]-]+==\d+\.\d+(?:\.\d+)*"}


def unpinned(name: str, text: str) -> list[str]:
    """The lines that fetch an image, an action or a package without an exact version or digest."""
    # NAME=1.2.3 at the start of a line of the same file may stand in for the version
    exact_vars = dict(re.findall(r"(?m)^([A-Z_]+)=(\d+\.\d+\.\d+)\b", text))
    bad = []
    for n, line in enumerate(text.splitlines(), 1):
        code = line.split(" #")[0].strip()
        if code.startswith("#"):
            continue
        image = re.match(r"(?:- )?image:\s*(\S+)", code)
        uses = re.match(r"(?:- )?uses:\s*(\S+)", code)
        ok = not (image and not re.search(r"@sha256:[0-9a-f]{64}$", image.group(1))
                  or uses and not re.search(r"@[0-9a-f]{40}$", uses.group(1)))
        for fetch, kind in FETCH:
            for m in fetch.finditer(code):
                args = re.sub(r"\$\{(\w+)\}", lambda v: exact_vars.get(v.group(1), v.group(0)), m.group(1))
                packages = [w.strip("\"'") for w in args.split() if not w.startswith("-")]
                packages = packages[:1] if kind == "npx" else packages  # the rest are arguments of the tool
                ok = ok and bool(packages) and all(re.fullmatch(EXACT[kind], p) for p in packages)
        if not ok:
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
                     "npm install -g x@latest", "npm install -g x@2", "npm install -g x@^2.1.0", "npm i -g x",
                     "npm install --global x", "npm install x --global", "npm -g install x", "npx foo", "npx -y foo@1",
                     "pnpm add -g x", "pnpm dlx x", "npm install -g a@1.2.3 b", 'npm install -g "x@${NOT_SET}"',
                     "run: python -m pip install pytest", "pip3 install pytest", "pip install pytest>=8",
                     "pip install a==1.0 b"):
            with self.subTest(line):
                self.assertEqual(len(unpinned("f", line)), 1)

    def test_the_rule_accepts_exact_versions(self) -> None:
        for text in ("npm install -g @a/b@2.1.352 >/dev/null", "npm i -g x@1.2.3", "npx foo@1.2.3 bar", "pnpm add -g x@1.2.3",
                     "V_X=1.2.3\nnpm install -g \"x@${V_X}\"", "pip3 install pytest==8.3.4", "pnpm install --frozen-lockfile",
                     "pnpm exec vitest run", "# npx foo"):
            with self.subTest(text):
                self.assertEqual(unpinned("f", text), [])

    def test_the_claude_code_version_is_exact(self) -> None:
        text = (REPO / "k8s/agents/run.sh").read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^CLAUDE_CODE_VERSION=\d+\.\d+\.\d+\b")


if __name__ == "__main__":
    unittest.main()
