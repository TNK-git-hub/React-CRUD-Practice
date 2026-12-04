# Drift fixes: the hint above a table stays an HTML comment
- Date: 2026-12-04 10:56 GMT+07:00
- Request: `/drift` fix: `CLAUDE.md` and `/onboard` said HTML-comment hints in `mission.md` and `roadmap.md` last only until those templates are converted to `- ` bullets, but `rules/templates.md` (C28) requires a short HTML comment above every table to fill.
- Changed: `.claude/CLAUDE.md` ("Current state": the hint above a table stays an HTML comment, see `rules/templates.md`), `.claude/commands/onboard.md` (step 3.2: an HTML comment hint is also the one above a table)
- Synced: none
- Open: none
