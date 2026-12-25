---
name: trace-check
description: Check the traceability of one feature - every US, FR, NFR and AC of spec.md is covered in plan.md (Traceability, Test strategy) by tasks in tasks.md and by test files - and return a fixed-format list of gaps. Mode before-code (used by the plan-reviewer agent) or after-code (used by the verifier agent, also checks that test files exist and tasks are Done). Reads files only; runs no command.
user-invocable: false
allowed-tools: Read, Glob
---

Check one feature's traceability and return the result to the caller. Read files only: run
no command and edit no file.

The caller gives:

- **feature**: the path of a feature folder in `.claude/context/features/`;
- **mode**: `before-code` (the plan is checked on paper) or `after-code` (the tasks have
  been implemented).

## 1. Read

Read only the folder's `spec.md`, `plan.md`, and `tasks.md`. In `after-code` mode, also use
Glob to see whether the test files exist; do not read them.

Collect:

- from `spec.md`: every US-n, FR-n, NFR-n, and AC-n, except those marked "Removed in
  <version>" by `/feature-change` (they need no test; a task may still name them in Refs);
- from `plan.md`: the rows of **Test strategy** (AC, Test file, Command) and of
  **Traceability** (Requirement, Tasks, Test files);
- from `tasks.md`: every task's ID, Agent, Refs, Files, and Status.

## 2. Check

A link is one pair that is checked and found right (e.g. AC-2 → its test file, T-3 → FR-1).
Count the links that are right as **OK**; every link that is missing or wrong is a gap.

Both modes:

1. **AC → test.** Every AC has a row in **Test strategy** with a test file and a command.
2. **Requirement → tasks and tests.** Every US, FR, and NFR has a row in **Traceability**
   with at least one task and at least one test file.
3. **Plan → tasks.** Every task named in **Traceability** exists in `tasks.md`.
4. **Task → spec.** Every task's Refs point only to IDs that exist in `spec.md`, and every
   task has at least one Ref. A `coder` task whose Refs are `setup` (a setup task) is
   right as it is.
5. **Test file → test-writer task.** Every test file named in **Test strategy** or
   **Traceability** is in the Files of a `test-writer` task, and every test file in the
   Files of a `test-writer` task is named in **Test strategy** or **Traceability**, except
   for a task whose Refs are all IDs marked "Removed in <version>".

`after-code` mode, also:

6. **Test file exists.** Every test file named in the plan exists.
7. **Tasks done.** Every task named in **Traceability**, and every `test-writer` task that
   writes a test file of the plan, has Status `Done`.

## 3. Return

Return exactly this block:

```
mode: <before-code | after-code>
feature: <feature folder>
OK: <n> links
GAPS:
- <ID or file> — <problem> (<file>: <section>)
```

With no gaps, write `GAPS: none`. List every gap; do not judge how important it is, and do
not suggest fixes: that is for the caller.
