# Drift fixes after adding archive/features/
- Date: 2026-12-02 10:10 GMT+07:00
- Request: `/drift` fixes after `add-archive-features`: the archive entry-name hint in `CLAUDE.md` only fit harness logs, and `harness-update` and `/drift` did not skip archived features when looking for old forms.
- Changed: `.claude/CLAUDE.md` ("Context" `archive/` line: the `ts` + `_` + `name` file name is for a harness log; an archived feature keeps its feature folder name), `.claude/skills/harness-update/SKILL.md` (skip list adds `.claude/archive/features/`), `.claude/commands/drift.md` (skip list adds `.claude/archive/features/`)
- Synced: none (README describes the command and skill without their skip lists)
- Open: none
