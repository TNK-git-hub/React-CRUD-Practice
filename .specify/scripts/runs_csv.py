#!/usr/bin/env python3
"""Appends one row to docs/harness/runs.csv, the numbers every phase of the roadmap is compared with.

    runs_csv.py append --root <repo> job=<id> tier=fast model=sonnet gate_red=2 result=FAILED reason="..."

k8s/agents/dispatch.sh calls it once per pod run it waited for, and once per `dispatch.sh --hidden-only` (runtime
`hidden-only`: the hidden tests of an open PR, no pod; tier, model, result and pod_result stay empty: leave it out when
counting runs; the row of the pod run itself is not changed). A field that is not given stays empty, and an empty cell
never reads as 0. `date` is filled in here. What the columns mean:
  result      the last RESULT line of dispatch.sh: SUCCESS needs an approved run AND an open PR
  pod_result  the pod alone (every gate and the review); compare tiers with this one, not with result
  pr_result   opened | failed (the pod gave a branch, no PR came out of it) | none (nothing to open, or not tried)
  model       the model asked for; model_used: what Claude Code reported, "+" between several
  tokens_in   with cache reads and writes; cost_usd: Claude Code's own estimate at API prices, also on a subscription
A file with the header from before pod_result is upgraded on the next append: old rows get empty cells.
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
           "gate_red", "mutation", "hidden", "seconds", "result", "escalated", "reason", "pr",
           "pod_result", "pr_result", "model_used")
FIRST_COLUMNS = COLUMNS[:18]  # the header before pod_result


def clean(value: str) -> str:
    value = " ".join(value.split())
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value


def row(cells: list[str]) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerow(cells)
    return out.getvalue()


def upgrade(text: str) -> str:
    """The rows of a file with FIRST_COLUMNS, under COLUMNS; a row of another width is refused."""
    old = [r for r in csv.reader(io.StringIO(text)) if r][1:]
    if any(len(r) != len(FIRST_COLUMNS) for r in old):
        raise ValueError(f"{REL}: a row does not have {len(FIRST_COLUMNS)} cells")
    return row(list(COLUMNS)) + "".join(row(r + [""] * (len(COLUMNS) - len(r))) for r in old)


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
        if text.split("\n", 1)[0].rstrip("\r") + "\n" == row(list(FIRST_COLUMNS)):
            text = upgrade(text)
            f.truncate(0)
            f.write(text)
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
