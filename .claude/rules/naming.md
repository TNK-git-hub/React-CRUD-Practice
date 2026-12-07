# Naming

The only place that defines how the harness names things. Commands, skills, the README and
`CLAUDE.md` point here instead of repeating it; read this file before naming a file or folder.

## Time-stamped names

Form: `YYYYMMDD_HHMMPGGMM_` (written `<ts>_` elsewhere; `<ts>` alone is the part without the
trailing `_`, as in the `ts` field of `change-summary/*.jsonl`).

- `YYYYMMDD` = date.
- `HHMM` = 24-hour local time.
- `P` or `M` = plus or minus GMT.
- `GGMM` = the offset from GMT as 4 digits: hours, then minutes.

Take all of it from the system clock with `date +"%Y%m%d %H%M %z"`, e.g.
`20261130 1725 +0700` → `20261130_1725P0700`.

Examples: `20261130_1645P0700_` (GMT+7), `20261130_1645M0500_` (GMT-5),
`20261130_1645P0530_` (GMT+5:30), `20261130_1645P0000_` (GMT+0).

In templates and folder trees the literal placeholder `YYYYMMDD_HHMMPGGMM_` stands for it.

## Short names

A short name is a few lowercase words in kebab-case, e.g. `add-harness-mod`,
`product-review`.

## Feature versions

A feature's version is `<major>.<minor>` (e.g. `1.0`, `1.1`, `2.0`). A new feature starts at
`1.0`. `/feature-change` on an Implemented feature raises it: major (minor back to `0`) when
the change alters or removes behaviour or a contract of the earlier version, minor when it
adds or fixes something smaller. `v<version>` is the version with a leading `v`, e.g. `v1.0`.

## Names in use

| What | Name | Example |
| --- | --- | --- |
| Feature folder | `.claude/context/features/<ts>_<featureName>/` | `20261130_1645P0700_product-review/` |
| Archived feature folder | `.claude/archive/features/<ts>_<featureName>/` (the same name it had in `context/features/`) | `20261130_1645P0700_product-review/` |
| Feature version snapshot | `.claude/context/features/<ts>_<featureName>/versions/v<version>/` (the version the files had before the change) | `versions/v1.0/` |
| Harness log | `.claude/archive/log/harness/<ts>_<short-name>.md` | `20261130_1430P0700_add-harness-mod.md` |

`featureName` is the feature's short name. The archive entry for a line in
`change-summary/harness.jsonl` is named `ts` + `_` + `name` + `.md`.
