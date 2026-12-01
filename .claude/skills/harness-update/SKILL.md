---
name: harness-update
description: Use whenever the user asks to add, change, move, rename, or remove anything in the harness (files under .claude/ and docs/). After making the change, check the whole harness once and update every spot that must stay in sync, such as the structure in .claude/CLAUDE.md. Then write one harness log in .claude/context/log/harness/.
---

Every change to the harness must leave it consistent. After the change the user asked for,
check the harness once and bring every related spot up to date in the same turn.

The harness files are `.claude/` (including `.claude/README.md`) and `docs/`; `README.md`
at the repository root belongs to the project, not the harness. Skip files in
`docs/requirements/` other than `README.md`, and the generated constitution files in
`.claude/context/constitution/`: they are project content, not harness. Also skip the
logs in `.claude/context/log/` when looking for old forms: a log records the harness as
it was, so it is never updated to the new form.

## 1. Make the requested change

Do what the user asked. When `/harness-mod` or `/drift` invokes this skill with a plan the
user approved, apply that plan without asking again, and do not touch its open points.
Ask only when the skill is used directly and the request is unclear, or it needs a layout,
workflow, or file format that has not been agreed: then propose options and ask with
AskUserQuestion first.

## 2. Check what must stay in sync

Write down, for the change you just made, the old form and the new form of every path,
name, term, and rule it touched. Then check:

1. **Structure in `.claude/CLAUDE.md`.** The folder tree under "Current state" must match
   the real files and folders under `.claude/` and `docs/`. Every command in
   `.claude/commands/` and every skill in `.claude/skills/` must appear there.
2. **Descriptions in `.claude/CLAUDE.md`.** The text under "Current state" and "Context"
   must describe what is actually decided now. Remove "not decided yet" when it has been
   decided; do not add a decision the user has not made.
3. **Old references.** Search all harness files for every old form (also without the
   leading `.claude/`) and update each hit.
4. **Paths.** Every path written in the harness files (backticks, folder trees, links,
   `@` imports) must point to a real file or folder.
5. **Commands and skills.** Any command or skill that reads, writes, or names what changed
   (for example `/onboard`, `/drift`, this skill) must still be correct.
6. **Diagram.** In `docs/BaseHarness.drawio`, folder, file, and command names in the cell
   `value` labels must match the real ones. Change only the `value` text. If the change
   needs a new shape or a new arrow, tell the user instead of drawing it.
7. **README.** In `.claude/README.md`, the commands and skills tables, the Mermaid flow,
   and the folder tree, in both the Vietnamese and the English version, must match the
   real files and `.claude/CLAUDE.md`.
8. **Rules that disagree.** Two files must not give different answers to the same question.

## 3. Apply the fixes

1. Fix each spot from step 2 with the smallest edit. If the right new form is not clear,
   ask the user instead of guessing.
2. If a generated constitution file is affected, report it, but only change it if the
   user explicitly asks.
3. Do not commit.

## 4. Write the harness log

Write one new file per change in `.claude/context/log/harness/`, named
`YYYYMMDD_HHMMPGGMM_<short-name>.md` (YYYYMMDD = date; HHMM = 24-hour local time; P or M =
plus or minus GMT; GGMM = the offset from GMT as 4 digits, hours then minutes;
short-name = a few words in kebab-case, e.g. `20261130_1430P0700_add-harness-mod.md` for
GMT+7, `20261130_0915M0500_...` for GMT-5, `20261130_1200P0530_...` for GMT+5:30,
`20261130_0800P0000_...` for GMT+0). Take the date, time and offset from the system clock
with `date +"%Y%m%d %H%M %z"` (e.g. `20261130 1725 +0700` → `20261130_1725P0700`).
Never edit an older log. Always keep the folder's `.gitkeep`.

Read the template `.claude/template/log/harness/YYYYMMDD_HHMMPGGMM_short-name.md`. Keep its lines
and their order, replace each hint with the real content, and remove the example comment.

## 5. Report

Tell the user: the change they asked for, every other file you updated to keep it in sync
(with a short reason), the log file you wrote, and anything you left for them to decide.
