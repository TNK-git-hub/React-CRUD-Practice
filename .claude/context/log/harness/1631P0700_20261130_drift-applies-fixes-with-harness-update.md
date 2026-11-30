# Make /drift apply its fixes through the harness-update skill
- Date: 2026-11-30 16:31
- Request: `/drift` on the uncommitted fixes from 1616; the user chose to fix D1 (the `/drift` description should mention that the chosen fixes are applied and logged) and D2 (`/drift` should apply its fixes through `harness-update`, so the rule "every harness change follows `harness-update`" holds).
- Changed: `.claude/commands/drift.md` (description says the chosen fixes go through harness-update, which logs them; step 4 invokes the `harness-update` skill with the chosen fixes instead of writing the log itself, and writes no log when no fix was chosen; report names the log the skill wrote; `Skill` added to allowed-tools)
- Synced: `.claude/CLAUDE.md` (`log/harness/` layout line and the Context entry: logs are written by harness-update, also when `/drift` applies fixes through it; `/drift` layout comment: applies the chosen fixes with the harness-update skill)
- Open: `docs/BaseHarness.drawio` still has no cells for `/harness-mod`, `template/log/`, or `context/log/` (needs new shapes)
