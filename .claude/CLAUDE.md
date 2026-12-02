# Base Harness — Spec-Driven Development (SDD)

## Purpose

This repository builds a **reusable harness for Spec-Driven Development (SDD)**.
The harness will be copied into, or applied to, many different software projects, so it
must stay generic: it should not depend on any particular product, language, framework,
or tech stack.

In SDD, work on product code starts from a written specification; code is derived from
and traceable to that spec.

## Current state

The folder layout below is the source of truth for structure. `.claude/README.md` repeats
it, with the commands, skills, and flow, for people to read; when the two differ, update
the README to match this file, never the other way round:

```
.claude/
  CLAUDE.md
  README.md              # harness overview, Vietnamese then English: tables of commands and skills, current flow as a Mermaid diagram, folder structure
  .gitignore             # ignores change-summary/event.jsonl (each machine writes its own)
  settings.json          # project permissions: denies reading .env files (common names, any folder) and Edit/Write of change-summary/event.jsonl; runs hooks/protect-env.sh and hooks/log-event.sh (PostToolUse, SessionStart, InstructionsLoaded)
  hooks/
    protect-env.sh       # PreToolUse hook on Read: blocks .env and every .env.* except .env.example (needs jq)
    log-event.sh         # PostToolUse (Read|Write|Edit|Bash|Grep|Glob|Agent|Skill|mcp__.*), SessionStart and InstructionsLoaded hook: appends one line per action and per loaded instruction file to change-summary/event.jsonl (needs jq)
  context/
    constitution/        # generated: mission.md, techstack.md, roadmap.md (.gitkeep for now)
    features/            # one folder per feature (YYYYMMDD_HHMMPGGMM_featureName/, e.g. 20261130_1645P0700_product-review/): spec.md, later plan.md and more (.gitkeep for now)
  change-summary/        # short history, read first; one JSON object per line, old lines never edited
    harness.jsonl        # one line per harness change: {"ts","name","changed":[...]}, appended by the harness-update skill
    features.jsonl       # empty; format and writer not decided yet
    event.jsonl          # one line per agent action and per loaded instruction file: {"ts","ss","ag","act","path"[,"cmd"]}, appended only by hooks/log-event.sh; gitignored
  archive/               # detailed history; open only the entry you need, never read it all
    log/
      harness/           # one file per harness change (YYYYMMDD_HHMMPGGMM_<short-name>.md), written by the harness-update skill, also when /drift applies fixes (.gitkeep always kept)
      event/             # tracks what work is being done, e.g. onboard, a feature (.gitkeep for now)
  template/              # mirrors the paths of what the harness generates: a file generated at X has its template at template/X
    context/
      constitution/      # templates: mission.md, techstack.md, roadmap.md
      features/
        YYYYMMDD_HHMMPGGMM_featureName/  # feature spec template: spec.md (name form: see "Context" below; YYYYMMDD = spec date, featureName = the feature's short name)
    change-summary/
      harness.jsonl      # one placeholder line in the format of change-summary/harness.jsonl
      features.jsonl     # empty; format not decided yet
      event.jsonl        # one placeholder line in the format of change-summary/event.jsonl
    archive/
      log/
        harness/
          YYYYMMDD_HHMMPGGMM_short-name.md  # harness log template: placeholder lines, plus a filled-in example in an HTML comment
        event/           # .gitkeep only; log format not decided yet
  commands/
    onboard.md           # /onboard: creates the constitution from the templates
    drift.md             # /drift: finds spots missed when the harness was changed, asks what to fix (Q&A round, then a conflict-check round), shows a plan for Approve/Revise/Cancel, applies the approved fixes with the harness-update skill
    harness-mod.md       # /harness-mod <changes>: Q&A round, then a conflict-check round (one follow-up), shows a step-by-step plan for Approve/Revise/Cancel, applies the approved plan with the harness-update skill
  skills/
    harness-update/
      SKILL.md           # used on every harness change: re-checks the harness, syncs related spots (e.g. this layout), and writes the harness log and its line in change-summary/harness.jsonl
docs/
  requirements/          # the developer puts the customer's requirements here
```

