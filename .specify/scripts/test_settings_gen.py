"""Tests for settings_gen.py: .claude/settings.json is the render of the template + the active profile's fragment.

Run: python3 -m unittest discover -s .specify/scripts
The repo's own files are only read. The rule tests use a throwaway root with copies of the template, the fragments and
harness.json.
"""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_config as hc  # noqa: E402
import settings_gen as sg  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


def guard_command(settings: dict) -> str:
    """As test_guard_command.py reads it: the one PreToolUse command that runs guard.mjs."""
    (cmd,) = [h["command"] for e in settings["hooks"]["PreToolUse"] for h in e["hooks"] if "guard.mjs" in h.get("command", "")]
    return cmd


class RepoSettingsTest(unittest.TestCase):
    def test_committed_settings_json_is_the_render_of_the_active_profile(self) -> None:
        committed = (REPO / sg.SETTINGS).read_text(encoding="utf-8")
        self.assertEqual(committed, sg.render(REPO),
                         "run: python3 .specify/scripts/settings_gen.py render > .claude/settings.json")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(sg.main(["check", "--root", str(REPO)]), 0, out.getvalue() + err.getvalue())

    def test_every_profile_has_a_fragment_and_renders_with_the_blocking_guard(self) -> None:
        profiles = sorted(p.stem for p in (REPO / ".claude/stacks").glob("*.json"))
        fragments = sorted(p.stem for p in (REPO / sg.FRAGMENTS).glob("*.json"))
        self.assertEqual(profiles, fragments)
        for name in profiles:
            with self.subTest(profile=name):
                settings = json.loads(sg.render(REPO, name))
                self.assertTrue(guard_command(settings).endswith("|| exit 2"))
                # the hooks and the deny list are the template's, whatever the profile
                template = json.loads((REPO / sg.TEMPLATE).read_text(encoding="utf-8"))
                self.assertEqual(settings["hooks"], template["hooks"])
                self.assertEqual(settings["permissions"]["deny"], template["permissions"]["deny"])
                self.assertIn("Bash(python3 -I .specify/scripts/harness_run.py:*)", settings["permissions"]["allow"])

    def test_profile_specific_parts(self) -> None:
        ts = json.loads(sg.render(REPO, "ts-pnpm-vitest"))
        py = json.loads(sg.render(REPO, "python-pytest"))
        self.assertTrue(ts["enabledPlugins"]["typescript-lsp@claude-plugins-official"])
        self.assertNotIn("pyright-lsp@claude-plugins-official", ts["enabledPlugins"])
        self.assertTrue(py["enabledPlugins"]["pyright-lsp@claude-plugins-official"])
        self.assertNotIn("typescript-lsp@claude-plugins-official", py["enabledPlugins"])
        self.assertIn("Bash(pnpm ci:local)", ts["permissions"]["allow"])
        self.assertFalse([a for a in py["permissions"]["allow"] if "pnpm" in a])


class RulesTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / sg.FRAGMENTS).mkdir(parents=True)
        shutil.copy(REPO / sg.TEMPLATE, self.root / sg.TEMPLATE)
        shutil.copy(REPO / hc.CONFIG, self.root / hc.CONFIG)
        for f in (REPO / sg.FRAGMENTS).glob("*.json"):
            shutil.copy(f, self.root / sg.FRAGMENTS / f.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def edit(self, rel: str, change) -> None:  # type: ignore[no-untyped-def]
        p = self.root / rel
        data = json.loads(p.read_text(encoding="utf-8"))
        change(data)
        p.write_text(json.dumps(data), encoding="utf-8")

    def assert_refused(self, message: str, profile: str = "ts-pnpm-vitest") -> None:
        with self.assertRaises(sg.SettingsError) as ctx:
            sg.render(self.root, profile)
        self.assertIn(message, str(ctx.exception))

    def frag(self, name: str = "ts-pnpm-vitest") -> str:
        return f"{sg.FRAGMENTS}/{name}.json"

    def test_guard_command_must_keep_exit_2(self) -> None:
        def drop(d: dict) -> None:
            d["hooks"]["PreToolUse"][0]["hooks"][0]["command"] = 'node "$CLAUDE_PROJECT_DIR/.claude/hooks/guard.mjs"'
        self.edit(sg.TEMPLATE, drop)
        self.assert_refused("must end in '|| exit 2'")

    def test_harness_run_allow_entry_is_the_isolated_form(self) -> None:
        # review H1b: the allow entry names `python3 -I`, the only form guard.mjs allows; any other harness_run entry is refused
        def swap(d: dict) -> None:
            allow = d["permissions"]["allow"]
            allow[allow.index(sg.HARNESS_RUN_ALLOW)] = "Bash(python3 .specify/scripts/harness_run.py:*)"
        self.edit(sg.TEMPLATE, swap)
        self.assert_refused("harness_run.py allow entry must be exactly")

    def test_harness_run_allow_entry_is_required_and_not_in_a_fragment(self) -> None:
        self.edit(sg.TEMPLATE, lambda d: d["permissions"]["allow"].remove(sg.HARNESS_RUN_ALLOW))
        self.assert_refused("must allow Bash(python3 -I .specify/scripts/harness_run.py:*)")

    def test_a_fragment_cannot_add_another_harness_run_entry(self) -> None:
        self.edit(self.frag(), lambda d: d["permissions"]["allow"].append("Bash(python3 .specify/scripts/harness_run.py test:*)"))
        self.assert_refused("harness_run.py allow entry must be exactly")

    def test_exactly_one_guard_command(self) -> None:
        self.edit(sg.TEMPLATE, lambda d: d["hooks"].update(PreToolUse=[]))
        self.assert_refused("exactly one guard.mjs command")

    def test_a_fragment_cannot_add_hooks_or_deny_entries(self) -> None:
        self.edit(self.frag(), lambda d: d.update(hooks={"PreToolUse": []}))
        self.assert_refused("only the keys enabledPlugins and permissions")

    def test_a_fragment_cannot_add_deny_entries(self) -> None:
        self.edit(self.frag(), lambda d: d["permissions"].update(deny=[]))
        self.assert_refused("permissions may only hold allow")

    def test_plugin_in_both(self) -> None:
        self.edit(self.frag(), lambda d: d["enabledPlugins"].update({"commit-commands@claude-plugins-official": False}))
        self.assert_refused("is in both")

    def test_duplicate_allow_entry(self) -> None:
        self.edit(self.frag(), lambda d: d["permissions"]["allow"].append("Bash(git status:*)"))
        self.assert_refused("allow entry Bash(git status:*) is in both")

    def test_bad_plugin_value_and_missing_fragment(self) -> None:
        self.edit(self.frag(), lambda d: d["enabledPlugins"].update(x="yes"))
        self.assert_refused("enabledPlugins must map")
        (self.root / self.frag("python-pytest")).unlink()
        self.assert_refused("not found", "python-pytest")
        self.assert_refused("kebab-case", "../x")

    def test_check_reports_a_difference(self) -> None:
        (self.root / sg.SETTINGS).write_text(sg.render(self.root).replace("pnpm ci:local", "pnpm ci"), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(sg.main(["check", "--root", str(self.root)]), 1)
        self.assertIn("-      \"Bash(pnpm ci)\"", out.getvalue())
        self.assertIn("render > .claude/settings.json", err.getvalue())

    def test_render_follows_the_active_profile(self) -> None:
        def to_python(d: dict) -> None:
            d["stack"] = json.loads((REPO / ".claude/stacks/python-pytest.json").read_text(encoding="utf-8"))
        self.edit(hc.CONFIG, to_python)
        self.assertEqual(sg.render(self.root), sg.render(self.root, "python-pytest"))
        self.edit(hc.CONFIG, lambda d: d.update(version=1))
        self.assert_refused("version", None)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
