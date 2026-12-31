#!/usr/bin/env python3
"""Reads harness/tiers.yaml, the one table of model labels (strong | fast | judge). Pure standard library (3.9+).

    tiers.py backend | escalate-after          one value
    tiers.py model <strong|fast|judge>         the model name of that label for the active backend
    tiers.py max-turns | max-usd <strong|fast>  the ceiling of one agent session in the pod
    tiers.py step <agent>                      the label of a fixed step (steps:)

Exit 0 ok; 1 the file is missing or breaks a rule (fail closed: no default model is ever guessed); 2 usage.
The file is a strict YAML subset, so that no YAML library is needed: blank lines, `# comments`, `key: value` at column
0, or `key:` followed by lines indented by exactly two spaces. Anything else is an error, never skipped.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REL = "harness/tiers.yaml"
LABELS = ("strong", "fast", "judge")
BACKENDS = ("subscription", "gateway")
CEILINGS = {"max_turns": 1000, "max_usd": 100}  # key -> the highest value that is not taken for a typo
POD_LABELS = ("strong", "fast")
KEYS = {"backend", "escalate_after", "steps", *BACKENDS, *CEILINGS}
LINE_RE = re.compile(r"^(  )?([a-z][a-z_-]*):(?: +([A-Za-z0-9][A-Za-z0-9._/:\[\]-]*))?$")
MAX_ESCALATE = 5


class TiersError(Exception):
    pass


def parse(text: str) -> dict:
    data: dict = {}
    block: dict | None = None
    for n, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r"(^|\s)#.*$", "", raw).rstrip()
        if not line:
            continue
        m = LINE_RE.match(line)
        if not m:
            raise TiersError(f"line {n}: not 'key: value' (or a key indented by two spaces): {raw.strip()}")
        nested, key, value = m.groups()
        if nested:
            if block is None or value is None:
                raise TiersError(f"line {n}: '{key}' needs a value, inside a block")
            target = block
        else:
            target, block = data, None
        if key in target:
            raise TiersError(f"line {n}: '{key}' is given twice")
        if value is None:
            block = target[key] = {}
        else:
            target[key] = value
    check(data)
    return data


def check(data: dict) -> None:
    if set(data) != KEYS:
        raise TiersError(f"top-level keys must be exactly {', '.join(sorted(KEYS))}; got {', '.join(sorted(data))}")
    if data["backend"] not in BACKENDS:
        raise TiersError(f"backend must be one of {', '.join(BACKENDS)}")
    after = data["escalate_after"]
    if not isinstance(after, str) or not re.fullmatch(r"[1-9]", after) or int(after) > MAX_ESCALATE:
        raise TiersError(f"escalate_after must be 1 to {MAX_ESCALATE}")
    for name in BACKENDS:
        if not isinstance(data[name], dict) or set(data[name]) != set(LABELS):
            raise TiersError(f"{name}: must give a model for exactly {', '.join(LABELS)}")
    for name, highest in CEILINGS.items():
        if not isinstance(data[name], dict) or set(data[name]) != set(POD_LABELS):
            raise TiersError(f"{name}: must give a ceiling for exactly {', '.join(POD_LABELS)}")
        for label, value in data[name].items():
            if not re.fullmatch(r"[1-9][0-9]{0,5}", value) or int(value) > highest:
                raise TiersError(f"{name}: {label}: must be a whole number from 1 to {highest}, got '{value}'")
    if not isinstance(data["steps"], dict) or not data["steps"]:
        raise TiersError("steps: must be a block")
    for step, label in data["steps"].items():
        if label not in LABELS:
            raise TiersError(f"steps: {step}: '{label}' is not one of {', '.join(LABELS)}")


def load(root: Path) -> dict:
    try:
        return parse((root / REL).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        raise TiersError(str(e)) from e


def model(data: dict, label: str) -> str:
    return data[data["backend"]][label]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="reads harness/tiers.yaml")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("backend")
    sub.add_parser("escalate-after")
    sub.add_parser("model").add_argument("label", choices=LABELS)
    for name in CEILINGS:
        sub.add_parser(name.replace("_", "-")).add_argument("label", choices=POD_LABELS)
    sub.add_parser("step").add_argument("name")
    args = parser.parse_args(argv)
    try:
        data = load(args.root)
        if args.command == "backend":
            print(data["backend"])
        elif args.command == "escalate-after":
            print(data["escalate_after"])
        elif args.command == "model":
            print(model(data, args.label))
        elif args.command in ("max-turns", "max-usd"):
            print(data[args.command.replace("-", "_")][args.label])
        elif args.name in data["steps"]:
            print(data["steps"][args.name])
        else:
            raise TiersError(f"steps: no step '{args.name}'")
    except TiersError as e:
        print(f"tiers: {REL}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
