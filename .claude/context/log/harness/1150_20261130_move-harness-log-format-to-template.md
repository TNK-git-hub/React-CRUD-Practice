# Move the harness log format into a template
- Date: 2026-11-30 11:50
- Request: move the example file in `log/harness/` into the template folder, so the real folder holds only `.gitkeep`; template has placeholder hints plus the real log as a commented example; keep `.gitkeep` always; log this change.
- Changed: `.claude/template/log/harness/HHMM_YYYYMMDD_short-name.md` (new: hints plus the old `1140_20261130_add-harness-mod-and-harness-log.md` as an HTML comment example), `.claude/context/log/harness/1140_20261130_add-harness-mod-and-harness-log.md` (deleted), `.claude/context/log/harness/.gitkeep` (restored)
- Synced: `.claude/skills/harness-update/SKILL.md` (step 4 reads the format from the template instead of embedding it; always keeps `.gitkeep`), `.claude/CLAUDE.md` (layout lists `template/log/harness/`; `context/log/harness/` points to the template and keeps `.gitkeep`)
- Open: `docs/BaseHarness.drawio` has no `template/log/` cell (diagram left as is); `/drift` still applies fixes without writing a harness log
