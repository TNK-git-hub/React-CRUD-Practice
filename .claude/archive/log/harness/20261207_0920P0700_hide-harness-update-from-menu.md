# Hide the harness-update skill from the / menu

- Date: 2026-12-07 09:20 GMT+07:00
- Request: via `/harness-mod`: the user can no longer call the `harness-update` skill from the `/` menu; only Claude invokes it (from `/harness-mod`, `/drift`, or on its own for a harness change asked in plain words); the "used directly" sentence in step 1 stays.
- Changed: `.claude/skills/harness-update/SKILL.md` (frontmatter adds `user-invocable: false`; body unchanged)
- Synced: `.claude/CLAUDE.md` (layout comment for `harness-update/SKILL.md` ends with "hidden from the / menu", like the other hidden skills), `.claude/README.md` (VI and EN skills tables: the `harness-update` row says it is hidden from the `/` menu)
- Open: none
