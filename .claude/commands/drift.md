---
description: Find spots in the harness that were missed when it was last changed (stale paths, names, and rules); asks which ones to fix, checks the answers for conflicts, and shows a plan for approval; applies the approved fixes with the harness-update skill, which logs them.
argument-hint: "[git ref to compare against, e.g. HEAD~3 or main]"
allowed-tools: Read, Edit, Write, Glob, Grep, Bash(git status:*), Bash(git diff:*), Bash(git log:*), Bash(git ls-files:*), Bash(date:*), Skill, AskUserQuestion
---

Check the harness for drift: places that still describe the harness as it was before the
latest change. Do not fix anything before the user has approved the plan in section 3.

## 1. Find what changed

Compare against `$ARGUMENTS` if it was given. Otherwise use the uncommitted changes
(staged, unstaged, untracked, and deleted files); if there are none, use the last commit.

Use `git status`, `git diff --stat`, `git diff`, and `git log` to list:

- files and folders that were added, deleted, moved, or renamed;
- names that changed: commands, headings, terms, file names, folder names;
- rules or steps that changed in meaning (for example, where a file is written, what a
  command reads, which files count as part of the harness).

For each change, write down the old form and the new form. If a change could mean two
things (for example, a folder was deleted and another one added: is it a rename?), ask
the user with AskUserQuestion before going on.

## 2. Search for spots that were missed

The harness files are `.claude/` (including `.claude/README.md`) and `docs/`; `README.md`
at the repository root belongs to the project, not the harness. Search all of them, not
only the files that changed:

1. **Old references.** Search for every old form from step 1 (paths, names, terms, also
   without the leading `.claude/`). Each hit that still uses the old form is a finding.
2. **Paths that do not exist.** Every path written in the harness files (in backticks,
   in folder trees, in `@` imports, in links) must point to a real file or folder.
3. **Folder trees and lists.** The layout in `.claude/CLAUDE.md` must match the real
   files under `.claude/` and `docs/`. Every command in `.claude/commands/`, every
   agent in `.claude/agents/`, every skill in `.claude/skills/`, and every rule in
   `.claude/rules/` must be listed there.
4. **README.** In `.claude/README.md`, the commands, agents, skills and rules tables, the Mermaid flow,
   and the folder tree, in both the Vietnamese and the English version, must match the
   real files and `.claude/CLAUDE.md` (fix the README, never `.claude/CLAUDE.md`). The Mermaid
   flow uses the drawing conventions (shapes, colors) of `docs/diagram/ai-native-workflow.drawio`;
   its content follows the commands, not the drawing.
5. **Templates.** Read `.claude/rules/templates.md` first. `.claude/template/` must mirror
   what the harness generates, as that rule defines. A missing template is a finding (the
   fix adds it); so is a template that no longer matches anything generated. Templates
   must also follow that rule's other points: a table to fill that sits inside a comment
   is a finding (the fix moves it out as an empty table with its header row).
6. **Rules that disagree.** Two files must not give different answers to the same
   question (for example, `CLAUDE.md` and a command naming different folders for the
   same thing).
7. **Naming defined once.** Only `.claude/rules/naming.md` may explain the parts of a
   name format (P/M, GGMM, the `date` command, kebab-case). Any other harness file that
   does so is a finding (the fix replaces the explanation with a pointer to the rule).
   Allowed elsewhere: the `YYYYMMDD_HHMMPGGMM_` placeholder in paths and folder trees,
   filled-in examples in templates, and the timestamp code in `hooks/log-event.sh` and
   `hooks/log-feature.sh` (with its comment pointing to the rule).

Skip files in `docs/requirements/` other than `README.md`, and the generated constitution
files: they are project content, not harness. If a generated constitution file is
affected, report it, but only change it if the user explicitly asks. Also skip the logs in
`.claude/archive/log/`, the archived features in `.claude/archive/features/`, and the lines
in `.claude/change-summary/`: they record the past, so old forms there are correct.

## 3. Report and ask

List the findings, grouped by file. For each one give:
`file:line`, what it says now, what it should say, and which change from step 1 caused it.

If there are none, say so and stop.

1. **Round 1: Q&A.** Ask the user with AskUserQuestion, a few findings at a time, what to
   do with each, until every finding has an answer:

   - **Fix** — apply the suggested change;
   - **Skip** — leave it as it is;
   - **Change was wrong** — the old form is right; note this, and do not touch the spot.

   When the right new form is not clear, offer the options you see instead of guessing.
2. **Round 2: conflict check.** Reason over the answers once more and look for: chosen
   fixes that contradict each other, fixes that contradict an existing harness rule or
   file, and points that are still missing or unclear. If you find any, tell the user
   what you found and ask one follow-up round with AskUserQuestion. Do not ask a further
   round after it: whatever is still unresolved becomes an open point in the plan.
3. **Plan.** If no fix was chosen, skip to section 4. Otherwise show the plan in the chat
   only (write no file): numbered steps, each naming the file and the edit; and an
   **Open points** list (or "none"). Open points are not applied.
4. **Approval.** Ask with AskUserQuestion:
   - **Approve** — go to section 4;
   - **Revise** — ask what to change, run round 1 and round 2 again on it, show a new
     plan, and ask for approval again;
   - **Cancel** — stop: change no file and write no log.

## 4. Apply and report

1. If the user approved a plan with fixes, invoke the `harness-update` skill with them.
   Apply only those fixes, leaving out the open points, with the smallest edit that
   fixes each one. The skill then re-checks the harness once and writes one harness log
   for the fixes and appends its line to `change-summary/harness.jsonl`.
2. If no fix was chosen, or the user cancelled, change nothing and write no log.
3. Do not commit.
4. Tell the user: what you fixed, what was skipped, every finding where the user said
   the change itself was wrong, so they can revert or redo that change, the open points
   from the plan, and the log file the skill wrote and its summary line.
