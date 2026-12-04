---
name: run-checks
description: Run the project's test, lint, build, or format check with the exact command from the constitution's techstack.md → Tooling, whatever the stack, and return a compact fixed-format result (PASS, FAIL, or NO-COMMAND, counts, the main failures). Used by the test-writer, coder, and verifier agents. Never guesses a command and never fixes files.
user-invocable: false
allowed-tools: Read, Bash
---

Run one check of the project and return the result to the agent that called you. You only
run and report: whether the result is the one the caller expected (e.g. a test that must
FAIL for the expected reason, or must PASS) is for the caller to judge.

The caller gives:

- **check**: `test`, `lint`, `build`, or `format`;
- **scope** (optional): what to limit the check to, e.g. one test file. Without a scope,
  check the whole project.

## 1. Find the command

1. Read `.claude/context/constitution/techstack.md`. If it does not exist, return
   `NO-COMMAND` and say that the constitution is missing (`/onboard` creates it).
2. Under **Tooling**, take the command for the check, exactly as written. Never guess a
   command, never build one from the stack, and never run any other command. If Tooling
   has no command for the check, return `NO-COMMAND`.
3. Never add an option that changes files (such as `--write` or `--fix`). Lint and format
   are run in their check-only form, as Tooling gives it.
4. With a scope:
   - if Tooling says how to run the check on one file (e.g. **test one file**), use that
     form with the scope;
   - otherwise run the full command and report only the results that belong to the scope.

## 2. Run it

1. Before running, record `git status --porcelain` (skip this if the project is not a git
   repository).
2. Run the command from the repository root.
3. After running, record `git status --porcelain` again. Every file that changed between
   the two goes under **changed files**. Do not fix, revert, or edit any file.

## 3. Return

Return exactly this block, and nothing from the raw log beyond it:

```
check: <test | lint | build | format>
command: <the command run, or "none">
scope: <the scope given, or "whole project">
result: <PASS | FAIL | NO-COMMAND>
passed: <n>  failed: <n>
errors: <n>
failures:
- <test name> — <main error line>
- <file>:<line> — <message>
changed files: <the files, or "none">
```

- For `test`, write the **passed/failed** line and failures as `<test name> — <main error
  line>`; leave out the **errors** line.
- For `lint`, `build`, and `format`, write the **errors** line and failures as
  `<file>:<line> — <message>`; leave out the **passed/failed** line.
- List at most 20 failures; if there are more, end the list with `... and <n> more`.
  With none, write `failures: none`.
- For `NO-COMMAND`, write `command: none`, leave out the counts and failures, and add one
  line `reason: <why there is no command>`.
- When the command cannot start (e.g. the tool is not installed), the result is `FAIL` with
  that error as its only failure.
