# Drift fixes after the event log hook
- Date: 2026-12-01 16:09 GMT+07:00
- Request: `/drift` after `log-agent-events-with-hook`; the user approved three fixes: make the event.jsonl deny rules match from any working folder, delete the leftover empty skill folder, and put the shebang of `protect-env.sh` on line 1.
- Changed: `.claude/settings.json` (deny rules `Edit(.claude/change-summary/event.jsonl)` and `Write(...)` → `Edit(**/.claude/change-summary/event.jsonl)` and `Write(**/.claude/change-summary/event.jsonl)`, so they match whatever the current folder is), `.claude/skills/project-onboarding/` (deleted: empty, untracked, not in the layout), `.claude/hooks/protect-env.sh` (`#!/bin/sh` moved to line 1, the `#deny reading ...` comment to line 2)
- Synced: none (`.claude/CLAUDE.md` and `.claude/README.md` do not name the rule pattern or `project-onboarding`)
- Open: none
