---
description: Implement the tasks of a feature whose spec and plan are Approved - test-writer then coder subagents per task in strict TDD, then a check by the verifier subagent written to verify.md - and set the spec and plan to Implemented when the user accepts.
argument-hint: "<featureName or feature folder name>"
allowed-tools: Read, Write, Edit, Glob, Grep, Agent, AskUserQuestion, Bash(date:*), Bash(git status:*)
---

Implement one feature in `.claude/context/features/`, task by task, from its `tasks.md`.
The feature is:

$ARGUMENTS

Do not commit. Never read `.env` or any `.env.*` file except `.env.example`.

## 1. Find the feature

Folder names: see `.claude/rules/naming.md`.

1. If the argument above is empty, do nothing else. Tell the user that `/feature-implement`
   needs a feature name, for example `/feature-implement product-review`, and stop.
2. If a folder in `.claude/context/features/` matches the argument exactly (its
   `featureName` or its full folder name), use it.
3. Otherwise, if some folders have a name close to it (a few letters different, or
   containing it), ask with AskUserQuestion which one is meant, offering those folders.
4. Otherwise, list the folders in `.claude/context/features/` and stop.

## 2. Check the inputs

1. If `.claude/context/constitution/` does not hold `mission.md`, `techstack.md`, and
   `roadmap.md`, tell the user to run `/onboard` first, and stop.
2. If `techstack.md` → **Tooling** has no command to run the tests, tell the user to add
   one, and stop.
3. If the folder's `spec.md` and `plan.md` both have **Status** `Implemented`, tell the
   user the feature is already implemented, with the path of its `verify.md`, that
   `/feature-change` changes it, and stop.
4. If the folder has no `plan.md` or `tasks.md`, or the **Status** of `spec.md` or
   `plan.md` is not `Approved`, tell the user to finish them first, with `/feature`
   (or `/feature-change` if a change to the spec was interrupted) or `/feature-plan`, and
   stop.

## 3. Baseline

If the folder has no `verify.md`, or its **Version** differs from the **Version** of
`spec.md` (a spec with no **Version** line is version `1.0`; the earlier `verify.md` is
kept in the snapshot folder written by `/feature-change`), write it from the template
`.claude/template/context/features/YYYYMMDD_HHMMPGGMM_featureName/verify.md`: fill the
header (feature name, **Plan** = path of `plan.md`, **Version** = the spec's **Version**,
**Date** = now) and **Baseline** = the
output of `git status --porcelain` ("Clean" if it is empty, "Not a git repository" if
there is no repository); leave the other sections as the template has them.

If `verify.md` already exists for the same version (the implementation is resumed, or the
spec was changed by `/feature-change` without a new version), keep its **Baseline**.

## 4. Run the tasks

Repeat until no task in `tasks.md` is `Todo`:

1. Take the first `Todo` task, in table order, whose **Depends** tasks are all `Done`.
   Run one task at a time, even when it is marked Parallel = yes.
2. Record `git status --porcelain`.
3. Invoke the subagent named in its **Agent** column (`test-writer` or `coder`) with the
   path of the feature folder and the task ID, plus the user's hint when it is a Retry.
4. Record `git status --porcelain` again. Every file that changed between the two, is not
   in the task's **Files**, and is not under `.claude/` is a file changed outside Files.
5. The task is done when the subagent returns `READY` (`test-writer`) or `DONE` (`coder`),
   its `run-checks` block agrees (FAIL for a `test-writer`, or, when its task only removes
   tests, PASS or no test file left; PASS for a `coder`, or the setup task's **Done when**), and no file changed outside Files. Then set its **Status**
   to `Done` in `tasks.md`. The subagents never change a Status: only this command does.
6. Otherwise (`PASSED-EARLY`, `STUCK`, a disagreeing result, or a file changed outside
   Files), show the user what the subagent returned and the files involved, and ask with
   AskUserQuestion:
   - **Retry** — ask for an optional hint, and run step 4.2 to 4.6 again for this task;
   - **Stop** — keep everything as it is and go to step 7. Running the command again
     resumes from this task.

## 5. Verify

When every task is `Done`, invoke the `verifier` subagent with the path of the feature
folder; it checks the whole feature, not only the tasks of the latest version. Write its
report into `verify.md`: keep the **Baseline** and **Version**, set **Date** to now and
**Result** to the one returned, and replace the sections from **Checks** to **Findings**
with the ones returned.

## 6. Decide

Show the user the **Result** and the **Findings**, then ask with AskUserQuestion:

- If **Result** is `PASS`:
  - **Accept** — set **Status** to `Implemented` in `spec.md` and in `plan.md`;
  - **Stop** — change no status.
- If **Result** is `FAIL`:
  - **Fix** — for each finding that points to a task (a test of it fails, a file of it is
    missing or wrong), set that task's **Status** back to `Todo`; for a `coder` task, pass
    the findings to the `coder` subagent as its hint; then run step 4, step 5, and this
    step again. Tell the user about every finding that points to no task (e.g. an AC with
    no test, a gap in the plan): it needs the plan changed with `/feature-plan` first;
  - **Stop** — change no status.

## 7. Report

Tell the user: the tasks done in this run and the tasks still `Todo`, the **Result** of
`verify.md` and its path, the status of the spec and the plan, and the project files
changed since the **Baseline**. Remind them that nothing was committed.
