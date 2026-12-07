# Feature Plan: <!-- Feature name, as in spec.md -->

**Status:** <!-- Draft | In review | Approved | Implemented -->
**Owner:** <!-- Person or team responsible for this plan -->
**Created:** <!-- YYYY-MM-DD -->
**Spec:** <!-- Path of the spec.md this plan implements; the spec must be Approved -->
**Version:** <!-- The spec's Version this plan implements -->

## 1. Technical approach
<!-- How the feature will be built, why this way, and the options rejected with the reason.
     Must follow the constitution (techstack.md); name any deviation explicitly. -->

## 2. Scope of change
<!-- The modules and files to create and the existing ones to change, one line each with
     what changes. For a brownfield project, from the codebase-scan result. -->

## 3. Interfaces and contracts
<!-- The contract between the test-writer and coder agents: function or method signatures,
     API requests and responses with status codes, data schemas and migrations, events.
     Exact enough that tests can be written from it before any code exists. -->

## 4. Test strategy
<!-- One row per AC from spec.md. Test level = unit | integration | e2e.
     Command = how to run it, from techstack.md → Tooling. -->

| AC | Test level | Test file | Test data / mocks | Command |
|----|------------|-----------|-------------------|---------|

<!-- Below the table: how each NFR is measured or checked (tool, target, where). -->

## 5. Traceability
<!-- One row per US, FR and NFR of spec.md: the tasks (T-n in tasks.md) that build it and the
     test files that prove it. Every row has at least one task and one test file. -->

| Requirement | Tasks | Test files |
|-------------|-------|------------|

## 6. Risks and rollback
<!-- What could break (existing behaviour, data, performance), how it is mitigated, and how
     the change is rolled back (migration down, feature flag, revert). -->

## 7. Assumptions
<!-- Every assumption the plan relies on, including each open question (OQ-n) of the spec
     that the user left open, with the answer the plan assumes. Write "None." if there are none. -->

## 8. Definition of Done
<!-- The checks that prove the feature is implemented: every AC test passes, build and lint
     are clean, NFR targets are met, and no file outside the tasks' Files was changed. -->
