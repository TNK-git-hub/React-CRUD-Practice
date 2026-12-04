# Compact examples and clearer wording for change-summary lines
- Date: 2026-12-01 15:11 GMT+07:00
- Request: /drift fixes after compacting the old lines of `change-summary/harness.jsonl`: the format examples still had a space after the comma, and "no spaces" did not allow for spaces inside values.
- Changed: `.claude/CLAUDE.md` (example `["<one item per file>",...]` without the space; "compact JSON, no spaces between fields and items"), `.claude/skills/harness-update/SKILL.md` (step 4: "no spaces between fields and items"; example `["<item>",...]` without the space)
- Synced: none (README, `drift.md`, and the template do not describe spacing)
- Open: none
