# Add archive/features/ for feature folders confirmed done
- Date: 2026-12-02 10:05 GMT+07:00
- Request: add a folder `archive/features/` to the archive, to keep features that are confirmed done; a whole feature folder is moved there with the same name; its template is a sample `YYYYMMDD_HHMMPGGMM_featureName/` folder holding only `.gitkeep`.
- Changed: `.claude/archive/features/.gitkeep` (new), `.claude/template/archive/features/YYYYMMDD_HHMMPGGMM_featureName/.gitkeep` (new)
- Synced: `.claude/rules/naming.md` (new "Archived feature folder" row: same name as in `context/features/`), `.claude/CLAUDE.md` (layout lists both new folders; "Context" bullet for `archive/features/`; `context/features/` holds features not yet archived), `.claude/README.md` (both languages: folder tree, dashed Mermaid node Feature → `archive/features/`)
- Open: how a feature is confirmed done, and which command archives it
