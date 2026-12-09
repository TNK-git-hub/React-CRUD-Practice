"""Golden digests of approval.py: the sha256 each gate records must never change for the same files.

An approval.json written by `approval.py approve` stores the digest of what the user approved. If a refactor changed
how a gate reads or normalizes its files (line endings, frontmatter, headings, code fences, comments, the reproduction
test path), every existing approval would turn into "changed since approval". These digests were computed once on
approval.py as it was before the shared spec parser (spec_parse.py) existed; they are literals on purpose.
Every fixture is self-contained (written here, from the templates of .specify/templates/overrides/ and
.claude/skills/bug-fix-flow/templates/), so nothing outside this file can move a digest.
Run: python3 -m unittest discover -s .specify/scripts
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import approval  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
CHANGE = "004-loan-renewal"
BUG = "20261203-renewal-ignores-limit"
REPRO = "backend/test/public/loan-renewal.test.ts"

SPEC = """\
---
kind: delta
change: "004-loan-renewal"
capabilities: ["library/loans"]   # every feature the change touches, incl. the From of a MOVED
primary: "library/loans"
status: draft            # draft | approved | implementing | archived
source: ["docs/requirements/library.md#renewals", "roadmap 004"]
---

<!--
INSTRUCTIONS FOR THE AGENT (delete this block once filled in)

Parsed by scripts: "## Requirements" -> "### <domain>/<feature>" -> "#### ADDED <CODE>-<NNN>: <name>".
-->

# Change 004: Loan renewal

## Overview

<!-- /speckit-specify. No technology here. -->

### Context

Members borrow books for 21 days. Today a loan cannot be extended; members return and borrow again.

### Goals

- **Renew online:** a member extends an active loan from the loans page.

## Success Criteria

- **SC-001:** 95% of renewals answer within 300 ms (NFR-002), measured by the API latency test.

## Scope

### In Scope

- Renewing an active loan once per loan period.

### Out of Scope

