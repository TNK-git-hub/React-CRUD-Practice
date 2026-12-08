"""Static guards for the two Stop gates (stop-gate.sh, code-gate.sh) and for their callers.

1. Drift: the blocks both gates share (stop_hook_active, the python3 check, the pod signal, the app marker, the
   nothing-changed check) stay identical in both files, in the same order. Only the [stop-gate] / [code-gate] prefix
   and the text of their messages may differ. Blocks are found by their first line (comments and blank lines are
   ignored), never by line number. The behaviour of each gate is tested by test_stop_gate.py; this file only keeps
   a fix made in one gate from being forgotten in the other.
2. Callers: the Stop command of .claude/settings.json and the frontmatter Stop command of code-writer.md each run a
   file that exists, is tracked by git with mode 100755 and is executable. Only exit 2 blocks a stop: a missing file
   (127) or a missing exec bit (126) would switch the gate off without a word (.claude/hooks/README.md, "Exit codes").

Run: python3 -m unittest discover -s .claude/hooks
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GATES = {"code": ".claude/hooks/code-gate.sh", "stop": ".claude/hooks/stop-gate.sh"}
SETTINGS = ".claude/settings.json"
CODE_WRITER = ".claude/agents/code-writer.md"

# (name, first line, last line or None for a one-line block). Each block must occur exactly once per gate.
SHARED_BLOCKS = (
    ("stop_hook_active", r'^if echo "\$input" \| grep -q .*stop_hook_active', r"^fi$"),
    ("python3", r'^PY="\$\(command -v python3', r"^hc\(\) \{"),
    ("pod_signal", r"^POD_TASK_FILE=", r"^fi$"),
    ("app_marker", r'^\[ -f "\$marker" \]', None),
    ("nothing_changed", r"^if git diff --quiet", r"^fi$"),
)
# The order both gates run them in. Fail-closed depends on it: the python3 / config checks come before the pod
# signal can let a stop through.
SHARED_ORDER = ["stop_hook_active", "python3", "pod_signal", "app_marker", "nothing_changed"]
PREFIX = re.compile(r"\[(code|stop)-gate\]")
ECHO = re.compile(r'^(\s*)echo "(.*)"(\s*>&2)$')


def code_lines(text: str) -> list[str]:
    """The lines of a bash script without comment-only and blank lines, stripped."""
    out = []
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


def normalize(line: str) -> str:
    """Hide what may differ per gate: the message of an echo (its >&2 stays), then the [x-gate] prefix."""
    m = ECHO.match(line)
    if m:
        return f'{m.group(1)}echo "<message>"{m.group(3)}'
    return PREFIX.sub("[GATE]", line)


def find_block(lines: list[str], start: str, end: str | None) -> tuple[int, list[str]]:
    starts = [i for i, s in enumerate(lines) if re.search(start, s)]
    if len(starts) != 1:
        raise AssertionError(f"expected exactly one line matching {start!r}, found {len(starts)}")
    i = starts[0]
    if end is None:
        return i, lines[i:i + 1]
    for j in range(i + 1, len(lines)):
        if re.search(end, lines[j]):
            return i, lines[i:j + 1]
    raise AssertionError(f"no line matching {end!r} after {lines[i]!r}")


def shared_blocks(rel: str) -> dict[str, tuple[int, list[str]]]:
    lines = code_lines((REPO / rel).read_text(encoding="utf-8"))
    found = {}
    for name, start, end in SHARED_BLOCKS:
        try:
            found[name] = find_block(lines, start, end)
        except AssertionError as e:
            raise AssertionError(f"{rel}: shared block {name!r}: {e}") from None
    return found


class SharedBlocksTest(unittest.TestCase):
    """Bug caught: a fix to a shared check (e.g. the pod signal needing both conditions) made in one gate only."""

    def setUp(self) -> None:
        self.blocks = {mode: shared_blocks(rel) for mode, rel in GATES.items()}

    def test_shared_blocks_are_identical(self) -> None:
        for name, _, _ in SHARED_BLOCKS:
            with self.subTest(name):
                code = [normalize(s) for s in self.blocks["code"][name][1]]
                stop = [normalize(s) for s in self.blocks["stop"][name][1]]
                self.assertEqual(code, stop, f"block {name!r} differs between code-gate.sh and stop-gate.sh")

    def test_shared_blocks_run_in_the_same_order(self) -> None:
        for mode, blocks in self.blocks.items():
            with self.subTest(mode):
                order = sorted(blocks, key=lambda n: blocks[n][0])
                self.assertEqual(order, SHARED_ORDER)

    def test_messages_carry_their_own_gate_prefix(self) -> None:
        # bug caught: a message copied from the other gate tells the agent the wrong hook blocked it
        for mode, blocks in self.blocks.items():
            for name, (_, lines) in blocks.items():
                for line in lines:
                    m = ECHO.match(line)
                    if m:
                        with self.subTest(mode=mode, block=name):
                            self.assertTrue(m.group(2).startswith(f"[{mode}-gate] "), line)

    def test_pod_task_file_is_the_pod_mount(self) -> None:
        for mode, blocks in self.blocks.items():
            with self.subTest(mode):
                self.assertEqual(blocks["pod_signal"][1][0], "POD_TASK_FILE=/task/task.md")


def settings_stop_commands() -> list[str]:
    cfg = json.loads((REPO / SETTINGS).read_text(encoding="utf-8"))
    return [h["command"] for group in cfg.get("hooks", {}).get("Stop", [])
            for h in group.get("hooks", []) if h.get("type") == "command"]


def frontmatter_stop_commands(rel: str) -> list[str]:
    """The `command:` values under hooks: > Stop: of an agent file's frontmatter (no YAML library in CI)."""
    lines = (REPO / rel).read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        raise AssertionError(f"{rel}: no frontmatter")
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    fm = lines[1:end]

    def indent(s: str) -> int:
        return len(s) - len(s.lstrip())

    def section(body: list[str], key: str) -> list[str]:
        for i, s in enumerate(body):
            if s.strip() == f"{key}:":
                out = []
                for t in body[i + 1:]:
                    if t.strip() and indent(t) <= indent(s):
                        break
                    out.append(t)
                return out
        return []

    commands = []
    for s in section(section(fm, "hooks"), "Stop"):
        m = re.match(r"^\s*(?:-\s+)?command:\s*(.+?)\s*$", s)
        if m:
            value = m.group(1)
            commands.append(json.loads(value) if value.startswith('"') else value)
    return commands


