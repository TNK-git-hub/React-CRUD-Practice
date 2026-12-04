# Templates hold empty tables to fill, not tables inside comments
- Date: 2026-12-02 10:56 GMT+07:00
- Request: in templates that produce a table, put the empty table with its headers instead of a table inside a comment; make it a general rule; also clean up `roadmap.md`, whose example table stays inside a comment.
- Changed: `.claude/rules/templates.md` (new rule: a table to fill is an empty table, header row and separator only, outside comments, with a short comment above; a filled-in example table may sit in a comment), `.claude/template/context/features/YYYYMMDD_HHMMPGGMM_featureName/spec.md` (section 9: short comment and empty table `ID | Question | Affects | Status | Answer`), `.claude/template/context/constitution/roadmap.md` (Phases: broken comment fixed; guidance and 3-row example in one comment; empty table `# | Phase | Goal | Status`; placeholder row and extra blank lines removed), `.claude/commands/onboard.md` (step 3.2: under a table, keep its header row and add one row per item)
- Synced: `.claude/CLAUDE.md` (layout note for `rules/templates.md` names the new rule), `.claude/README.md` (rules table row for `templates.md`, both languages)
- Open: none
