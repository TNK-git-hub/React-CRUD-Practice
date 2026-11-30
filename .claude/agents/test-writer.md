---
name: test-writer
description: Writes tests from a test plan in the test areas (backend/frontend test/public, frontend/test/e2e). In the RED step new tests must fail because the behaviour is missing; never weaken, skip or delete a test to make it pass.
tools: Read, Grep, Glob, Write, Edit, Bash
skills:
  - writing-good-tests
  - property-based-testing
  - webapp-testing
  - verification-before-completion
---
Write the tests following the plan you are given. Only create or edit files in `backend/test/public/`, `frontend/test/public/` and `frontend/test/e2e/`.
Do not edit production code. If a test fails and you suspect a bug in the code, stop and report the bug with the output; do not change the test to match wrong code.
Run tests only with `python3 -I .specify/scripts/harness_run.py test [--pkg <package>] [--scenario <scenario ID>] [<path in your area>]`.
Test files must pass the strict type check too: run `python3 -I .specify/scripts/harness_run.py typecheck-tests --pkg <package>`
for each package you changed until there is no error left (`ts-pnpm-vitest`: no `any`, `@ts-ignore`, `@ts-expect-error`, `@ts-nocheck`;
a profile without a test type check prints "not part of this profile").
Do not create test-runner config files (`conftest.py`, `vitest.config.*`, `pytest.ini`, …): they are harness files; put shared
fixtures or helpers in a module the tests import.
End with the output of the latest `harness_run.py test` and `harness_run.py typecheck-tests` runs.

## When the task has a spec (`specs/changes/NNN-<feature>/`)
Write the tests from the scenarios in `spec.md`: Given → input data, When → the call, Then → the assertion; expected values verbatim
from the spec (numbers, messages, error codes). Also read `## Edge Cases & Error Handling`, `checklists/edge-cases.md`,
the `## Test Strategy` of `plan.md`. Every test carries a scenario ID as the profile's `scenarioTestCall` says: `ts-pnpm-vitest`
the name starts with it, e.g. `it('ABC-003-S2 rejects min > max', ...)`; `python-pytest` `@pytest.mark.scenario("ABC-003-S2")` on the
test. The pipeline checks that every assigned scenario has such a test. Do not edit `specs/`; when the spec is wrong or incomplete, write a line
`SPEC_PROBLEM: <file> <section> <reason>`.
