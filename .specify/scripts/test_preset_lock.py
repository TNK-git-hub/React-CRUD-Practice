"""Tests of preset_lock.py: the one copy of the speckit-level4 preset matches .specify/presets.lock.json.

Run: python3 -m unittest discover -s .specify/scripts

The first test checks the real repo (this is what keeps the lock honest in CI). The others build a small repo in a
temporary folder, write its lock, break one thing and expect `check` to name it. `update` is only tested where it
must refuse (no specify on PATH, wrong specify version): it never runs the real CLI here.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import preset_lock as pl  # noqa: E402

REPO = Path(__file__).resolve().parents[2]

PRESET_YML = """schema_version: "1.0"

preset:
  id: "speckit-level4"
  name: "test"
  version: "0.3.1"

requires:
  speckit_version: ">=1.3.0"
"""


def skill_text(name: str) -> str:
    return f"---\nname: speckit-{name}\nmetadata:\n  source: preset:speckit-level4\n---\nbody of {name}\n"


class FakeRepo:
    def __init__(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="preset-lock-test-"))
        preset = self.root / pl.PRESET_DIR
        (preset / "commands").mkdir(parents=True)
        (preset / "preset.yml").write_text(PRESET_YML)
        for name in ("clarify", "plan", "specify"):
            (preset / "commands" / f"speckit.{name}.md").write_text(f"command {name}\n")
            skill = self.root / ".claude/skills" / f"speckit-{name}" / "SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text(skill_text(name))
        self.write_registry()
        pl.write_lock(self.root)

    def write_registry(self, version: str = "0.3.1", manifest_hash: str | None = None) -> None:
        if manifest_hash is None:
            data = (self.root / pl.PRESET_DIR / "preset.yml").read_bytes()
            manifest_hash = "sha256:" + hashlib.sha256(data).hexdigest()
        registry = {"schema_version": "1.0", "presets": {"speckit-level4": {
            "version": version, "source": "local", "manifest_hash": manifest_hash,
            "installed_at": "2026-01-01T00:00:00+00:00"}}}
        (self.root / pl.REGISTRY).write_text(json.dumps(registry))

    def cleanup(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)


class RealRepoTest(unittest.TestCase):
    def test_real_repo_matches_lock(self):
        errors = pl.check(REPO)
        self.assertEqual(errors, [], "repo does not match .specify/presets.lock.json:\n" + "\n".join(errors))

    def test_lock_has_no_timestamp(self):
        text = (REPO / pl.LOCK).read_text()
        self.assertNotIn("installed_at", text)


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.repo = FakeRepo()
        self.root = self.repo.root
        self.addCleanup(self.repo.cleanup)

    def assertFailsWith(self, fragment: str) -> None:
        errors = pl.check(self.root)
        self.assertTrue(any(fragment in e for e in errors), f"expected an error containing {fragment!r}, got {errors}")

    def test_fresh_lock_passes(self):
        self.assertEqual(pl.check(self.root), [])

    def test_lock_records_files_skills_and_version(self):
        lock = json.loads((self.root / pl.LOCK).read_text())
        self.assertEqual(lock["preset"], "speckit-level4")
        self.assertEqual(lock["version"], "0.3.1")
        self.assertEqual(sorted(lock["files"]), ["commands/speckit.clarify.md", "commands/speckit.plan.md",
                                                 "commands/speckit.specify.md", "preset.yml"])
        self.assertEqual(sorted(lock["skills"]), [".claude/skills/speckit-clarify/SKILL.md",
                                                  ".claude/skills/speckit-plan/SKILL.md",
                                                  ".claude/skills/speckit-specify/SKILL.md"])
        self.assertNotIn("installed_at", json.dumps(lock))

    def test_missing_lock_fails(self):
        (self.root / pl.LOCK).unlink()
        self.assertFailsWith("presets.lock.json not found")

    def test_missing_preset_file_fails(self):
        (self.root / pl.PRESET_DIR / "commands/speckit.plan.md").unlink()
        self.assertFailsWith("preset file missing: .specify/presets/speckit-level4/commands/speckit.plan.md")

    def test_extra_preset_file_fails(self):
        (self.root / pl.PRESET_DIR / "commands/speckit.extra.md").write_text("x\n")
        self.assertFailsWith("extra preset file: .specify/presets/speckit-level4/commands/speckit.extra.md")

    def test_ds_store_is_not_an_extra_file(self):
        (self.root / pl.PRESET_DIR / ".DS_Store").write_bytes(b"\0")
        self.assertEqual(pl.check(self.root), [])

    def test_changed_preset_file_fails(self):
        (self.root / pl.PRESET_DIR / "commands/speckit.specify.md").write_text("edited\n")
        self.assertFailsWith("preset file changed: .specify/presets/speckit-level4/commands/speckit.specify.md")

    def test_version_bump_without_update_fails(self):
        yml = self.root / pl.PRESET_DIR / "preset.yml"
        yml.write_text(PRESET_YML.replace('version: "0.3.1"', 'version: "0.3.2"'))
        self.assertFailsWith("preset version mismatch: preset.yml has '0.3.2', the lock has '0.3.1'")

    def test_changed_skill_fails(self):
        skill = self.root / ".claude/skills/speckit-plan/SKILL.md"
        skill.write_text(skill.read_text() + "hand edit\n")
        self.assertFailsWith("rendered skill changed: .claude/skills/speckit-plan/SKILL.md differs from the lock")

    def test_skill_without_source_line_fails(self):
        skill = self.root / ".claude/skills/speckit-clarify/SKILL.md"
        skill.write_text(skill.read_text().replace("  source: preset:speckit-level4\n", ""))
        pl.write_lock(self.root)  # even with a lock that matches, the source line is required
        self.assertFailsWith(".claude/skills/speckit-clarify/SKILL.md lacks 'source: preset:speckit-level4'")

    def test_missing_skill_fails(self):
        (self.root / ".claude/skills/speckit-specify/SKILL.md").unlink()
        self.assertFailsWith("rendered skill missing: .claude/skills/speckit-specify/SKILL.md")

    def test_registry_hash_mismatch_fails(self):
        self.repo.write_registry(manifest_hash="sha256:" + "0" * 64)
        self.assertFailsWith("manifest_hash 'sha256:" + "0" * 64 + "' is not the sha256 of")

    def test_registry_version_mismatch_fails(self):
        self.repo.write_registry(version="0.3.0")
        self.assertFailsWith(".specify/presets/.registry: version '0.3.0' differs from the lock's '0.3.1'")

    def test_registry_without_entry_fails(self):
        (self.root / pl.REGISTRY).write_text(json.dumps({"schema_version": "1.0", "presets": {}}))
        self.assertFailsWith("no entry for speckit-level4")

    def test_old_tools_copy_fails(self):
        (self.root / "tools/speckit-level4").mkdir(parents=True)
        self.assertFailsWith("tools/speckit-level4/ exists: the preset has one copy only")

    def test_cli_check_exit_codes(self):
        with redirect_stderr(io.StringIO()):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(pl.main(["check", "--root", str(self.root)]), 0)
            (self.root / pl.PRESET_DIR / "commands/speckit.plan.md").write_text("edited\n")
            self.assertEqual(pl.main(["check", "--root", str(self.root)]), 1)


class UpdateRefusesTest(unittest.TestCase):
    def setUp(self):
        self.repo = FakeRepo()
        self.addCleanup(self.repo.cleanup)
        self.bin = Path(tempfile.mkdtemp(prefix="preset-lock-bin-"))
        self.addCleanup(shutil.rmtree, self.bin, True)
        self.old_path = os.environ.get("PATH", "")
        self.addCleanup(os.environ.__setitem__, "PATH", self.old_path)
        self.lock_before = (self.repo.root / pl.LOCK).read_text()

    def fake_specify(self, version_line: str) -> None:
        script = self.bin / "specify"
        marker = self.bin / "ran-preset-update"
        script.write_text(f'#!/bin/sh\nif [ "$1" = "--version" ]; then echo "{version_line}"; exit 0; fi\n'
                          f'touch "{marker}"\n')
        script.chmod(script.stat().st_mode | stat.S_IXUSR)

    def run_update(self) -> tuple[int, str]:
        os.environ["PATH"] = str(self.bin)
        err = io.StringIO()
        with redirect_stderr(err):
            code = pl.main(["update", "--root", str(self.repo.root)])
        return code, err.getvalue()

    def test_refuses_without_specify(self):
        code, err = self.run_update()
        self.assertEqual(code, 1)
        self.assertIn("`specify` CLI is not on PATH", err)

    def test_refuses_other_specify_version(self):
        self.fake_specify("specify 1.5.0")
        code, err = self.run_update()
        self.assertEqual(code, 1)
        self.assertIn("specify version is 1.5.0, 1.4.x is required", err)
        self.assertFalse((self.bin / "ran-preset-update").exists(), "preset update must not run")
        self.assertEqual((self.repo.root / pl.LOCK).read_text(), self.lock_before)


if __name__ == "__main__":
    unittest.main()
