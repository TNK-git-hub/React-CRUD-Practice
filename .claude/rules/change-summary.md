---
paths:
  - ".claude/change-summary/**"
---

# Change summary

`.claude/change-summary/` holds the short history: one compact JSON object per line (no
spaces between fields and items, no line breaks inside it), oldest first. Lines are only
appended; old lines are never edited, reordered, or removed. Each file has its template
at `.claude/template/change-summary/<same name>`. `ts` is a timestamp in the form defined in
`.claude/rules/naming.md`.

## harness.jsonl

One line per harness change:
`{"ts":"YYYYMMDD_HHMMPGGMM","name":"<short-name>","changed":["<one item per file>",...]}`

- `ts`, `name` = the parts of the harness log's file name.
- `changed` = the log's `Changed:` line, split per file.
- Appended by the `harness-update` skill right after it writes the log.

## event.jsonl

One line per agent action and per loaded instruction file:
`{"ts":"YYYYMMDD_HHMMPGGMM","ss":"<first 8 chars of session_id>","ag":"<type>","act":"<verb>","path":"<path>","cmd":"<...>"}`

- `ts` = timestamp, `ss` = session, `ag` = agent, `act` = action, `cmd` = command.
- Appended only by `.claude/hooks/log-event.sh` (PostToolUse, successful calls only;
  SessionStart; InstructionsLoaded, every load reason). Never write, edit, or delete it
  yourself. Gitignored by `.claude/.gitignore`, so each machine keeps its own.
- `ag` is the subagent type Claude Code passes to the hook, or `orchestrator` for the main
  session.
- `path` is relative to the project folder (`.` = the project folder); a path under the
  home folder is written as `~/...`; any other path stays absolute.
- `cmd` is present only where the table says so:

| Event / tool | `act` | `path` | `cmd` |
| --- | --- | --- | --- |
| SessionStart (startup, resume, clear, compact) | `session-start` | `.` | the source |
| InstructionsLoaded (CLAUDE.md, rules, `@` imports) | `load` | the loaded file | the load reason (`session_start`, `nested_traversal`, `path_glob_match`, `include`, `compact`) |
| Read / Write / Edit | `read` / `write` / `edit` | the file | — |
| Grep, Glob | `search` | the searched path, else cwd | — |
| Bash | `delete` (first word `rm`), `move` (`mv`), else `bash` | cwd | the command |
| Agent | `spawn` | cwd | the subagent's description |
| Skill | `skill` | `.claude/skills/<name>` | — |
| `mcp__*` | `mcp` | the tool name | — |

## features.jsonl

One line each time a feature reaches a new phase or status:
`{"ts":"YYYYMMDD_HHMMPGGMM","name":"<featureName>","ver":"<version>","phase":"<phase>","status":"<status>"}`

- `ts` = when the line was written (not the feature folder's timestamp).
- `name` = the feature's `featureName`: its folder name in `.claude/context/features/`
  without the leading `<ts>_` (see `.claude/rules/naming.md`); `/feature` keeps it unique.
- `ver` = the **Version** of the feature's `spec.md` (form in `.claude/rules/naming.md`;
  `1.0` if it has none). A line written before `ver` existed counts as `1.0`.
- `phase` = `open` | `change` | `spec` | `plan` | `implement`; `status` = `in-progress` |
  `done` | `cancelled`.
- Appended only by `.claude/hooks/log-feature.sh` (PostToolUse on Write, Edit, Bash), only
  for folders in `.claude/context/features/` (not for the snapshot files in their
  `versions/`), and only when the status differs from the last line of that feature for
  that version and phase (so reruns, resumes and fix rounds add nothing).
  Never write, edit, or delete it yourself. It is committed, like `harness.jsonl`.

| Action | `phase` | `status` |
| --- | --- | --- |
| `spec.md` written or edited for a feature with no line yet | `open` | `done` |
| `spec.md` written or edited with a `ver` the feature has no line for yet (`/feature-change`) | `change` | `in-progress` |
| `spec.md` written or edited with **Status** `Draft` while that `ver`'s last `change` is `cancelled` | `change` | `in-progress` |
| `spec.md` **Status** set to `Approved` while that `ver`'s `change` is `in-progress` | `change` | `done` |
| `spec.md` written or edited with **Status** `Draft` | `spec` | `in-progress` |
| `spec.md` **Status** set to `Approved` | `spec` | `done` |
| `plan.md` written or edited with **Status** `Draft` | `plan` | `in-progress` |
| `plan.md` **Status** set to `Approved` | `plan` | `done` |
| `verify.md` written for a `ver` with no `implement` line yet | `implement` | `in-progress` |
| `spec.md` or `plan.md` **Status** set to `Implemented` | `implement` | `done` |
| Bash `rm` of the feature folder (`/feature` Cancel) | `spec` | `cancelled` |
| Bash `rm` of its `plan.md` (`/feature-plan` Cancel) | `plan` | `cancelled` |
| Bash `rm` of a snapshot folder `versions/v<version>/` (`/feature-change` Cancel; `ver` = the feature's last logged `ver`) | `change` | `cancelled` |

**Status** `In review` adds no line.
