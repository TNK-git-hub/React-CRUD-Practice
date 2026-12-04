# Name the change-summary line where commands describe the harness log (drift fixes after C19)
- Date: 2026-12-01 14:20 GMT+07:00
- Request: `/drift` after C19 (logs moved to `.claude/archive/log/`, `.claude/change-summary/` added) found that `/harness-mod`, `/drift`, and the `SKILL.md` comment in the `.claude/CLAUDE.md` layout still said only that `harness-update` writes the harness log; the user approved a plan to also name the line it appends to `change-summary/harness.jsonl`, and skipped the JSON spacing mismatch (compact example in `CLAUDE.md` and `SKILL.md` vs. spaced backfilled lines).
- Changed: `.claude/commands/harness-mod.md` (step 3: the skill also appends its line to `change-summary/harness.jsonl`; report names the log file and its summary line), `.claude/commands/drift.md` (step 4.1: the skill also appends its line to `change-summary/harness.jsonl`; step 4.4: report names the log file and its summary line), `.claude/CLAUDE.md` (layout comment for `harness-update/SKILL.md` names the line in `change-summary/harness.jsonl`)
- Synced: none (`.claude/README.md` already names the summary line in the `harness-update` row and the Mermaid flow)
- Open: none
