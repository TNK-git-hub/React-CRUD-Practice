# /feature-plan finds a named feature the way /feature-implement does
- Date: 2026-12-07 09:13 GMT+07:00
- Request: /drift after the uncommitted change of the `/feature-plan` argument-hint from `[featureName or feature folder name]` to `<featureName or feature folder name>`; the user judged that change wrong (the argument stays optional, the picker for an empty argument stays) and approved one fix: match a given name with the same rules as `/feature-implement`, and ask among several exact matches.
- Changed: `.claude/commands/feature-plan.md` (step 1.2: exact match → use it; several exact matches → AskUserQuestion among them; close names → AskUserQuestion among them; none → list the features and stop)
- Synced: none (the user chose not to describe the matching rule in `.claude/CLAUDE.md` or `.claude/README.md`)
- Open: `.claude/commands/feature-plan.md:3` argument-hint still says `<featureName or feature folder name>`; the user judged it wrong, to revert to `[featureName or feature folder name]`
