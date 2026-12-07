---
name: harness-update
description: Use whenever the user asks to add, change, move, rename, or remove anything in the harness (files under .claude/ and docs/). After making the change, check the whole harness once and update every spot that must stay in sync, such as the structure in .claude/CLAUDE.md. Then write one harness log in .claude/archive/log/harness/ and append its line to .claude/change-summary/harness.jsonl.
user-invocable: false
---

Every change to the harness must leave it consistent. After the change the user asked for,
check the harness once and bring every related spot up to date in the same turn.

The harness files are `.claude/` (including `.claude/README.md`) and `docs/`; `README.md`
at the repository root belongs to the project, not the harness. Skip files in
`docs/requirements/` other than `README.md`, and the generated constitution files in
`.claude/context/constitution/`: they are project content, not harness. Also skip the
logs in `.claude/archive/log/`, the archived features in `.claude/archive/features/`, and
the lines in `.claude/change-summary/` when looking for old forms: they record the past, so they are never updated to the new form.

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
   `.claude/commands/`, every agent in `.claude/agents/`, every skill in `.claude/skills/`,
   and every rule in `.claude/rules/` must appear there.
2. **Descriptions in `.claude/CLAUDE.md`.** The text under "Current state" and "Context"
   must describe what is actually decided now. Remove "not decided yet" when it has been
   decided; do not add a decision the user has not made.
3. **Old references.** Search all harness files for every old form (also without the
   leading `.claude/`) and update each hit.
4. **Paths.** Every path written in the harness files (backticks, folder trees, links,
   `@` imports) must point to a real file or folder.
5. **Commands, agents, skills and rules.** Any command, agent, skill, or rule that reads, writes, or names what changed
   (for example `/onboard`, `/drift`, this skill) must still be correct.
6. **README.** In `.claude/README.md`, the commands, agents, skills and rules tables, the Mermaid flow,
   and the folder tree, in both the Vietnamese and the English version, must match the
   real files and `.claude/CLAUDE.md` (fix the README, never `.claude/CLAUDE.md`). The Mermaid
   flow uses the drawing conventions (shapes, colors) of `docs/diagram/ai-native-workflow.drawio`;
   its content follows the commands, not the drawing.
7. **Templates.** Read `.claude/rules/templates.md` first. `.claude/template/` must mirror
   what the harness generates, as that rule defines. Add a missing template; report a
   template that no longer matches anything generated. Templates must also follow that
   rule's other points: move a table to fill that sits inside a comment out as an empty
   table with its header row.
8. **Rules that disagree.** Two files must not give different answers to the same question.
9. **Naming defined once.** Only `.claude/rules/naming.md` may explain the parts of a name
   format (P/M, GGMM, the `date` command, kebab-case). Any other harness file that does so
   is a finding: replace the explanation with a pointer to the rule. Allowed elsewhere:
   the `YYYYMMDD_HHMMPGGMM_` placeholder in paths and folder trees, filled-in examples in
   templates, the timestamp code in `hooks/log-event.sh` and `hooks/log-feature.sh` (with its
   comment pointing to the rule), and old logs and lines in `.claude/archive/` and `.claude/change-summary/`.

## 3. Apply the fixes

1. Fix each spot from step 2 with the smallest edit. If the right new form is not clear,
   ask the user instead of guessing.
2. If a generated constitution file is affected, report it, but only change it if the
   user explicitly asks.
3. Do not commit.

## 4. Write the harness log

Read `.claude/rules/naming.md` before naming the log. Write one new file per change in
`.claude/archive/log/harness/`, named `<ts>_<short-name>.md` as that rule defines.
Never edit an older log. Always keep the folder's `.gitkeep`.

Read the template `.claude/template/archive/log/harness/YYYYMMDD_HHMMPGGMM_short-name.md`. Keep its lines
and their order, replace each hint with the real content, and remove the example comment.

Then read `.claude/rules/change-summary.md` and append one line to
`.claude/change-summary/harness.jsonl` in the form it defines for `harness.jsonl` (template:
`.claude/template/change-summary/harness.jsonl`): `ts` and `name` are the parts of the log's
file name, and `changed` holds the items of the log's `Changed:` line, one per file, as
written there. Never edit or reorder existing lines.

## 5. Report

Tell the user: the change they asked for, every other file you updated to keep it in sync
(with a short reason), the log file you wrote and its summary line, and anything you left for
them to decide.
