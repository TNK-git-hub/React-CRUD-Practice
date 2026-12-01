# Name .claude/README.md as a harness file and keep it in sync on every harness change
- Date: 2026-12-01 10:25 GMT+07:00
- Request: commands that change the harness (`/drift`, `/harness-mod`) must still read `.claude/README.md`; only the `README.md` at the repository root is left out. The user chose to (1) state this in every place that lists the harness files and (2) add a check that keeps `.claude/README.md` in sync.
- Changed: `.claude/commands/drift.md` (harness files sentence; new check 5 "README", rules check renumbered to 6), `.claude/skills/harness-update/SKILL.md` (harness files sentence; new check 7 "README" in step 2, rules check renumbered to 8), `.claude/commands/harness-mod.md` (harness files sentence), `.claude/commands/onboard.md` (harness files include `.claude/README.md`; root `README.md` counts as project code)
- Synced: none (`.claude/CLAUDE.md` and `.claude/README.md` describe these commands and the skill at a level these changes do not affect; the new README check passes now)
- Open: a project whose only file is a root `README.md` is still detected as brownfield by `/onboard`.
