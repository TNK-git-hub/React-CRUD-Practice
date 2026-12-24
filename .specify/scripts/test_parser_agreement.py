"""Cross-check: every script that reads spec, tasks or bug files agrees on the same files.

The readers: spec_check.py (CI gate), approval.py (gate hashes), change.py (spec-archive: sync / archive / status),
dispatch.sh (host: what it sends to the pod) and run.sh (pod: what it gates on). Each case below is one place where
they used to read the same file differently (A-G of the shared-parser task); the single rule is that of
spec_parse.py, and a file that breaks it is refused by every reader that sees it, never read two ways.
Fixtures are written here from the templates of .specify/templates/overrides/ and .claude/skills/bug-fix-flow/.
dispatch.sh runs for real in --dry-run, in a copy of the scripts, with a fake kubectl that prints its arguments.
Run: python3 -m unittest discover -s .specify/scripts
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / ".claude/skills/spec-archive/scripts"))
import approval  # noqa: E402
import change  # noqa: E402
import spec_check  # noqa: E402

CHANGE = "004-loan-renewal"
BUG = "20261203-renewal-ignores-limit"
REPRO = "backend/test/public/loan-renewal.test.ts"
SPEC_REL = f"specs/changes/{CHANGE}/spec.md"
TASKS_REL = f"specs/changes/{CHANGE}/tasks.md"
REPORT_REL = f"bugs/{BUG}/report.md"
HAS_BASH = shutil.which("bash") is not None

CAPABILITY = """\
---
kind: capability
domain: "library"
feature: "loans"
code: "LIB"
---

# Feature: library/loans (LIB)

## Overview

Members borrow, renew and return books.

Domain files: [states.md](../states.md) · [rules.md](../rules.md) · [history.md](../history.md)

## Requirements

### LIB-002: List my loans

The system MUST list the active loans of the signed-in member with their due date.

**Permissions:** the signed-in member, own loans only.

**Scenarios:**

- `LIB-002-S1` (happy, P1)
  - **Given** M holds loans 42 and 43
  - **When** M opens "Mes emprunts"
  - **Then** two rows, each with "Échéance"

## Merged changes

| Change | Date | Change in this feature |
| --- | --- | --- |
| _(none yet)_ | | |
"""

HISTORY = """\
# History: library (LIB)

## Removed IDs

| ID | Removed by | Reason |
| --- | --- | --- |
| _(none yet)_ | | |
"""

DOMAIN_MODEL = """\
# Domain model

## Features — domain `library`

| Feature | Scope |
| --- | --- |
| loans | Borrowing, renewing and returning books |
"""

NFR = """\
# Non-functional requirements

## Performance

| ID | Requirement | Number | Source | Verification |
| --- | --- | --- | --- | --- |
| NFR-002 | API answers within the latency budget | 300 ms p95 | docs/requirements/library.md | SC-001 |
"""

CATALOG = """\
# Edge-case catalog

### Scenario types

`happy`, `boundary`, `permission`, `error`

## Dimensions
"""

SPEC = """\
---
kind: delta
change: "004-loan-renewal"
capabilities: ["library/loans"]
primary: "library/loans"
status: approved            # draft | approved | implementing | archived
source: ["docs/requirements/library.md#renewals", "roadmap 004"]
---

# Change 004: Loan renewal

## Overview

<!-- /speckit-specify. No technology here. -->

Members borrow books for 21 days. Today a loan cannot be extended.

## Success Criteria

- **SC-001:** 95% of renewals answer within 300 ms (NFR-002), measured by the API latency test.

## Scope

### In Scope

- Renewing an active loan.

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
| loan of another member | 403 | "Not your loan" |
| already renewed twice | 409 | "Renewal limit reached" |

```json
{ "id": 42, "dueDate": "2026-12-31", "renewals": 1 }
```

**Permissions:** the member who holds the loan; other members get 403.

**Scenarios:**

- `LIB-007-S1` (happy, P1)
  - **Given** member M holds loan 42 due 2026-12-17, renewed 0 times
  - **When** M sends `POST /api/loans/42/renewals`
  - **Then** HTTP 200; `dueDate` is "2026-12-31"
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
| NFR-002 | Applies | Performance | API answers within the latency budget | 300 ms p95 | docs/requirements/library.md | SC-001 |

