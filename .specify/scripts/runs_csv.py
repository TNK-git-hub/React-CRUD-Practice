#!/usr/bin/env python3
"""Appends one row to docs/harness/runs.csv, the numbers every phase of the roadmap is compared with.

    runs_csv.py append --root <repo> job=<id> tier=fast model=sonnet gate_red=2 result=FAILED reason="..."

k8s/agents/dispatch.sh calls it once per pod run it waited for. A field that is not given stays empty: token counts and
cost are unknown on the subscription backend, and an empty cell never reads as 0. `date` is filled in here.
The header is checked first (another header: exit 1, nothing written); the append holds a lock, since dispatches run in
parallel. Values are flattened to one line, and one that a spreadsheet would run as a formula gets a leading quote.
"""

from __future__ import annotations

import csv
import fcntl
import io
import sys
from datetime import datetime
from pathlib import Path

REL = "docs/harness/runs.csv"
COLUMNS = ("date", "job", "change", "task", "runtime", "tier", "model", "tokens_in", "tokens_out", "cost_usd",
           "gate_red", "mutation", "hidden", "seconds", "result", "escalated", "reason", "pr")


def clean(value: str) -> str:
    value = " ".join(value.split())
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value


def row(cells: list[str]) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerow(cells)
    return out.getvalue()


def append(root: Path, fields: dict[str, str]) -> None:
    unknown = sorted(set(fields) - set(COLUMNS))
    if unknown:
        raise ValueError(f"unknown column(s): {', '.join(unknown)}")
    fields = {"date": datetime.now().astimezone().isoformat(timespec="seconds"), **fields}
    path = root / REL
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8", newline="") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        text = f.read()
        if not text:
            f.write(row(list(COLUMNS)))
        elif text.split("\n", 1)[0].rstrip("\r") + "\n" != row(list(COLUMNS)):
            raise ValueError(f"{REL}: the header is not the one runs_csv.py writes")
        elif not text.endswith("\n"):
            f.write("\n")
        f.write(row([clean(fields.get(c, "")) for c in COLUMNS]))


def main(argv: list[str]) -> int:
    if len(argv) < 4 or argv[0] != "append" or argv[1] != "--root" or not all("=" in a for a in argv[3:]):
        print("usage: runs_csv.py append --root <repo> <column>=<value> ...", file=sys.stderr)
        return 2
    try:
        append(Path(argv[2]), dict(a.split("=", 1) for a in argv[3:]))
    except (OSError, ValueError) as e:
        print(f"runs_csv: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
