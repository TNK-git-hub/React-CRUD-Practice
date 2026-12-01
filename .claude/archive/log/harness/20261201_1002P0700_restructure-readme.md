# Restructure README.md: commands/skills tables and the current flow, in Vietnamese and English
- Date: 2026-12-01 10:02 GMT+07:00
- Request: change only the structure of `README.md` into two parts, (1) a table briefly explaining the commands and a table explaining the skills, (2) the current flow as a Mermaid diagram (onboard, then feature; harness changes via `/harness-mod` or `/drift`), with a Vietnamese and an English version; the user chose one file with Vietnamese first, the feature step drawn dashed as "command not decided yet", and greenfield/brownfield inputs shown before `/onboard`.
- Changed: `README.md` (rewritten: language links, then per language a commands table for `/onboard`, `/harness-mod`, `/drift`, a skills table for `harness-update`, and a Mermaid flowchart)
- Synced: `.claude/CLAUDE.md` (layout tree now lists `README.md` and what it holds)
- Open: no rule yet says the README tables and flow must be updated when a command or skill changes; `harness-update` and `/drift` do not check them explicitly.