- Fines for late returns (docs/requirements/library.md#fines).

## Requirements

<!--
Scenario format: one bullet per scenario, nested **Given** / **When** / **Then**.
-->

### library/loans

#### ADDED LIB-007: Renew a loan

The system MUST extend the due date of an active loan by 14 days when its member renews it.

**API.** `POST /api/loans/{id}/renewals`

| Check (in order) | Status | `message` |
| --- | --- | --- |
| loan not found | 404 | "Loan not found" |
| loan of another member | 403 | "Not your loan" |
| already renewed twice | 409 | "Renewal limit reached" |

```json
{ "id": 42, "dueDate": "2026-12-31", "renewals": 1 }
```

**Permissions:** the member who holds the loan; librarians may renew any loan; other members get 403.

**Scenarios:**

- `LIB-007-S1` (happy, P1)
  - **Given** member M holds loan 42 due 2026-12-17, renewed 0 times
  - **When** M sends `POST /api/loans/42/renewals`
  - **Then** HTTP 200; `dueDate` is "2026-12-31"; `renewals` is 1
- `LIB-007-S2` (boundary, P1)
  - **Given** loan 42 renewed 2 times
  - **When** M renews it
  - **Then** HTTP 409; `message` is "Renewal limit reached"
  - → Recovery: M returns the book; the loan is unchanged
- `LIB-007-S3` (permission, P2)
  - **Given** member N does not hold loan 42
  - **When** N renews it
  - **Then** HTTP 403; `message` is "Not your loan"
  - → Recovery: none needed; no data changes

#### MODIFIED LIB-002: List my loans

The system MUST list the active loans of the signed-in member with their due date and renewal count.

**Permissions:** the signed-in member, own loans only.

**Scenarios:**

- `LIB-002-S1` (happy, P1)
  - **Given** M holds loans 42 and 43
  - **When** M opens "Mes emprunts"
  - **Then** two rows, each with "Échéance" and "Renouvellements"

## Non-Functional Requirements

| ID | Change | Category | Requirement | Number | Source | Verification |
| --- | --- | --- | --- | --- | --- | --- |
| NFR-002 | Applies | Performance | API answers within the latency budget | 300 ms p95 | nfr.md | SC-001 |

## Edge Cases & Error Handling

| Situation | Decision | Scenario |
| --- | --- | --- |
| Third renewal | refused with 409 | LIB-007-S2 |
| Another member renews | refused with 403 | LIB-007-S3 |

## Architecture Decisions

<!-- /speckit-plan. One ADR per decision a reviewer must approve.

### [NNN]-ADR-1: [Decision title]
-->

_(Architecture Decisions: filled by /speckit-plan)_

## Data Model

<!-- /speckit-plan. Only when the change alters stored data. -->

_(Data Model: filled by /speckit-plan)_

## Clarifications

### Session 2026-12-03

- Q: How many renewals per loan? → A: two (LIB-007-S2)

## Assumptions

- The loans page of LIB-002 is deployed.

## Open Questions

1. **Holds.** May a book with a hold be renewed? Provisional direction: yes. Approved by: PO, 2026-12-03.
   Does not block this change.

## Traceability

| Requirement | Scenarios |
| --- | --- |
| LIB-007 | S1–S3 |
| LIB-002 | S1 |

| NFR | Verified by |
| --- | --- |
| NFR-002 | SC-001 |
"""

ADRS = """\
### 004-ADR-1: Store the renewal count on the loan

**Status:** Accepted.

**Decision.** A `renewals` integer column on `loans`, default 0.
"""

PLAN = """\
# Implementation Plan: Loan renewal

**Branch**: `004-loan-renewal` | **Spec**: specs/changes/004-loan-renewal/spec.md

## Summary

Add a renewal endpoint and show the renewal count on the loans page.

## Technical Context

**Storage**: PostgreSQL, table `loans`

## Constitution Check

- Principle II: authorization in the backend (LIB-007-S3). PASS

## Project Structure

### Source Code (repository root)

```text
backend/src/loans/renewals.ts
frontend/src/loans/LoansPage.tsx
```

## Test Strategy

### Runner and commands

- `pnpm --filter backend test -t=LIB-007-S1`

### Naming

- Every test name starts with its scenario ID.

## Quickstart

1. `pnpm install`
2. `pnpm --filter backend test`
"""

TASKS = """\
---
description: "Task list for 004-loan-renewal"
---

# Tasks: Loan renewal

**Input**: specs/changes/004-loan-renewal/ (spec.md, plan.md)

## Format: `- [ ] [ID] [P?] [Story] Description — Scenarios: <ID>, <ID>`

## Phase 1: Setup

- [ ] T001 Add the `renewals` column to `loans` (004-ADR-1) — Scenarios: —

## Phase 2: User Story 1 - Renew a loan (Priority: P1)

- [ ] T002 [US1] Implement `POST /api/loans/{id}/renewals` in backend/src/loans/renewals.ts — Scenarios: LIB-007-S1, LIB-007-S2
- [ ] T003 [P] [US1] Deny renewals of another member's loan ("Not your loan") — Scenarios: LIB-007-S3
- [x] T004 [US1] Show "Renouvellements" on the loans page — Scenarios: LIB-002-S1

## Scenario Coverage

| Scenario | Priority | Tasks |
| --- | --- | --- |
| `LIB-007-S1` | P1 | T002 |
| `LIB-007-S2` | P1 | T002 |
| `LIB-007-S3` | P2 | T003 |
| `LIB-002-S1` | P1 | T004 |
"""

INVESTIGATION_TEMPLATE = """\
# Investigation: <YYYYMMDD>-<slug>

## Evidence log

## Call chain

## Hypotheses (ranked)

### H1: <X is the root cause because Y>

## Root cause

- **Root cause:** <one or two sentences, file:line>

## Root cause gate

## Stopped after 3 failed attempts
"""

REPORT = f"""\
# Bug report: renewal ignores the limit

- **Bug ID:** {BUG}
- **Reported by:** CI run, 2026-12-03
- **Violated scenario:** `LIB-007-S2` in `specs/capabilities/library/loans/spec.md`

## Expected

A third renewal answers HTTP 409 with `message` "Renewal limit reached".

## Actual

HTTP 200; `renewals` becomes 3.

## Steps to reproduce

1. Renew loan 42 three times.

## Error / log

```
expected 409, received 200
```

## Reproduction test

<!-- Written in step c, before the investigation. The root-cause approval hashes this file too. -->
- Path: `{REPRO}`
- Name: `LIB-007-S2 third renewal is refused`

## Open questions

- none
"""

INVESTIGATION = f"""\
# Investigation: {BUG}

## Evidence log

| # | Command / source | What it showed |
| --- | --- | --- |
| 1 | `pnpm --filter backend test -t=LIB-007-S2` | fails: 200 instead of 409 |

## Call chain

`POST /api/loans/:id/renewals` → `renewLoan()` → `canRenew()`

## Hypotheses (ranked)

### H1: `canRenew()` compares with `>` instead of `>=`

- **Status:** confirmed

## Root cause

- **Root cause:** `canRenew()` allows `renewals > 2` only (`backend/src/loans/renewals.ts:31`)
- **Fix direction:** compare with `>= 2` in `canRenew()`
- **Impact:** LIB-007-S2
- **Same pattern elsewhere:** none found

```bash
## not a heading: a line in a code block
```

## Root cause gate

<!-- Not written by hand. -->
See `bugs/{BUG}/approval.json` (gate `root-cause`).

## Stopped after 3 failed attempts

- Attempts: none yet
"""

REPRO_TEST = "it('LIB-007-S2 third renewal is refused', async () => {\n  expect(await renew(42)).toBe(409);\n});\n"


def crlf(text: str) -> str:
    return text.replace("\n", "\r\n")


def lone_cr(text: str) -> str:
    return text.replace("\n", "\r")


def change_case(spec: str, plan: str = PLAN, tasks: str = TASKS) -> dict[str, str]:
    return {f"specs/changes/{CHANGE}/spec.md": spec, f"specs/changes/{CHANGE}/plan.md": plan,
            f"specs/changes/{CHANGE}/tasks.md": tasks}


def bug_case(report: str = REPORT, investigation: str = INVESTIGATION, repro: str = REPRO_TEST,
             repro_path: str = REPRO) -> dict[str, str]:
    return {f"bugs/{BUG}/report.md": report, f"bugs/{BUG}/investigation.md": investigation, repro_path: repro}


# name -> (files, {gate: sha256}). Files are written byte for byte (no newline translation).
CASES: dict[str, tuple[dict[str, str], dict[str, str]]] = {
    "change: as written from the templates": (change_case(SPEC), {
        "spec": "270f6e1dd856073788152fa9ec0dfc8fa0d343e1e2e564924f0134c039cbca33",
        "plan": "817145222904d1917d39f1f265a4b74b71ad7ac729adc24fb95a19c3bc176e82",
    }),
    "change: planner filled ADRs and Data Model, status approved": (change_case(
        SPEC.replace("_(Architecture Decisions: filled by /speckit-plan)_", ADRS)
            .replace("_(Data Model: filled by /speckit-plan)_", "No data change beyond 004-ADR-1.")
            .replace("status: draft            # draft", "status: approved            # draft")), {
        "spec": "270f6e1dd856073788152fa9ec0dfc8fa0d343e1e2e564924f0134c039cbca33",
        "plan": "8bca9a2de9ef30a07776f77b4d7361cb65b6e2d043a8a055ceb1dea07aca6893",
    }),
    "change: CRLF line endings": (change_case(crlf(SPEC), crlf(PLAN), crlf(TASKS)), {
        "spec": "270f6e1dd856073788152fa9ec0dfc8fa0d343e1e2e564924f0134c039cbca33",
        "plan": "817145222904d1917d39f1f265a4b74b71ad7ac729adc24fb95a19c3bc176e82",
    }),
    "change: lone CR line endings": (change_case(lone_cr(SPEC), lone_cr(PLAN), lone_cr(TASKS)), {
        "spec": "270f6e1dd856073788152fa9ec0dfc8fa0d343e1e2e564924f0134c039cbca33",
        "plan": "817145222904d1917d39f1f265a4b74b71ad7ac729adc24fb95a19c3bc176e82",
    }),
    "change: UTF-8 byte order mark": (change_case("﻿" + SPEC, "﻿" + PLAN, TASKS), {
        "spec": "8e9985cbecf33533a4ad58ed77771f16d48edec8b537e61178a4c8e6eb179589",
        "plan": "bb25cf7aef9244c78a97ef04e006e68926bb27355adbe955b3d6588a2123c202",
    }),
    "change: trailing blanks on the gate headings": (change_case(
        SPEC.replace("## Architecture Decisions\n", "## Architecture Decisions   \n")
            .replace("## Clarifications\n", "## Clarifications\t\n")), {
        "spec": "ba9b17c7d3d65e5bc691a2918348d047c239be171de120e997a92bc98daa0b7c",
        "plan": "c7168e4f5905cfcabd06abc0fe1b388da8c01c9e22eb774dd70f96735a756718",
    }),
    "change: gate heading in a comment and a code fence before the real ones": (change_case(
        SPEC.replace("## Overview\n", "<!--\n## Architecture Decisions\n-->\n\n```text\n## Clarifications\n```\n\n"
                                      "## Overview\n", 1)), {
        "spec": "69623cfef1c4553243bac8d6d5d4bdf38c884e803acd303fa463ba49e7ac2c7a",
        "plan": "16f01e35ef02a6e7d28053af089a99e0af840384b55b8c59b3d172b23f39ed89",
    }),
    "change: two status lines": (change_case(
        SPEC.replace("status: draft            # draft | approved | implementing | archived\n",
                     "status: approved\nstatus: draft\n")), {
        "spec": "270f6e1dd856073788152fa9ec0dfc8fa0d343e1e2e564924f0134c039cbca33",
        "plan": "817145222904d1917d39f1f265a4b74b71ad7ac729adc24fb95a19c3bc176e82",
    }),
    "change: status quoted, with a comment": (change_case(
        SPEC.replace("status: draft            # draft", 'status: "approved"   # draft')), {
        "spec": "270f6e1dd856073788152fa9ec0dfc8fa0d343e1e2e564924f0134c039cbca33",
        "plan": "817145222904d1917d39f1f265a4b74b71ad7ac729adc24fb95a19c3bc176e82",
    }),
    "change: frontmatter closed by '--- ' (trailing blank)": (change_case(
        SPEC.replace('"roadmap 004"]\n---\n', '"roadmap 004"]\n--- \n', 1)), {
        "spec": "be1ab0cba6735ea269299301b3dcd340ad8cf7d9d8d9050adb848fe9e7ccc129",
        "plan": "e295e266488558497f47128e8e74829d652740affe5891385a3cf04f90bdb3a5",
    }),
    "change: status line outside the frontmatter": (change_case(
        SPEC.replace("## Assumptions\n", "## Assumptions\n\nstatus: draft\n", 1)), {
        "spec": "ff20ca12ffde933cd53e7da11fb2d26ba1e94b8c3cadf5b19df97db980b7994a",
        "plan": "9dea6663da3af0f42cf2eb52476af4400189bafe907d26b4725ec7eda657e17b",
    }),
    "change: task lines in a comment and a code fence, '*' bullets": (change_case(SPEC, tasks=TASKS.replace(
        "## Phase 1: Setup\n",
        "<!--\n- [ ] T900 sample task — Scenarios: ZZ-999-S1\n-->\n\n```text\n- [ ] T901 x — Scenarios: ZZ-998-S1\n"
        "```\n\n* [ ] T902 star bullet — Scenarios: XLIBRARY-007-S1\n\n## Phase 1: Setup\n")), {
        "spec": "270f6e1dd856073788152fa9ec0dfc8fa0d343e1e2e564924f0134c039cbca33",
        "plan": "cfe440e6f6bc1c94ea30dd611c5c66d04742d053faaacd845d28acf6a0ccc230",
    }),
    "bug: as written from the templates": (bug_case(), {
        "root-cause": "5a9d9a7d2bb5ebb9e92ee6d1b73d529ec213a61f222b57de93691b155656c370",
    }),
    "bug: CRLF line endings": (bug_case(crlf(REPORT), crlf(INVESTIGATION), crlf(REPRO_TEST)), {
        "root-cause": "5a9d9a7d2bb5ebb9e92ee6d1b73d529ec213a61f222b57de93691b155656c370",
    }),
    "bug: indented Path line before a column-0 one": (bug_case(REPORT.replace(
        f"- Path: `{REPRO}`\n", f"  - Path: `{REPRO}`\n- Path: `backend/test/public/other.test.ts`\n")), {
        "root-cause": "125dd52fc75b4c633f40b2ae05cf03ce5107db4e12aa4cb609df7f6d449b6fd0",
    }),
    "bug: Root cause heading in a comment and a code fence before the real one": (bug_case(
        investigation=INVESTIGATION.replace(
            "## Call chain\n", "<!--\n## Root cause\n-->\n\n```md\n## Root cause\n```\n\n## Call chain\n", 1)), {
        "root-cause": "f4bc2aa704e6b900e8d343cdf897b38722d8b03c28ef119a40692b2dec71808f",
    }),
    "bug: Reproduction test section at level 3, Root cause ends at a level-1 heading": (bug_case(
        REPORT.replace("## Reproduction test\n", "### Reproduction test\n"),
        INVESTIGATION.replace("## Root cause gate\n", "# Appendix\n\n## Root cause gate\n")), {
        "root-cause": "c5f593a8664ba025bd25f37f20151c6194480b9ea79984c7236dbf8890f8b637",
    }),
    "bug: violated scenario line with a look-alike ID": (bug_case(REPORT.replace(
        "`LIB-007-S2` in", "`XLIBRARY-007-S2` (typo) then `LIB-007-S2` in")), {
        "root-cause": "bc79dcfe3d9c3a6448041dcd55f87385507b0e566337ae1b2e2718a85631e110",
    }),
}


class GoldenDigestTest(unittest.TestCase):
    """Each case: the digest approve would record equals the literal, and verify accepts an approval.json holding it."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        tpl = self.root / approval.TEMPLATE
        tpl.parent.mkdir(parents=True)
        tpl.write_bytes(INVESTIGATION_TEMPLATE.encode("utf-8"))
        # the agent areas (the reproduction test must be in a public test area): the repo's own config
        shutil.copy(REPO / ".claude/harness.json", self.root / ".claude/harness.json")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def materialize(self, files: dict[str, str]) -> None:
        for rel, text in files.items():
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(text.encode("utf-8"))

    def test_every_gate_digest_is_unchanged(self) -> None:
        for name, (files, gates) in CASES.items():
            for gate, expected in gates.items():
                with self.subTest(case=name, gate=gate):
                    self.setUp()
                    try:
                        self.materialize(files)
                        folder = self.root / ("bugs" if gate == "root-cause" else "specs/changes") / (
                            BUG if gate == "root-cause" else CHANGE)
                        self.assertEqual(approval.digest(approval.materials(self.root, folder, gate)), expected)
                        (folder / approval.APPROVAL_FILE).write_text(
                            json.dumps({gate: {"sha256": expected}}), encoding="utf-8")
                        code, reason, _ = approval.check_gate(self.root, folder, gate)
                        self.assertEqual(code, approval.OK, reason)
                    finally:
                        self.tearDown()

    def test_the_hashed_reproduction_test_is_the_first_path_line(self) -> None:
        """Case A of the parser agreement: the gate hashes the first '- Path:' line of the section, indented or not."""
        self.materialize(CASES["bug: indented Path line before a column-0 one"][0])
        self.write_other()
        labels = [label for label, _ in approval.materials(self.root, self.root / "bugs" / BUG, "root-cause")]
        self.assertEqual(labels[-1], REPRO)

    def write_other(self) -> None:
        p = self.root / "backend/test/public/other.test.ts"
        p.write_bytes(b"it('LIB-007-S2 other', () => {});\n")

    def test_the_status_line_and_the_planner_sections_are_not_in_the_spec_gate(self) -> None:
        draft = CASES["change: as written from the templates"][1]["spec"]
        filled = CASES["change: planner filled ADRs and Data Model, status approved"][1]["spec"]
        self.assertEqual(draft, filled)
        self.assertEqual(draft, CASES["change: CRLF line endings"][1]["spec"])


if __name__ == "__main__":
    unittest.main()
