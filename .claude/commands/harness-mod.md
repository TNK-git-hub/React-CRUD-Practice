---
description: Change the harness as described in the argument; confirms the change with the user, then applies it with the harness-update skill.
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

## 2. Understand the change and confirm it

1. Read the harness files the change touches (the harness files are `.claude/`,
   including `.claude/README.md`, and `docs/`; `README.md` at the repository root belongs to
   the project, not the harness).
2. Ask the user with AskUserQuestion at least once, even when the change looks clear:
   - confirm your understanding: which files you will add, change, move, or delete, and how;
   - for every point that is not decided (a name, a location, a format), offer the options
     you see instead of choosing one yourself.
3. Do not edit any file before the user has confirmed. If the answer changes the plan, ask
   again until it is confirmed.

## 3. Apply the change with the harness-update skill

Invoke the `harness-update` skill with the confirmed change. It makes the change, then
checks the whole harness once, updates every spot that must stay in sync, and writes the
harness log.

## 4. Report

Tell the user: the change you made, every other file you updated to keep it in sync (with
a short reason), the log file written, and anything left for them to decide. Do not commit.
