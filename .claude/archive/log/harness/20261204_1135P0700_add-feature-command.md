# Add /feature and the spec-reviewer subagent
- Date: 2026-12-04 11:35 GMT+07:00
- Request: add `/feature <description>`: the main session reads the constitution and `docs/requirements/`, asks the user what is missing, writes `context/features/<ts>_<featureName>/spec.md` from the template, has a `spec-reviewer` subagent (own context, reads only the spec and the constitution) review it, fixes the findings, then asks Approve/Revise/Cancel; add `.claude/agents/spec-reviewer.md`.
- Changed: `.claude/commands/feature.md` (new), `.claude/agents/spec-reviewer.md` (new)
- Synced: `.claude/CLAUDE.md` (layout lists `feature.md` and `agents/`; specs are created by `/feature`), `.claude/README.md` (commands and new agents tables, Mermaid flow, folder trees, VI and EN), `.claude/skills/harness-update/SKILL.md` and `.claude/commands/drift.md` (checks cover agents in `.claude/agents/`)
- Open: format and writer of `change-summary/features.jsonl`; which command sets a spec's Status to Implemented
