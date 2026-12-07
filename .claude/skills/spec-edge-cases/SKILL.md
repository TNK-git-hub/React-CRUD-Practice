---
name: spec-edge-cases
description: Adds edge-case scenarios with IDs (Given/When/Then, P1–P3, recovery path) to every requirement of the current change by walking each dimension of specs/_system/edge-case-catalog.md against states.md and rules.md; writes them into the change's spec.md (nested scenario format, a row per scenario in the Edge Cases & Error Handling table, Traceability; every "_(unassigned)_" row becomes a scenario) and the coverage table checklists/edge-cases.md. Run after /speckit-clarify, before the user approves the spec.
argument-hint: "[change folder, default from .specify/feature.json]"
license: Apache-2.0
metadata:
  derived-from: "pm-skills deliver-edge-cases 2.1.1 (Apache-2.0) — see NOTICE.md"
---
<!-- Derived from PM-Skills deliver-edge-cases | https://github.com/product-on-purpose/pm-skills | Apache 2.0 | modified, see NOTICE.md -->

# spec-edge-cases

The happy path is usually well specified; real bugs tend to live in the edge cases. This skill walks
**systematically** through every requirement of the current change, dimension by dimension of the shared
catalog, and adds scenarios with IDs to the spec so later tests carry exactly those IDs. You do NOT write
code, do NOT edit `specs/capabilities/` or `specs/_system/`, do NOT create any file other than the two in Output.

## Input

```text
$ARGUMENTS
```

1. Change folder = the argument above if given; otherwise read `feature_directory` in `.specify/feature.json`.
   Folder not inside `specs/changes/`, or without `spec.md` → **STOP**, tell the user to run
   `/speckit-specify` first.
   **Precondition:** no `[NEEDS CLARIFICATION` marker is left in the change's `spec.md` (outside HTML comments).
   Any left → **STOP**: list them with their line and tell the user to run `/speckit-clarify` first (main
   session). Edge cases are only added to a spec whose open questions are settled.
2. The change's `spec.md` (format: `.specify/templates/overrides/spec-template.md`, worked example
   `docs/examples/` _(none yet: fill in when bootstrapping a new system)_): frontmatter `kind: delta` (missing → STOP), `capabilities`, every
   requirement marked `ADDED` / `MODIFIED` (skip `REMOVED`, `RENAMED`, `MOVED`), the table under
   `## Edge Cases & Error Handling` (rows whose Scenario is `_(unassigned)_` are waiting for you), `## Traceability`.
3. `specs/_system/edge-case-catalog.md`: dimensions 1–13, priorities, scenario types, coverage table template.
4. By declared feature: `capabilities` lists features as `<domain>/<feature>`. For each one read
   `specs/capabilities/<domain>/<feature>/spec.md` (absent for a new feature), and for each of their domains the
   shared `specs/capabilities/<domain>/states.md` and `rules.md` (file missing → note it, and use N/A for the
   dimensions that need it, with the reason "no states.md yet"). Never read the spec.md of an undeclared feature.
5. `specs/_system/nfr.md` (permission matrix, deletion policy) and `glossary.md` if present.

## Method

Work **one requirement at a time**; within each requirement go through **each dimension** in catalog order.
The seven analysis steps of the upstream skill map onto the dimensions like this:

| Upstream step | Catalog dimension |
| --- | --- |
| 1. Define the feature scope | read the requirement, Permissions, happy scenarios |
| 2. Walk through input validation | 1. Input, 3. Missing and empty |
| 3. Explore boundary conditions | 2. Numbers and boundaries, 4. Collections, 8. Time, 10. Resource limits |
| 4. Map error states | 5. State, 6. Permissions, 9. External dependencies, 11. Data and deletion |
| 5. Consider concurrency | 7. Concurrency and ordering |
| 6. Define recovery paths | 12. Error messages and recovery (mandatory in every error scenario) |
| 7. Prioritise by likelihood × impact | P1–P3 per the catalog's priority table |

### Rules per dimension

- Each requirement × dimension pair (1–11 and 13) yields **one of two**: one or more new scenarios, or
  `N/A — <one-line reason>` for that requirement. Never empty; every N/A has a concrete reason.
- Dimension 5: each `✗` cell in `states.md` the requirement can reach needs at least one scenario;
  each `= (no-op)` cell needs an idempotency scenario.
- Dimension 6: denied scenarios say explicitly "calls the backend directly" (constitution, Principle II);
  check against the permission matrix in `nfr.md`.
- Dimension 11: check the deletion policy table in `nfr.md`; a cell still `[NEEDS CLARIFICATION]` → still write
  the scenario, with the affected result written as `[NEEDS CLARIFICATION: deletion policy in nfr.md]`.
- Dimension 13: each rule in `rules.md` that the requirement touches → at least one scenario; decision table →
  **one scenario per table row**. Plus the questions in section 13 of the catalog.
- Every row of the `## Edge Cases & Error Handling` table whose Scenario is `_(unassigned)_` must become a scenario
  of the right requirement (then write its ID in the Scenario cell), or get `[NEEDS CLARIFICATION: which requirement?]`
  in the Scenario cell. No `_(unassigned)_` may be left.