The workflow is still being defined. It has two entry cases: a greenfield
project (a person provides the initial software requirements) and a brownfield project
(a person provides the customer's existing repository). The constitution templates are
written (headings plus a `- ` bullet under each saying what to fill in; `mission.md` and
`roadmap.md` still use HTML comments until they are converted; the roadmap is a
phase table with a status column). A feature spec template is written at
`template/context/features/YYYYMMDD_HHMMPGGMM_featureName/spec.md` (sections: context, goals, non-goals, user stories US-n,
functional FR-n and non-functional NFR-n requirements, acceptance criteria AC-n in
Given/When/Then, edge cases). Filled-in specs are stored in
`context/features/YYYYMMDD_HHMMPGGMM_featureName/spec.md`; which command creates them is not decided yet. A harness log template is written at
`template/archive/log/harness/YYYYMMDD_HHMMPGGMM_short-name.md` (placeholder lines plus a filled-in
example in an HTML comment). `/onboard` creates the constitution: it detects greenfield (no project code, a root `README.md`
alone does not count; reads `docs/requirements/` and the root `README.md`) or brownfield (reads all of the existing source code, plus
`docs/requirements/` if it has files and the root `README.md` if there is one), fills the templates, and
asks the user with AskUserQuestion when information is missing.

## Context

Claude's project context lives in three places inside `.claude/`, all in the repository,
so they are versioned and reused together with the harness:

- `.claude/context/` — the working context, including the constitution: read it as needed.
- `.claude/change-summary/` — the short history of changes: read it first when you need
  to know what changed.
- `.claude/archive/` — the detailed history: never read it all; open only the one entry
  whose details you need (its file name is the summary line's `ts` + `_` + `name`).

Time-stamped names use `YYYYMMDD_HHMMPGGMM_`: YYYYMMDD = date, HHMM = 24-hour local time,
P or M = plus or minus GMT, GGMM = the offset from GMT as 4 digits (hours, minutes), all
taken from the system clock (`date +"%Y%m%d %H%M %z"`). E.g. `20261130_1645P0700_` (GMT+7),
`20261130_1645M0500_` (GMT-5), `20261130_1645P0530_` (GMT+5:30), `20261130_1645P0000_` (GMT+0).

- `context/constitution/` — non-negotiable project principles (mission, tech stack, roadmap),
  generated from `template/context/constitution/`; overrides everything else.
- `context/features/` — one folder per feature (`YYYYMMDD_HHMMPGGMM_featureName/`, e.g.
  `20261130_1645P0700_product-review/`), holding its `spec.md` and later `plan.md` and other files.
- `change-summary/harness.jsonl` — one line per harness change, oldest first:
  `{"ts":"YYYYMMDD_HHMMPGGMM","name":"<short-name>","changed":["<one item per file>",...]}`;
  `ts` = timestamp; `changed` repeats the log's `Changed:` line split per file. Appended by the `harness-update`
  skill right after it writes the log, in the form of `template/change-summary/harness.jsonl`
  (compact JSON, no spaces between fields and items); old lines are never edited.
- `change-summary/event.jsonl` — one line per agent action (and per loaded instruction file), oldest first, in the form of
  `template/change-summary/event.jsonl` (compact JSON):
  `{"ts":"YYYYMMDD_HHMMPGGMM","ss":"<first 8 chars of session_id>","ag":"<type>","act":"<verb>","path":"<path>","cmd":"<...>"}`
  (`ts` = timestamp, `ss` = session, `ag` = agent, `act` = action, `cmd` = command).
  Appended only by `hooks/log-event.sh` (PostToolUse, successful calls only; SessionStart;
  InstructionsLoaded, every load reason);
  gitignored by `.claude/.gitignore`, so each machine keeps its own. `ag` is the subagent
  type Claude Code passes to the hook, or `orchestrator` for the main session. `path` is
  relative to the project folder (`.` = the project folder); a path under the home folder is
  written as `~/...`, any other path stays absolute. `cmd` is present only where noted:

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
- `change-summary/features.jsonl` — empty; its format and which commands write it are not
  decided yet.
- `archive/log/harness/` — record of changes to the harness itself: one file per change,
  `YYYYMMDD_HHMMPGGMM_<short-name>.md`, written by the `harness-update` skill (also when `/drift` applies fixes through it) from
  `template/archive/log/harness/YYYYMMDD_HHMMPGGMM_short-name.md`. The folder always keeps its `.gitkeep`.
  Logs are never edited afterwards and keep the old names they recorded.
- `archive/log/event/` — record of the work being done (for example `onboard`, a feature).
  Its log file format and which commands write it are not decided yet.

Rules:
- Save new project knowledge in `.claude/context/` (history goes to `change-summary/` and
  `archive/` as described above; nowhere else), one fact/topic per file.
- Update an existing file instead of creating a duplicate; remove context that is wrong.
- Change the constitution only when the user explicitly asks.

## Rules for Claude

- Do not assume a folder layout, workflow, command set, or file format that has not been
  agreed with the user. When something is undecided, propose options and ask.
- Keep everything stack-agnostic and reusable across projects; flag anything that would
  tie the harness to one specific project or technology.
- Update this file as decisions are made, so it only describes what is actually known.
- From the moment a session opens, the `hooks/log-event.sh` hook logs every action you take
  to `change-summary/event.jsonl` (see "Context"). Never write, edit, or delete that file
  yourself (Edit and Write of it are denied in `settings.json`). To know what was done in a
  session, read it and filter by `ss`. Instruction files loaded into context (this
  file, other `CLAUDE.md` files, rules, `@` imports) appear as `load` lines; what is loaded
  without a hook (the system prompt, skill descriptions, MCP server instructions, auto
  memory) does not appear.
- On every change to the harness, follow the `harness-update` skill: after the change, check
  the whole harness once, update every spot that must stay in sync, then write the harness log
  and its line in `change-summary/harness.jsonl`.
- `.claude/template/` mirrors what the harness generates in `context/`, `change-summary/`,
  and `archive/`: a file generated at `X` has its template at `template/X`. Every harness
  change (`harness-update`) and every `/drift` run checks this and adds a missing template;
  parts whose format is not decided yet are an empty file or a folder with only `.gitkeep`.
