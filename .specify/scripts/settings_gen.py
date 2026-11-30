#!/usr/bin/env python3
""".claude/settings.json from a committed template plus a small fragment of the active stack profile.

    python3 .specify/scripts/settings_gen.py render [--profile NAME] [--root R]
    python3 .specify/scripts/settings_gen.py check  [--root R]

render  prints the settings.json of profile NAME (default: stack.name of .claude/harness.json) on stdout. It never
        writes a file: install it with `python3 .specify/scripts/settings_gen.py render > .claude/settings.json`
        (a write into .claude/, so guard.mjs asks the user).
check   exits 0 when .claude/settings.json is exactly (byte for byte) the render of the active profile, 1 with a diff
        otherwise. CI runs it (job spec-check).
Exit 2: a template / fragment / harness.json that breaks the rules below.

.claude/settings.template.json: everything that does not depend on the stack: the hooks, the deny list, the plugins and
allow entries of every profile. Its PreToolUse hooks must hold exactly one guard.mjs command, and that command ends in
"|| exit 2" (hooks/README.md: a guard that cannot run must block, not let the call through). Its allow list holds
"Bash(python3 -I .specify/scripts/harness_run.py:*)" (HARNESS_RUN_ALLOW), and no other harness_run entry exists in
the template or a fragment (guard.mjs allows only the isolated form).
.claude/stacks/settings/<profile>.json, the fragment of one profile: only "enabledPlugins" (name -> true / false) and
"permissions": {"allow": [...]}. No hooks, no deny entries: a profile can only add plugins and allow entries.
Merge: enabledPlugins = template + fragment (a plugin in both is an error); permissions.allow = the template's entries,
then the fragment's (a duplicate is an error); every other key as in the template, in the template's order.
Output: JSON with an indent of 2 and a final newline.
"""

from __future__ import annotations

import argparse
import copy
import difflib
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_config as hc  # noqa: E402

TEMPLATE = ".claude/settings.template.json"
FRAGMENTS = ".claude/stacks/settings"
SETTINGS = ".claude/settings.json"
GUARD_TAIL = "|| exit 2"
# The one allow entry of harness_run.py: the isolated form, the only one guard.mjs allows (review H1b)
HARNESS_RUN_ALLOW = "Bash(python3 -I .specify/scripts/harness_run.py:*)"
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


class SettingsError(Exception):
    """A template or fragment that breaks the rules."""


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise SettingsError(f"{path} not found") from e
    except (OSError, ValueError) as e:
        raise SettingsError(f"{path} cannot be read as JSON: {e}") from e


def guard_commands(settings: dict) -> list[str]:
    return [h.get("command", "") for entry in settings.get("hooks", {}).get("PreToolUse", [])
            for h in entry.get("hooks", []) if "guard.mjs" in h.get("command", "")]


def check_template(t: object) -> dict:
    if not isinstance(t, dict):
        raise SettingsError(f"{TEMPLATE} must be a JSON object")
    guards = guard_commands(t)
    if len(guards) != 1:
        raise SettingsError(f"{TEMPLATE}: the PreToolUse hooks must hold exactly one guard.mjs command, found {len(guards)}")
    if not guards[0].rstrip().endswith(GUARD_TAIL):
        raise SettingsError(f"{TEMPLATE}: the guard command must end in '{GUARD_TAIL}' (hooks/README.md), got: {guards[0]}")
    allow = t.get("permissions", {}).get("allow", [])
    if not isinstance(allow, list):
        raise SettingsError(f"{TEMPLATE}: permissions.allow must be a list")
    check_harness_run_allow(allow)
    return t


def check_harness_run_allow(allow: list) -> None:
    """Exactly one harness_run.py allow entry, HARNESS_RUN_ALLOW (python3 -I), and no other form of it."""
    other = [a for a in allow if isinstance(a, str) and "harness_run" in a and a != HARNESS_RUN_ALLOW]
    if other:
        raise SettingsError(f"the harness_run.py allow entry must be exactly {HARNESS_RUN_ALLOW}, got {other}")
    if HARNESS_RUN_ALLOW not in allow:
        raise SettingsError(f"{TEMPLATE}: permissions.allow must allow {HARNESS_RUN_ALLOW}")


