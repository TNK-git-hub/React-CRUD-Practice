"""Behavioural tests of the format checks of k8s/agents/run.sh on task-lines.txt and scenarios.txt (task ConfigMap).

Run: python3 -m unittest discover -s .specify/scripts
dispatch.sh reads the task lines and scenario IDs from the approved tasks.md and sends them as plain values; run.sh
parses no markdown and only checks their format, before any agent runs. The block of run.sh from its
`[[ -f /task/task-lines.txt` line to `SPEC_SUM=` is extracted (as test_run_gates.py extracts its blocks), pointed at a
temporary folder instead of /task and run with bash, with a stub `fail`:
- task-lines.txt: one or more lines, each `- [ ] T<n> …` / `- [x] T<n> …` (any indentation); empty, blank or
  malformed lines (including a trailing newline, which leaves a blank last line) fail.
- scenarios.txt: exactly "-" (no scenarios) or scenario IDs separated by one space; anything else fails.
MutantTest deletes the validation loops from the block and shows the cases here then catch it.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RUN_SH = REPO / "k8s/agents/run.sh"
BASH = shutil.which("bash") or "/bin/bash"
LOCALES = ("C", "C.UTF-8")  # [A-Z] must not match lowercase letters in either

VALID_TASKS = "- [ ] T001 Add the list — Scenarios: LIB-001-S1, LIB-001-S2"
VALID_SCENARIOS = "LIB-001-S1"

GOOD_TASK_LINES = {
    "one task": VALID_TASKS,
    "two tasks, done and indented": "- [ ] T001 a — Scenarios: LIB-001-S1\n  - [x] T002 b\n- [X] T10",
    "no text after the ID": "- [ ] T7",
}
BAD_TASK_LINES = {
    "empty": "",
    "one space": " ",
    "spaces": "   ",
    "tab": "\t",
    "one newline": "\n",
    "two newlines": "\n\n",
    "trailing newline": VALID_TASKS + "\n",
    "blank line between tasks": "- [ ] T001 a\n\n- [ ] T002 b",
    "plain text": "hello",
    "second line malformed": "- [ ] T001 a\nnot a task",
    "star bullet": "* [ ] T001 a",
    "plus bullet": "+ [ ] T001 a",
    "no task ID": "- [ ] TXXX a",
    "two spaces after dash": "-  [ ] T001 a",
    "no space after dash": "-[ ] T001 a",
    "empty box": "- [] T001 a",
    "other box mark": "- [y] T001 a",
    "no space after box": "- [ ]T001 a",
    "lowercase t": "- [ ] t001 a",
    "T without digits": "- [ ] T a",
    "numbered list": "1. [ ] T001 a",
}
GOOD_SCENARIOS = {
    "dash: no scenarios": ("-", ""),
    "one ID": ("LIB-001-S1", "LIB-001-S1"),
    "several IDs": ("AB-001-S1 LIB-002-S12 ABCDE-999-S3", "AB-001-S1 LIB-002-S12 ABCDE-999-S3"),
}
BAD_SCENARIOS = {
    "empty": "",
    "one space": " ",
    "tab": "\t",
    "newline": "\n",
    "dash with trailing newline": "-\n",
    "dash with leading space": " -",
    "dash with trailing space": "- ",
    "two dashes": "--",
    "dash and an ID": "- LIB-001-S1",
    "word none": "none",
    "ID with trailing newline": "LIB-001-S1\n",
    "ID with leading space": " LIB-001-S1",
    "ID with trailing space": "LIB-001-S1 ",
    "two spaces between IDs": "LIB-001-S1  LIB-002-S1",
    "tab between IDs": "LIB-001-S1\tLIB-002-S1",
    "IDs on two lines": "LIB-001-S1\nLIB-002-S1",
    "comma-separated IDs": "LIB-001-S1,LIB-002-S1",
    "look-alike: letter after": "LIB-001-S1a",
    "look-alike: code too long": "XLIBRARY-001-S1",
    "look-alike: code too short": "L-001-S1",
    "look-alike: lowercase": "lib-001-s1",
    "look-alike: two-digit number": "LIB-01-S1",
    "look-alike: no scenario number": "LIB-001-S",
    "look-alike: requirement ID only": "LIB-001",
    "good ID then look-alike": "LIB-001-S1 LIB-002-S2x",
}


def task_block(text: str | None = None) -> str:
    """The format-check block of run.sh: from the `[[ -f /task/task-lines.txt` line up to `SPEC_SUM=`."""
    text = RUN_SH.read_text(encoding="utf-8") if text is None else text
    m = re.search(r"^  \[\[ -f /task/task-lines\.txt.*?(?=^  SPEC_SUM=)", text, re.S | re.M)
    assert m, f"task-file block not found in {RUN_SH}"
    return m.group(0)


def run_block(block: str, task_lines: str | None, scenarios: str | None, locale: str = "C") -> tuple[bool, str]:
    """(accepted, output) of the block run on the given file contents; None = the file is missing."""
    with tempfile.TemporaryDirectory() as d:
        for name, content in (("task-lines.txt", task_lines), ("scenarios.txt", scenarios)):
            if content is not None:
                with open(Path(d, name), "w", encoding="utf-8", newline="") as f:
                    f.write(content)
        script = ("set -euo pipefail\n"
                  "fail() { printf 'FAIL: %s\\n' \"$*\"; exit 1; }\n"
                  + block.replace("/task/", d + "/")
                  + "\nprintf 'OK\\nTASK_LINES=<%s>\\nSCENARIOS=<%s>\\n' \"$TASK_LINES\" \"$SCENARIOS\"\n")
        p = subprocess.run([BASH, "-c", script], capture_output=True, text=True,
                           env={"PATH": "/usr/bin:/bin", "LC_ALL": locale})
        out = p.stdout
        accepted = p.returncode == 0 and out.startswith("OK\n")
        if not accepted:
            assert p.returncode != 0, f"block printed no OK but exited 0: {out!r}"
        return accepted, out


class TaskFilesTest(unittest.TestCase):
    def test_block_reads_both_files_from_the_task_folder(self) -> None:
        # bug caught: the extraction found nothing to test (run.sh reads the files some other way)
        block = task_block()
        self.assertIn("/task/task-lines.txt", block)
        self.assertIn("/task/scenarios.txt", block)

    def test_missing_file_fails(self) -> None:
        # bug caught: an older dispatch.sh sends no task-lines.txt / scenarios.txt and the pod runs without the task list
        for tl, sc in ((None, VALID_SCENARIOS), (VALID_TASKS, None), (None, None)):
            with self.subTest(task_lines=tl, scenarios=sc):
                ok, out = run_block(task_block(), tl, sc)
                self.assertFalse(ok, out)
                self.assertIn("missing in the task ConfigMap", out)

    def test_valid_task_lines_pass_unchanged(self) -> None:
        # bug caught: a well-formed task list is refused, or reaches the agents' prompt altered
        for name, tl in GOOD_TASK_LINES.items():
            for loc in LOCALES:
                with self.subTest(name, locale=loc):
                    ok, out = run_block(task_block(), tl, VALID_SCENARIOS, loc)
                    self.assertTrue(ok, out)
                    self.assertIn(f"TASK_LINES=<{tl}>\n", out)

    def test_empty_blank_or_malformed_task_lines_fail(self) -> None:
        # bug caught: an empty, blank or look-alike task line gets through and the agents get no / the wrong task list
        for name, tl in BAD_TASK_LINES.items():
            for loc in LOCALES:
                with self.subTest(name, locale=loc):
                    ok, out = run_block(task_block(), tl, VALID_SCENARIOS, loc)
                    self.assertFalse(ok, out)
                    self.assertRegex(out, r"^FAIL: (task-lines\.txt is empty|invalid task line in task-lines\.txt)")

    def test_dash_or_valid_scenario_list_passes(self) -> None:
        # bug caught: "-" is not read as "no scenarios", or a valid list is refused or altered
        for name, (sc, expected) in GOOD_SCENARIOS.items():
            for loc in LOCALES:
                with self.subTest(name, locale=loc):
                    ok, out = run_block(task_block(), VALID_TASKS, sc, loc)
                    self.assertTrue(ok, out)
                    self.assertIn(f"SCENARIOS=<{expected}>\n", out)

    def test_anything_else_in_scenarios_fails(self) -> None:
        # bug caught: an empty / blank file reads as "no scenarios" (the scenario gate then checks nothing), or a
        # look-alike or badly separated ID gets through
        for name, sc in BAD_SCENARIOS.items():
            for loc in LOCALES:
                with self.subTest(name, locale=loc):
                    ok, out = run_block(task_block(), VALID_TASKS, sc, loc)
                    self.assertFalse(ok, out)
                    self.assertRegex(out, r"^FAIL: (scenarios\.txt must be|invalid scenario ID)")


class MutantTest(unittest.TestCase):
    """The cases above catch a run.sh whose validation loops were deleted."""

    def mutant(self, pattern: str) -> str:
        block = task_block()
        out, n = re.subn(pattern, "", block, flags=re.S | re.M)
        self.assertEqual(n, 1, f"pattern {pattern!r} not found once in the block")
        return out

    def test_without_the_task_line_loop_malformed_lines_get_through(self) -> None:
        block = self.mutant(r"^  while IFS= read -r l; do\n.*?^  done <<<\"\$TASK_LINES\"\n")
        caught = [n for n, tl in BAD_TASK_LINES.items() if run_block(block, tl, VALID_SCENARIOS)[0]]
        self.assertIn("star bullet", caught)
        self.assertIn("spaces", caught)
        self.assertIn("trailing newline", caught)

    def test_without_the_scenario_id_loop_look_alikes_get_through(self) -> None:
        block = self.mutant(r"^    for s in .*?^    done\n")
        caught = [n for n, sc in BAD_SCENARIOS.items() if run_block(block, VALID_TASKS, sc)[0]]
        self.assertIn("look-alike: letter after", caught)
        self.assertIn("word none", caught)
        self.assertIn("comma-separated IDs", caught)

    def test_without_the_list_shape_check_blank_and_badly_separated_get_through(self) -> None:
        block = self.mutant(r"^    \[\[ \"\$SCENARIOS\" =~ .*?\n.*?\n")
        caught = [n for n, sc in BAD_SCENARIOS.items() if run_block(block, VALID_TASKS, sc)[0]]
        self.assertIn("ID with leading space", caught)
        self.assertIn("IDs on two lines", caught)
        self.assertIn("two spaces between IDs", caught)


if __name__ == "__main__":
    unittest.main()
