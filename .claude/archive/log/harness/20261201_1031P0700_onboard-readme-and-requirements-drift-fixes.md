# /onboard: a lone root README.md stays greenfield; brownfield also reads docs/requirements/ (drift fixes)
- Date: 2026-12-01 10:31 GMT+07:00
- Request: `/drift` after moving the harness README into `.claude/` found that (1) a new project whose only file is a root `README.md` was detected as brownfield, and (2) `.claude/CLAUDE.md` said brownfield `/onboard` also reads `docs/requirements/`, but `onboard.md` did not; the user chose to treat a lone root `README.md` as greenfield (read with `docs/requirements/`) and to make brownfield read `docs/requirements/` too.
- Changed: `.claude/commands/onboard.md` (step 2: a root `README.md` alone is not project code; brownfield also reads `docs/requirements/` except `README.md`; greenfield also reads the root `README.md`)
- Synced: `.claude/CLAUDE.md` (`/onboard` summary: greenfield ignores a lone root `README.md` and reads it; brownfield reads the root `README.md` if there is one)
- Open: empty untracked folders `.claude/skills/project-onboarding/` and `docs/harness-docs/` are not in the layout; the user chose to leave them.
