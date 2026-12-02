# Drift fixes after the empty-table rule for templates
- Date: 2026-12-02 11:07 GMT+07:00
- Request: `/drift` fix: the Templates checks in `/drift` and `harness-update` only checked the mirror, not the new rule that a table to fill is an empty table outside comments.
- Changed: `.claude/commands/drift.md` (check 5: a table to fill inside a comment is a finding; the fix moves it out as an empty table with its header row), `.claude/skills/harness-update/SKILL.md` (check 7: move a table to fill that sits inside a comment out as an empty table with its header row)
- Synced: none
- Open: none
