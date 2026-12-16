#!/usr/bin/env python3
"""Lock the one copy of the speckit-level4 preset and the skills Spec Kit renders from it.

The preset lives in one place only: .specify/presets/speckit-level4/ (the installed copy is the source).
.specify/presets.lock.json records its id, its version and a sha256 of every preset file and of the three skills
Spec Kit renders from it (.claude/skills/speckit-{specify,clarify,plan}/SKILL.md). It never records a timestamp.

Usage:
    python3 .specify/scripts/preset_lock.py check    # exit 1 and list every problem when the repo does not match the lock
    python3 .specify/scripts/preset_lock.py update   # re-render the skills with the specify CLI, then rewrite the lock

`check` fails when: a preset file is missing, extra or changed; preset.yml's version differs from the lock; the
.registry entry has another version or a manifest_hash that is not the sha256 of preset.yml; a rendered skill is
missing, differs from the lock or lacks "source: preset:speckit-level4"; tools/speckit-level4/ exists (the old
second copy).

`update` (after editing the preset and bumping its version): copies the preset to a fresh temporary folder, runs
`specify preset update speckit-level4 --dev <tmp>/speckit-level4` (never --dev on the installed folder: Spec Kit
deletes the destination before it copies the source), removes the temporary folder, then rewrites the lock and
runs `check`. It refuses to run when `specify` is not on PATH or its version is not 1.4.x.

Exit codes: 0 ok, 1 check failed or update refused / failed, 2 usage error. Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PRESET_ID = "speckit-level4"
PRESET_DIR = Path(".specify/presets") / PRESET_ID
REGISTRY = Path(".specify/presets/.registry")
LOCK = Path(".specify/presets.lock.json")
OLD_COPY = Path("tools") / PRESET_ID
SKILLS = tuple(Path(".claude/skills") / f"speckit-{name}" / "SKILL.md" for name in ("clarify", "plan", "specify"))
SOURCE_LINE = f"source: preset:{PRESET_ID}"
SPECIFY_VERSION_RE = re.compile(r"^1\.4\.\d+$")
# OS clutter that is never part of the preset (and is gitignored).
IGNORED_NAMES = {".DS_Store", "__pycache__"}


def default_root() -> Path:
    # .specify/scripts/preset_lock.py -> repo root is two levels above .specify/
    return Path(__file__).resolve().parents[2]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def preset_files(root: Path) -> dict[str, str]:
    """{path relative to the preset folder (posix): sha256} for every file of the installed preset."""
    base = root / PRESET_DIR
    out: dict[str, str] = {}
    if not base.is_dir():
        return out
    for path in sorted(base.rglob("*")):
        rel = path.relative_to(base)
        if any(part in IGNORED_NAMES for part in rel.parts) or not path.is_file():
            continue
        out[rel.as_posix()] = sha256_file(path)
    return out


def preset_version(preset_yml: Path) -> str | None:
    """The `version:` of the `preset:` block of preset.yml (no YAML parser: stdlib only)."""
    in_preset = False
    for line in preset_yml.read_text(encoding="utf-8").splitlines():
        if re.match(r"^preset:\s*$", line):
            in_preset = True
            continue
        if in_preset and re.match(r"^\S", line):
            break
        m = re.match(r"""^\s+version:\s*["']?([^"'\s#]+)["']?""", line)
        if in_preset and m:
            return m.group(1)
    return None


def build_lock(root: Path) -> dict:
    files = preset_files(root)
    if "preset.yml" not in files:
        raise SystemExit(f"preset_lock: {PRESET_DIR}/preset.yml not found")
    version = preset_version(root / PRESET_DIR / "preset.yml")
    if not version:
        raise SystemExit(f"preset_lock: no preset version in {PRESET_DIR}/preset.yml")
    skills = {}
    for skill in SKILLS:
        if not (root / skill).is_file():
            raise SystemExit(f"preset_lock: rendered skill {skill} not found")
        skills[skill.as_posix()] = sha256_file(root / skill)
    return {"preset": PRESET_ID, "version": version, "files": files, "skills": skills}


def write_lock(root: Path) -> dict:
    lock = build_lock(root)
    (root / LOCK).write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return lock


def check(root: Path) -> list[str]:
    """Every difference between the repo and the lock, as a list of messages (empty = ok)."""
    errors: list[str] = []
    lock_path = root / LOCK
    if not lock_path.is_file():
        return [f"{LOCK} not found: run `python3 .specify/scripts/preset_lock.py update`"]
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        locked_files = dict(lock["files"])
        locked_skills = dict(lock["skills"])
        locked_version = str(lock["version"])
        if lock["preset"] != PRESET_ID:
            errors.append(f"{LOCK}: preset is {lock['preset']!r}, expected {PRESET_ID!r}")
    except (ValueError, KeyError, TypeError) as exc:
        return [f"{LOCK} is not a valid lock ({exc.__class__.__name__}: {exc})"]

    if (root / OLD_COPY).exists():
        errors.append(f"{OLD_COPY}/ exists: the preset has one copy only, {PRESET_DIR}/; delete {OLD_COPY}/")

    actual = preset_files(root)
    for rel in sorted(set(locked_files) - set(actual)):
        errors.append(f"preset file missing: {PRESET_DIR}/{rel} (in the lock, not on disk)")
    for rel in sorted(set(actual) - set(locked_files)):
        errors.append(f"extra preset file: {PRESET_DIR}/{rel} (on disk, not in the lock)")
    for rel in sorted(set(actual) & set(locked_files)):
        if actual[rel] != locked_files[rel]:
            errors.append(f"preset file changed: {PRESET_DIR}/{rel} differs from the lock"
                          " (edit + bump the version, then run `preset_lock.py update`)")

    preset_yml = root / PRESET_DIR / "preset.yml"
    if preset_yml.is_file():
        version = preset_version(preset_yml)
        if version != locked_version:
            errors.append(f"preset version mismatch: preset.yml has {version!r}, the lock has {locked_version!r}")

    registry_path = root / REGISTRY
    try:
        entry = json.loads(registry_path.read_text(encoding="utf-8"))["presets"][PRESET_ID]
    except (OSError, ValueError, KeyError, TypeError):
        errors.append(f"{REGISTRY}: no entry for {PRESET_ID} (preset not installed with the specify CLI)")
    else:
        if str(entry.get("version")) != locked_version:
            errors.append(f"{REGISTRY}: version {entry.get('version')!r} differs from the lock's {locked_version!r}"
                          " (run `preset_lock.py update`)")
        if preset_yml.is_file():
            expected_hash = "sha256:" + sha256_file(preset_yml)
            if entry.get("manifest_hash") != expected_hash:
                errors.append(f"{REGISTRY}: manifest_hash {entry.get('manifest_hash')!r} is not the sha256 of"
                              f" {PRESET_DIR}/preset.yml ({expected_hash}) (run `preset_lock.py update`)")

    for skill in SKILLS:
        key = skill.as_posix()
        path = root / skill
        if not path.is_file():
            errors.append(f"rendered skill missing: {key}")
            continue
        if SOURCE_LINE not in path.read_text(encoding="utf-8"):
            errors.append(f"rendered skill {key} lacks {SOURCE_LINE!r}: it was not rendered from the preset")
        if key not in locked_skills:
            errors.append(f"rendered skill {key} is not in the lock")
        elif sha256_file(path) != locked_skills[key]:
            errors.append(f"rendered skill changed: {key} differs from the lock"
                          " (never hand-edit it: edit the preset, then run `preset_lock.py update`)")
    for key in sorted(set(locked_skills) - {s.as_posix() for s in SKILLS}):
        errors.append(f"{LOCK}: unexpected skill {key}")
    return errors


def specify_version(specify: str) -> str | None:
    try:
        out = subprocess.run([specify, "--version"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"(\d+\.\d+\.\d+)", out.stdout + out.stderr)
    return m.group(1) if m else None


def update(root: Path) -> int:
    specify = shutil.which("specify")
    if not specify:
        print("preset_lock update: refused: the `specify` CLI is not on PATH (Spec Kit 1.4.x is required)", file=sys.stderr)
        return 1
    version = specify_version(specify)
    if not version or not SPECIFY_VERSION_RE.match(version):
        print(f"preset_lock update: refused: specify version is {version or 'unknown'}, 1.4.x is required"
              " (a newer Spec Kit may render the skills differently: review it first)", file=sys.stderr)
        return 1
    source = root / PRESET_DIR
    if not (source / "preset.yml").is_file():
        print(f"preset_lock update: {PRESET_DIR}/preset.yml not found", file=sys.stderr)
        return 1

    tmp = Path(tempfile.mkdtemp(prefix="preset-lock-"))
    try:
        copy = tmp / PRESET_ID
        shutil.copytree(source, copy, ignore=shutil.ignore_patterns(*IGNORED_NAMES))
        cmd = [specify, "preset", "update", PRESET_ID, "--dev", str(copy)]
        print("preset_lock update: " + " ".join(cmd[1:]), flush=True)
        result = subprocess.run(cmd, cwd=root)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if result.returncode != 0:
        print(f"preset_lock update: specify exited with {result.returncode}; the lock was not rewritten", file=sys.stderr)
        return 1

    lock = write_lock(root)
    print(f"preset_lock update: wrote {LOCK} ({PRESET_ID} {lock['version']}, {len(lock['files'])} preset files,"
          f" {len(lock['skills'])} skills)")
    errors = check(root)
    for err in errors:
        print(f"FAIL {err}", file=sys.stderr)
    return 1 if errors else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("check", "update"))
    parser.add_argument("--root", type=Path, default=None, help="repo root (default: the repo of this script)")
    args = parser.parse_args(argv)
    root = (args.root or default_root()).resolve()
    if args.command == "update":
        return update(root)
    errors = check(root)
    for err in errors:
        print(f"FAIL {err}", file=sys.stderr)
    if errors:
        return 1
    print(f"preset_lock check: OK ({PRESET_ID} matches {LOCK})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
