# harness-update applies an approved plan without asking again (drift fix)
- Date: 2026-12-01 13:18 GMT+07:00
- Request: `/drift` after C15 (Q&A, conflict check and plan approval in `/harness-mod` and `/drift`) found that `harness-update` step 1 could still ask again or settle open points; the user approved the fix so that an approved plan is applied as is, with its open points untouched.
- Changed: `.claude/skills/harness-update/SKILL.md` (step 1: when `/harness-mod` or `/drift` passes an approved plan, apply it without asking again and do not touch its open points; ask only when the skill is used directly and the request is unclear or not agreed)
- Synced: none (`.claude/CLAUDE.md` and `.claude/README.md` describe the skill at a level this change does not affect)
- Open: none