- An existing scenario with the same meaning as one you would add → do not add it; put the old ID in the coverage table.

### Never invent

Numbers, limits, permissions and the deletion policy come **only** from the spec, `specs/_system/*` or `capabilities/*`.
Missing → write the scenario with `[NEEDS CLARIFICATION: <question>]` where the number / permission is needed; never pick a number.
Messages shown to users are quoted verbatim from the spec or its sources; a message that is not there →
`[NEEDS CLARIFICATION: exact text of the message]`, never a proposed wording.

## Output

### 1. Scenarios in the change's `spec.md`

Append to the `**Scenarios:**` list of the right requirement, right after its last existing scenario, in the nested
format of the template:

```markdown
- `<CODE>-<NNN>-S<n>` (<type>, <P1|P2|P3>)
  - **Given** <initial state>
  - **When** <UI steps, or the exact request>
  - **Then** <exact observable result: status, header, body field, verbatim message, counts, URL>
  - → Recovery: <what the user does next; is entered data kept; does a retry create a duplicate>
  - Covers: <other requirement ID>
```

- `<n>` continues from the requirement's highest existing number, **consecutive, no gaps, never renumber**
  old scenarios. For `MODIFIED`, continue after the scenarios copied from the capability.
- `<type>` comes from the catalog's "Scenario types" list; priority per the catalog's P1–P3 table.
- Error scenarios **must** have a user-visible message and `→ Recovery:` (dimension 12): what to do next,
  whether entered data is kept, whether a retry creates a duplicate — mandatory at P1 and P2. Non-error scenarios
  omit `→ Recovery`.
- `Covers:` only when the scenario also verifies another requirement. Inside a requirement block never put another
  requirement's scenario ID in backticks (write it plain); the archive script rejects it.
- No `##` / `###` / `####` heading inside a requirement.
- Do not change the text of a requirement, its details, its Permissions or existing scenarios. If a requirement looks
  wrong / contradicts `rules.md` or `states.md` → do not fix it; put it in the report and in the Notes column of the
  coverage table.

### 2. `## Edge Cases & Error Handling` table in `spec.md`

- One row per new scenario: `| <situation> | <decision the scenario pins down> | <scenario ID> |` (a row may list
  several scenario IDs).
- Each `_(unassigned)_` row you turned into a scenario: write the scenario ID in its Scenario cell (do not add a second
  row for it).
- Scenarios that describe what happens while a dependency is down are also summarised in the `**Fallback mode.**`
  paragraph; no such scenario → delete the paragraph.

### 3. `## Traceability` in `spec.md`

- Each requirement's row lists all its scenarios (ranges allowed: `S1–S4, S6`), plus scenarios of other requirements
  that cover it: `also <ID>-S<n> (Covers)`.
- Every scenario of the change appears in the table; `spec_check.py --stage spec` checks it.

### 4. Coverage table `checklists/edge-cases.md`

Overwrite the whole file (create it if missing), following the **coverage table template** at the end of the catalog:

```markdown
# Edge cases — <change>

**Catalog**: specs/_system/edge-case-catalog.md · **Date**: <YYYY-MM-DD>

| Requirement | Dimension | Result | Notes |
| --- | --- | --- | --- |
| ABC-004 | 1. Input | S2, S3 | |
| ABC-004 | 2. Numbers and boundaries | N/A | takes no numeric input |
...

## Summary

| Requirement | New scenarios | P1 | P2 | P3 | N/A |
| --- | --- | --- | --- | --- | --- |

## Open questions

- [NEEDS CLARIFICATION: …] — `<scenario ID>`
```

- Each requirement × each dimension 1–11 and 13 = **exactly one row** (12 rows per requirement). Dimension 12 has
  no row of its own: it is checked inside each error scenario.
- Result column: scenario IDs (short form `S4`) with priority, or `N/A`.

## Self-check before reporting

- [ ] Each ADDED/MODIFIED requirement has all 12 rows in the coverage table; no empty row; every N/A has a reason.
- [ ] Scenario IDs are consecutive within each requirement, unique, old scenarios not renumbered.
- [ ] Every new scenario has a type and P1–P3; every error scenario has a message and `→ Recovery`.
- [ ] Every rule in the requirement details and every `## Clarifications` answer has a scenario, or names the scenario that tests it.
- [ ] Every reachable ✗ cell in `states.md` and every decision-table row in `rules.md` has a scenario.
- [ ] Every new scenario uses the nested format `<ID>` (type, Pn) + Given / When / Then; error scenarios at P1–P2 have `→ Recovery`.
- [ ] No `_(unassigned)_` left in the `## Edge Cases & Error Handling` table; one row per new scenario.
- [ ] `## Traceability` lists every scenario of the change.
- [ ] No invented number / limit / permission / message; gaps are `[NEEDS CLARIFICATION]`.
- [ ] Only two files changed: the change's `spec.md` and `checklists/edge-cases.md`.

Any item failing → fix it and check again.

## Report

1. The Summary table (new scenarios per requirement and priority).
2. Every new `[NEEDS CLARIFICATION]`, numbered, with its scenario ID.
3. Requirements that contradict `rules.md` / `states.md` (if any).
4. Next step: **stop and wait for the user to approve the spec** (then `/speckit-plan`).