class StopCallersTest(unittest.TestCase):
    """Bug caught: a hook file renamed, deleted or committed without its exec bit. The caller gets 126 / 127, which is
    not exit 2, so Claude Code lets every stop through and the gate is gone without a message."""

    def assert_runs_tracked_executable(self, where: str, command: str) -> None:
        argv = shlex.split(command)
        prefix = "$CLAUDE_PROJECT_DIR/"
        self.assertTrue(argv and argv[0].startswith(prefix),
                        f"{where}: {command!r} must run a file of the project directly (\"$CLAUDE_PROJECT_DIR\"/...)")
        rel = argv[0][len(prefix):]
        self.assertTrue((REPO / rel).is_file(), f"{where}: {rel} does not exist")
        staged = subprocess.run(["git", "ls-files", "-s", "--", rel], cwd=REPO, capture_output=True, text=True,
                                check=True).stdout.split()
        self.assertTrue(staged, f"{where}: {rel} is not tracked by git")
        self.assertEqual(staged[0], "100755", f"{where}: {rel} is tracked with mode {staged[0]}, not 100755")
        self.assertTrue(os.access(REPO / rel, os.X_OK), f"{where}: {rel} is not executable in the working tree")

    def test_settings_stop_hook_runs_a_tracked_executable(self) -> None:
        commands = settings_stop_commands()
        self.assertTrue(commands, f"{SETTINGS}: no Stop command")
        for c in commands:
            with self.subTest(c):
                self.assert_runs_tracked_executable(SETTINGS, c)

    def test_code_writer_stop_hook_runs_a_tracked_executable(self) -> None:
        commands = frontmatter_stop_commands(CODE_WRITER)
        self.assertTrue(commands, f"{CODE_WRITER}: no Stop command in the frontmatter")
        for c in commands:
            with self.subTest(c):
                self.assert_runs_tracked_executable(CODE_WRITER, c)


if __name__ == "__main__":
    unittest.main()