def check_fragment(name: str, f: object) -> dict:
    where = f"{FRAGMENTS}/{name}.json"
    if not isinstance(f, dict) or set(f) - {"enabledPlugins", "permissions"}:
        raise SettingsError(f"{where}: only the keys enabledPlugins and permissions are allowed")
    plugins = f.get("enabledPlugins", {})
    if not isinstance(plugins, dict) or not all(isinstance(k, str) and isinstance(v, bool) for k, v in plugins.items()):
        raise SettingsError(f"{where}: enabledPlugins must map plugin names to true / false")
    perms = f.get("permissions", {})
    if not isinstance(perms, dict) or set(perms) - {"allow"}:
        raise SettingsError(f"{where}: permissions may only hold allow (no deny, no other key)")
    allow = perms.get("allow", [])
    if not isinstance(allow, list) or not all(isinstance(a, str) and a for a in allow):
        raise SettingsError(f"{where}: permissions.allow must be a list of non-empty strings")
    return f


def render(root: Path, profile: str | None = None) -> str:
    """The text of .claude/settings.json for `profile` (default: the active one of harness.json)."""
    root = Path(root)
    if profile is None:
        try:
            profile = hc.load(root)["stack"]["name"]
        except hc.ConfigError as e:
            raise SettingsError(str(e)) from e
    if not NAME_RE.match(profile):
        raise SettingsError(f"profile '{profile}' must be a kebab-case name")
    template = check_template(_read_json(root / TEMPLATE))
    fragment = check_fragment(profile, _read_json(root / FRAGMENTS / f"{profile}.json"))
    out = copy.deepcopy(template)
    plugins = out.setdefault("enabledPlugins", {})
    for k, v in fragment.get("enabledPlugins", {}).items():
        if k in plugins:
            raise SettingsError(f"plugin {k} is in both {TEMPLATE} and the fragment of {profile}")
        plugins[k] = v
    allow = out.setdefault("permissions", {}).setdefault("allow", [])
    for entry in fragment.get("permissions", {}).get("allow", []):
        if entry in allow:
            raise SettingsError(f"allow entry {entry} is in both {TEMPLATE} and the fragment of {profile} (or twice)")
        allow.append(entry)
    if len(set(allow)) != len(allow):
        raise SettingsError(f"{TEMPLATE}: permissions.allow has a duplicate entry")
    check_template(out)
    return json.dumps(out, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="build .claude/settings.json from the template and the stack fragment")
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("render", help="print the settings.json of a profile")
    r.add_argument("--profile", default=None)
    c = sub.add_parser("check", help="the committed settings.json is the render of the active profile")
    for p in (r, c):
        p.add_argument("--root", type=Path, default=None)
    args = parser.parse_args(argv)
    root = (args.root or hc.default_root()).resolve()
    try:
        text = render(root, getattr(args, "profile", None))
    except SettingsError as e:
        print(f"settings_gen.py: {e}", file=sys.stderr)
        return 2
    if args.command == "render":
        sys.stdout.write(text)
        return 0
    try:
        current = (root / SETTINGS).read_text(encoding="utf-8")
    except OSError as e:
        print(f"settings_gen.py: {SETTINGS} cannot be read: {e}", file=sys.stderr)
        return 2
    if current == text:
        print(f"{SETTINGS} is the render of the active profile")
        return 0
    sys.stdout.writelines(difflib.unified_diff(current.splitlines(True), text.splitlines(True),
                                               f"{SETTINGS} (committed)", f"{SETTINGS} (render)"))
    print(f"settings_gen.py: {SETTINGS} differs from the render: "
          f"python3 .specify/scripts/settings_gen.py render > {SETTINGS}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
