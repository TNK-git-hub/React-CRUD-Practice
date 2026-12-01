# /onboard no longer reads README.md as project context (drift fix)
- Date: 2026-12-01 10:11 GMT+07:00
- Request: `/drift` after the README rewrite found that `/onboard` (brownfield) still said "Also read `README.md` if there is any context", although `README.md` is now the harness overview; the user chose to fix it so `README.md` is not read as project context.
- Changed: `.claude/commands/onboard.md` (brownfield step: "Do not read `README.md` as project context: it is the harness overview.")
- Synced: none (`.claude/CLAUDE.md` and the README `/onboard` row do not mention reading `README.md`)
- Open: `.claude/CLAUDE.md` says brownfield `/onboard` also reads `docs/requirements/` if it has files, but the brownfield step in `onboard.md` does not say so; this mismatch predates this change and was left as is.
