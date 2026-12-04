---
description: Change the harness as described in the argument; asks a Q&A round and a conflict-check round, shows a step-by-step plan for approval, then applies it with the harness-update skill.
argument-hint: "<changes>"
allowed-tools: Read, Edit, Write, Glob, Grep, Skill, AskUserQuestion, Bash(git status:*), Bash(git diff:*), Bash(git mv:*), Bash(git rm:*), Bash(date:*)
---

Change the harness as the user describes in the argument, then keep the whole harness in
sync. The change requested is:

$ARGUMENTS

## 1. Check the argument

If the argument above is empty, do nothing else. Tell the user that `/harness-mod` needs a
description of the change, for example `/harness-mod rename /drift to /harness-drift`, and
stop.

## 2. Understand the change and get the plan approved

Do not edit any file before the user has approved the plan in step 2.5.

1. **Read.** Read the harness files the change touches (the harness files are `.claude/`,
   including `.claude/README.md`, and `docs/`; `README.md` at the repository root belongs
   to the project, not the harness).
2. **Round 1: Q&A.** Ask every question you have in one round with AskUserQuestion (use
   several calls if there are more than 4 questions), even when the change looks clear:
   - confirm your understanding: which files you will add, change, move, or delete, and how;
   - for every point that is not decided (a name, a location, a format), offer the options
     you see instead of choosing one yourself.
3. **Round 2: conflict check.** Reason over the answers once more and look for:
   - answers that contradict each other or the requested change;
   - answers that contradict an existing harness rule or file;
   - points that are still missing or unclear.

   If you find any, tell the user what you found and ask one follow-up round with
   AskUserQuestion. Do not ask a further round after it: whatever is still unresolved
   becomes an open point in the plan.
4. **Plan.** Show the plan in the chat only (write no file): numbered steps, each naming
   a file to add, change, move, or delete, and how; the spots you expect to sync; and an
   **Open points** list (or "none"). Open points are not applied.
5. **Approval.** Ask with AskUserQuestion:
   - **Approve** — go to step 3;
   - **Revise** — ask what to change, run round 1 and round 2 again on it, show a new plan,
     and ask for approval again;
   - **Cancel** — stop: change no file and write no log.

## 3. Apply the change with the harness-update skill

Invoke the `harness-update` skill with the approved plan, leaving out the open points. It makes the change, then
checks the whole harness once, updates every spot that must stay in sync, writes the
harness log, and appends its line to `change-summary/harness.jsonl`.

## 4. Report

Tell the user: the change you made, every other file you updated to keep it in sync (with
a short reason), the log file written and its summary line, and anything left for them to decide (including
the open points from the plan). Do not commit.
