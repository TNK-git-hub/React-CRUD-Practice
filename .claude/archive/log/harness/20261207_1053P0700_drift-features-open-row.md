# Drift fix: the open row of the features.jsonl table also counts an edit of spec.md
- Date: 2026-12-07 10:53 GMT+07:00
- Request: `/drift` fix: `rules/change-summary.md` said `open done` is logged when `spec.md` is written for a feature with no line yet, but `hooks/log-feature.sh` does it on Write and Edit.
- Changed: `.claude/rules/change-summary.md` (features.jsonl table, first row: "written or edited" instead of "written")
- Synced: none
- Open: the `verify.md` row of the same table still says "written", while the hook also counts an Edit of it; not part of this fix.
