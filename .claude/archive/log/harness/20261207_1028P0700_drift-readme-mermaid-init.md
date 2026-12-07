# Give the English README flow the same Mermaid init line as the Vietnamese one
- Date: 2026-12-07 10:28 GMT+07:00
- Request: via `/drift`: the Vietnamese Mermaid flow in `.claude/README.md` starts with an init line (no HTML labels, wrapping width 500, Arial font) so labels are not cut off, and the English flow did not; the user chose Fix (add it to the English flow).
- Changed: `.claude/README.md` (EN Mermaid flow: init line `%%{init: {"flowchart": {"htmlLabels": false, "wrappingWidth": 500}, "themeVariables": {"fontFamily": "arial"}} }%%` before `flowchart TD`, as in the VI flow)
- Synced: none
- Open: none