## Edge Cases & Error Handling

| Situation | Decision | Scenario |
| --- | --- | --- |
| Third renewal | refused with 409 | LIB-007-S2 |
| Another member renews | refused with 403 | LIB-007-S3 |

## Architecture Decisions

### 004-ADR-1: Store the renewal count on the loan

**Decision.** A `renewals` integer column on `loans`, default 0.

## Data Model

No data change beyond 004-ADR-1.

## Clarifications

### Session 2026-12-03

- Q: How many renewals per loan? → A: two (LIB-007-S2)

## Assumptions

- The loans page of LIB-002 is deployed.

## Open Questions

1. **Holds.** May a book with a hold be renewed? Provisional direction: yes. Approved by: PO, 2026-12-03.

## Traceability

| Requirement | Scenarios |
| --- | --- |
| LIB-007 | S1–S3 |
| LIB-002 | S1 |

| NFR | Verified by |
| --- | --- |
| NFR-002 | SC-001 |
"""

PLAN = """\
# Implementation Plan: Loan renewal

## Summary

Add a renewal endpoint and show the renewal count on the loans page.

## Test Strategy

- `pnpm --filter backend test -t=LIB-007-S1`

## Quickstart

1. `pnpm install`
"""

TASKS = """\
# Tasks: Loan renewal

## Format: `- [ ] [ID] [P?] [Story] Description — Scenarios: <ID>, <ID>`

## Phase 1: Setup

- [ ] T001 Add the `renewals` column to `loans` (004-ADR-1) — Scenarios: — — tier: fast (1 file)

## Phase 2: User Story 1 - Renew a loan (Priority: P1)

- [ ] T002 [US1] Implement `POST /api/loans/{id}/renewals` — Scenarios: LIB-007-S1, LIB-007-S2 — tier: fast (1 file)
- [ ] T003 [P] [US1] Deny renewals of another member's loan ("Not your loan") — Scenarios: LIB-007-S3 — tier: fast (1 file)
- [x] T004 [US1] Show "Renouvellements" on the loans page — Scenarios: LIB-002-S1 — tier: fast (1 file)

## Notes

- [P] tasks = different files, no dependencies
"""

INVESTIGATION_TEMPLATE = """\
# Investigation: <YYYYMMDD>-<slug>

## Evidence log

## Root cause

- **Root cause:** <one or two sentences, file:line>

## Root cause gate
"""

REPORT = f"""\
# Bug report: renewal ignores the limit

- **Bug ID:** {BUG}
- **Reported by:** CI run, 2026-12-03
- **Violated scenario:** `LIB-007-S2` in `specs/capabilities/library/loans/spec.md`

## Expected

A third renewal answers HTTP 409 with `message` "Renewal limit reached".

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

## Root cause

- **Root cause:** `canRenew()` allows `renewals > 2` only (`backend/src/loans/renewals.ts:31`)

## Root cause gate

