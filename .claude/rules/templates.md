---
paths:
  - ".claude/template/**"
---

# Templates

- `.claude/template/` mirrors what the harness generates in `.claude/context/`,
  `.claude/change-summary/`, and `.claude/archive/`: a file generated at `X` has its
  template at `template/X`.
- Time-stamped names use the literal placeholder `YYYYMMDD_HHMMPGGMM_` (see
  `.claude/rules/naming.md`).
- A part whose format is not decided yet is an empty file or a folder with only
  `.gitkeep`, not a missing template.
- Every harness change (`harness-update`) and every `/drift` run checks the mirror: a
  missing template is added; a template that no longer matches anything generated is
  reported.
- A section that produces a table holds the empty table to fill (header row and separator,
  no data rows) outside any comment, with a short HTML comment above it saying how to fill
  it. A filled-in example table may still sit inside a comment.
- A template may hold a filled-in example (e.g. in an HTML comment); it is an
  illustration, not a definition.
