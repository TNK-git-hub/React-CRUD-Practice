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

Empty; its format and which commands write it are not decided yet.