See `bugs/{BUG}/approval.json`.
"""

REPRO_TEST = "it('LIB-007-S2 third renewal is refused', async () => {\n  expect(await renew(42)).toBe(409);\n});\n"
OTHER_TEST = "it('LIB-007-S2 something else', () => {});\n"
FAKE_KUBECTL = '#!/bin/sh\nfor a in "$@"; do printf \'ARG:%s\\n\' "$a"; done\n'


class Repo:
    """A throw-away repo: the fixtures + a copy of the scripts under test (spec / bug harness and dispatch.sh)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        files = {
            "CLAUDE.md": "# test\n\n## Branches\n- Base branch: `harness-base`. Change branches start from it.\n",
            "specs/capabilities/library/loans/spec.md": CAPABILITY,
            "specs/capabilities/library/history.md": HISTORY,
            "specs/_system/domain-model.md": DOMAIN_MODEL,
            "specs/_system/nfr.md": NFR,
            "specs/_system/edge-case-catalog.md": CATALOG,
            SPEC_REL: SPEC,
            f"specs/changes/{CHANGE}/plan.md": PLAN,
            TASKS_REL: TASKS,
            approval.TEMPLATE: INVESTIGATION_TEMPLATE,
            REPORT_REL: REPORT,
            f"bugs/{BUG}/investigation.md": INVESTIGATION,
            REPRO: REPRO_TEST,
            "backend/test/public/other.test.ts": OTHER_TEST,
            "bin/kubectl": FAKE_KUBECTL,
        }
        for rel, text in files.items():
            self.write(rel, text)
        (root / "bin/kubectl").chmod(0o755)
        shutil.copy(REPO / ".claude/harness.json", root / ".claude/harness.json")
        (root / "harness").mkdir()
        shutil.copy(REPO / "harness/tiers.yaml", root / "harness/tiers.yaml")
        (root / ".specify/scripts").mkdir(parents=True, exist_ok=True)
        for py in HERE.glob("*.py"):
            if not py.name.startswith("test_"):
                shutil.copy(py, root / ".specify/scripts" / py.name)
        (root / "k8s/agents").mkdir(parents=True, exist_ok=True)
        for name in ("dispatch.sh", "job-template.yaml"):
            shutil.copy(REPO / "k8s/agents" / name, root / "k8s/agents" / name)
        self.approve()

    def write(self, rel: str, text: str) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def read(self, rel: str) -> str:
        return (self.root / rel).read_text(encoding="utf-8")

    def edit(self, rel: str, old: str, new: str) -> None:
        text = self.read(rel)
        assert old in text, f"{old!r} not in {rel}"
        self.write(rel, text.replace(old, new, 1))
        self.approve()

    def approve(self) -> None:
        """What the user's `approval.py approve` would record for the files as they are now (gates that compute)."""
        for folder, gates in ((self.root / "specs/changes" / CHANGE, ("spec", "plan")),
                              (self.root / "bugs" / BUG, ("root-cause",))):
            data = {}
            for gate in gates:
                try:
                    data[gate] = {"sha256": approval.digest(approval.materials(self.root, folder, gate))}
                except approval.ApprovalError:
                    pass
            (folder / approval.APPROVAL_FILE).write_text(json.dumps(data), encoding="utf-8")

    def spec_check(self) -> list[str]:
        out = io.StringIO()
        with redirect_stdout(out):
            return spec_check.run(self.root, CHANGE, "spec")

    def change_py(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = change.main(["--root", str(self.root), *args])
        return code, out.getvalue(), err.getvalue()

    def delta_ops_spec_check(self) -> list[tuple[str, str]]:
        ch = spec_check.ChangeSpec(self.root, self.root / SPEC_REL)
        spec_check.check_change(ch, set(), None)
        return [(op["op"], op["id"]) for op in ch.ops]

    def delta_ops_change_py(self) -> list[tuple[str, str]] | str:
        try:
            delta = change.parse_delta(self.root / SPEC_REL, CHANGE)
        except change.ChangeError as e:
            return f"refused: {e}"
        return [(op.op, op.req_id) for ops in delta.ops.values() for op in ops]

    def dispatch(self, *args: str) -> tuple[bool, dict[str, str], str]:
        """(accepted, ConfigMap literals, output) of `dispatch.sh agree - --title t <args> --dry-run`."""
        env = dict(os.environ, PATH=f"{self.root / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}")
        proc = subprocess.run(["bash", str(self.root / "k8s/agents/dispatch.sh"), "agree", "-", "--title", "t",
                               *args, "--dry-run"], cwd=self.root, env=env, capture_output=True, text=True,
                              timeout=120)
        out = proc.stdout + proc.stderr
        literals: dict[str, str] = {}
        current = None
        for line in proc.stdout.split("\n"):
            if line.startswith("ARG:"):
                current = None
                arg = line[4:]
                if arg.startswith("--from-literal="):
                    key, _, value = arg[len("--from-literal="):].partition("=")
                    literals[key] = value
                    current = key
            elif current is not None and not line.startswith("RESULT:") and not line.startswith("#"):
                literals[current] += "\n" + line
        accepted = proc.returncode == 0 and "RESULT: DRY-RUN" in out
        return accepted, literals, out


class ParserAgreementTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Repo(Path(self._tmp.name))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def assert_refused_by_spec_check(self, word: str) -> None:
        errors = self.repo.spec_check()
        self.assertTrue(any(word in e for e in errors), f"spec_check did not refuse ({word!r}): {errors}")

    def assert_refused_by_dispatch(self, *args: str) -> None:
        accepted, literals, out = self.repo.dispatch(*args)
        self.assertFalse(accepted, f"dispatch.sh accepted the file and sent {literals}")

    # ---- the clean fixtures: every reader accepts them and reads the same thing -------------------------

    def test_clean_fixtures_every_reader_agrees(self) -> None:
        self.assertEqual(self.repo.spec_check(), [])
        ops = [("ADDED", "LIB-007"), ("MODIFIED", "LIB-002")]
        self.assertEqual(self.repo.delta_ops_spec_check(), ops)
        self.assertEqual(self.repo.delta_ops_change_py(), ops)
        code, _, err = self.repo.change_py("sync", "--change", CHANGE, "--dry-run")
        self.assertEqual(code, 0, err)
        code, out, err = self.repo.change_py("status", "--change", CHANGE)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["open_tasks"], [
            "- [ ] T001 Add the `renewals` column to `loans` (004-ADR-1) — Scenarios: — — tier: fast (1 file)",
            "- [ ] T002 [US1] Implement `POST /api/loans/{id}/renewals` — Scenarios: LIB-007-S1, LIB-007-S2 — tier: fast (1 file)",
            "- [ ] T003 [P] [US1] Deny renewals of another member's loan (\"Not your loan\") — Scenarios: LIB-007-S3 — tier: fast (1 file)",
        ])

    @unittest.skipUnless(HAS_BASH, "bash not found")
    def test_clean_bug_report_dispatch_sends_what_approval_hashed(self) -> None:
        accepted, literals, out = self.repo.dispatch("--bug", BUG)
        self.assertTrue(accepted, out)
        self.assertEqual(literals["repro.txt"], REPRO)
        self.assertEqual(literals["scenario.txt"], "LIB-007-S2")

    # ---- A: the reproduction test the user approved is the one the pod runs ------------------------------

    @unittest.skipUnless(HAS_BASH, "bash not found")
    def test_A_dispatch_never_sends_another_reproduction_test_than_the_approved_one(self) -> None:
        self.repo.edit(REPORT_REL, f"- Path: `{REPRO}`\n",
                       f"  - Path: `{REPRO}`\n- Path: `backend/test/public/other.test.ts`\n")
        hashed = approval.repro_test_path(self.repo.root, self.repo.read(REPORT_REL))
        accepted, literals, out = self.repo.dispatch("--bug", BUG)
        if accepted:
            self.assertEqual(literals.get("repro.txt"), hashed, "approval hashed one test, dispatch sent another")

    # ---- B: comments and code fences hide the same lines for spec_check and change.py --------------------

    def test_B1_inline_comment_on_a_requirement_heading(self) -> None:
        self.repo.edit(SPEC_REL, "#### MODIFIED LIB-002: List my loans\n",
                       "#### MODIFIED LIB-002: List my loans <!-- renewal count added -->\n")
        self.assertEqual(self.repo.delta_ops_spec_check(), [("ADDED", "LIB-007"), ("MODIFIED", "LIB-002")])
        self.assertEqual(self.repo.delta_ops_change_py(), self.repo.delta_ops_spec_check())

    def test_B2_lone_fence_line_inside_a_comment(self) -> None:
        self.repo.edit(SPEC_REL, "### library/loans\n", "### library/loans\n\n<!--\n```\n-->\n")
        self.assertEqual(self.repo.delta_ops_spec_check(), [("ADDED", "LIB-007"), ("MODIFIED", "LIB-002")])
        self.assertEqual(self.repo.delta_ops_change_py(), self.repo.delta_ops_spec_check())

    # ---- C: one frontmatter rule (approval's), one status line -------------------------------------------

    def test_C_two_status_lines_are_refused(self) -> None:
        self.repo.edit(SPEC_REL, "status: approved            # draft | approved | implementing | archived\n",
                       "status: approved\nstatus: draft\n")
        self.assert_refused_by_spec_check("status")
        code, _, err = self.repo.change_py("sync", "--change", CHANGE, "--dry-run")
        self.assertEqual(code, 1, "change.py read one of the two status lines")
        self.assertIn("status", err)

    def test_C2_archive_sets_the_status_inside_the_frontmatter_only(self) -> None:
        self.repo.edit(SPEC_REL, "status: approved            # draft | approved | implementing | archived\n",
                       "status:\n")
        code, _, err = self.repo.change_py("sync", "--change", CHANGE)
        self.assertEqual(code, 0, err)
        code, _, err = self.repo.change_py("archive", "--change", CHANGE)
        self.assertEqual(code, 0, err)
        archived = self.repo.read(f"specs/archive/{CHANGE}/spec.md").split("\n")
        self.assertEqual(archived[5:7], ["status: archived",
                                         'source: ["docs/requirements/library.md#renewals", "roadmap 004"]'])

    def test_C3_frontmatter_closed_by_dashes_and_a_blank_is_refused(self) -> None:
        self.repo.edit(SPEC_REL, '"roadmap 004"]\n---\n', '"roadmap 004"]\n--- \n')
        self.assert_refused_by_spec_check("frontmatter")
        code, _, _ = self.repo.change_py("sync", "--change", CHANGE, "--dry-run")
        self.assertEqual(code, 1, "change.py read a frontmatter approval.py does not see")

    # ---- D-F: one task-line rule; what the pod gates on comes from it ------------------------------------

    @unittest.skipUnless(HAS_BASH, "bash not found")
    def test_D_task_lines_in_a_comment_or_a_code_fence_are_refused(self) -> None:
        self.repo.edit(TASKS_REL, "## Phase 1: Setup\n",
                       "<!--\n- [ ] T900 sample task — Scenarios: LIB-999-S1\n-->\n\n"
                       "```text\n- [ ] T901 x — Scenarios: LIB-998-S1\n```\n\n## Phase 1: Setup\n")
        self.assert_refused_by_spec_check("tasks.md")
        self.assert_refused_by_dispatch("--change", CHANGE)
        self.assert_refused_by_dispatch("--change", CHANGE, "--tasks", "T900")

    @unittest.skipUnless(HAS_BASH, "bash not found")
    def test_E_scenario_id_look_alike_on_a_task_line_is_refused(self) -> None:
        self.repo.edit(TASKS_REL, "Scenarios: LIB-007-S3 —", "Scenarios: XLIBRARY-007-S3 —")
        self.assert_refused_by_spec_check("tasks.md")
        self.assert_refused_by_dispatch("--change", CHANGE, "--tasks", "T003")

    @unittest.skipUnless(HAS_BASH, "bash not found")
    def test_F_checkbox_line_that_is_not_a_task_line_is_refused(self) -> None:
        self.repo.edit(TASKS_REL, "## Notes\n", "* [ ] T005 Update the help page — Scenarios: LIB-007-S1\n\n## Notes\n")
        self.assert_refused_by_spec_check("tasks.md")
        self.assert_refused_by_dispatch("--change", CHANGE)

    @unittest.skipUnless(HAS_BASH, "bash not found")
    def test_DE_the_pod_gates_exactly_the_scenarios_dispatch_read(self) -> None:
        accepted, literals, out = self.repo.dispatch("--change", CHANGE, "--tasks", "T002,T004")
        self.assertTrue(accepted, out)
        self.assertEqual(literals.get("scenarios.txt"), "LIB-002-S1 LIB-007-S1 LIB-007-S2")
        run_sh = (REPO / "k8s/agents/run.sh").read_text(encoding="utf-8")
        self.assertTrue("/task/scenarios.txt" in run_sh, "run.sh does not read the scenarios dispatch.sh sent")
        self.assertFalse("tasks.md\" ||" in run_sh, "run.sh still greps tasks.md itself")
        self.assertFalse("Violated scenario:\\*\\*" in run_sh, "run.sh still parses report.md itself")

    # ---- G: section headings at column 0 for every reader ------------------------------------------------

    def test_G_indented_section_heading_is_not_a_section_for_anyone(self) -> None:
        self.repo.edit(SPEC_REL, "\n## Requirements\n", "\n  ## Requirements\n")
        self.assert_refused_by_spec_check("Requirements")
        self.assertTrue(str(self.repo.delta_ops_change_py()).startswith("refused"),
                        "change.py found a '## Requirements' section spec_check does not see")


if __name__ == "__main__":
    unittest.main()
