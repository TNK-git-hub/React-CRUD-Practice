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
it, with the commands, agents, skills, and flow, for people to read; when the two differ, update
the README to match this file, never the other way round:

```
.claude/
  CLAUDE.md
  README.md              # harness overview, Vietnamese then English: tables of commands, agents, skills and rules, current flow as a Mermaid diagram drawn with the conventions of docs/diagram/ai-native-workflow.drawio (each user decision marked as a 👤 HUMAN Gate), folder structure
  .gitignore             # ignores change-summary/event.jsonl (each machine writes its own)
  settings.json          # project permissions: denies reading .env files (common names, any folder) and Edit/Write of change-summary/event.jsonl and change-summary/features.jsonl; runs hooks/protect-env.sh, hooks/log-event.sh (PostToolUse, SessionStart, InstructionsLoaded) and hooks/log-feature.sh (PostToolUse)
  hooks/
    protect-env.sh       # PreToolUse hook on Read: blocks .env and every .env.* except .env.example (needs jq)
    log-event.sh         # PostToolUse (Read|Write|Edit|Bash|Grep|Glob|Agent|Skill|mcp__.*), SessionStart and InstructionsLoaded hook: appends one line per action and per loaded instruction file to change-summary/event.jsonl (needs jq)
    log-feature.sh       # PostToolUse (Write|Edit|Bash) hook: appends one line to change-summary/features.jsonl when a feature in context/features/ reaches a new phase or status, with the spec.md Version as ver, read from the Status and Version of spec.md/plan.md, the first verify.md of a version, or rm on Cancel (feature folder, plan.md, versions/v<version>/) (needs jq)
  rules/                 # Claude Code rules: conventions defined once; commands and skills point here
    naming.md            # always loaded: the only definition of time-stamped names, short names, feature versions (major.minor), feature folder, version snapshot and harness log names
    change-summary.md    # paths: .claude/change-summary/** — format of the .jsonl files, compact JSON, append-only, event.jsonl act/path/cmd table, features.jsonl action → phase/status table
    templates.md         # paths: .claude/template/** — template/X mirror rule, undecided parts = empty file or .gitkeep, tables to fill = empty table (header row) outside comments
    constitution.md      # paths: .claude/context/constitution/** — the constitution overrides everything; change it only when the user explicitly asks
  context/
    constitution/        # generated: mission.md, techstack.md, roadmap.md (.gitkeep for now)
    features/            # one folder per feature (YYYYMMDD_HHMMPGGMM_featureName/, e.g. 20261130_1645P0700_product-review/): spec.md, plan.md, tasks.md, verify.md, versions/v<version>/ (snapshots of the files before each /feature-change of an Implemented feature), later more (.gitkeep for now)
  change-summary/        # short history, read first; one JSON object per line, old lines never edited
    harness.jsonl        # one line per harness change: {"ts","name","changed":[...]}, appended by the harness-update skill
    features.jsonl       # one line per new phase or status of a feature: {"ts","name","ver","phase","status"} (ver = spec.md Version, phase open|change|spec|plan|implement, status in-progress|done|cancelled), appended only by hooks/log-feature.sh; committed
    event.jsonl          # one line per agent action and per loaded instruction file: {"ts","ss","ag","act","path"[,"cmd"]}, appended only by hooks/log-event.sh; gitignored
  archive/               # detailed history; open only the entry you need, never read it all
    features/            # feature folders confirmed done, moved whole from context/features/ with the same name (.gitkeep always kept)
    log/
      harness/           # one file per harness change (YYYYMMDD_HHMMPGGMM_<short-name>.md), written by the harness-update skill, also when /drift applies fixes (.gitkeep always kept)
      event/             # tracks what work is being done, e.g. onboard, a feature (.gitkeep for now)
  template/              # mirrors the paths of what the harness generates: a file generated at X has its template at template/X
    context/
      constitution/      # templates: mission.md, techstack.md, roadmap.md
      features/
        YYYYMMDD_HHMMPGGMM_featureName/  # feature templates: spec.md (Version in the header, Version history table), plan.md (Version in the header; approach, scope, contracts, test strategy and traceability tables, risks, assumptions, Definition of Done), tasks.md (task table, strict TDD, setup tasks, Version column, Status Todo | Done), verify.md (header with Version, Result, Baseline, Checks table, Traceability, Definition of Done table, Files outside tasks, Findings), versions/ (.gitkeep only: a snapshot holds copies of these files) (name form: see rules/naming.md)
    change-summary/
      harness.jsonl      # one placeholder line in the format of change-summary/harness.jsonl
      features.jsonl     # one placeholder line in the format of change-summary/features.jsonl
      event.jsonl        # one placeholder line in the format of change-summary/event.jsonl
    archive/
      features/
        YYYYMMDD_HHMMPGGMM_featureName/  # .gitkeep only: an archived feature folder holds what its context/features/ folder held
      log/
        harness/
          YYYYMMDD_HHMMPGGMM_short-name.md  # harness log template: placeholder lines, plus a filled-in example in an HTML comment
        event/           # .gitkeep only; log format not decided yet
  commands/
    onboard.md           # /onboard: creates the constitution from the templates
    feature.md           # /feature <description>: Q&A (featureName not used by another feature folder, active or archived), writes context/features/<ts>_<featureName>/spec.md from the template (Draft), has the spec-reviewer subagent review it (In review), fixes the findings, then Approve (Approved)/Revise (review again)/Cancel (deletes the folder)
    feature-change.md    # /feature-change <featureName> <change>: for an Approved spec (version unchanged, earlier content kept to restore on Cancel) or an Implemented one (AI proposes major/minor and the Note, the user confirms; copies spec/plan/tasks/verify to versions/v<earlier version>/); Q&A, edits spec.md (Draft, new Version and Version history row), spec-reviewer review (In review), then Approve (Approved; plan.md back to Draft for a delta update by /feature-plan)/Revise/Cancel (restores the snapshot or the kept content); resumes an interrupted change (Draft or In review with a plan.md or a snapshot) from the review, where Cancel restores nothing
    drift.md             # /drift: finds spots missed when the harness was changed, asks what to fix (Q&A round, then a conflict-check round), shows a plan for Approve/Revise/Cancel, applies the approved fixes with the harness-update skill
    feature-plan.md      # /feature-plan [featureName]: for an Approved spec; after /feature-change, a delta update (only what the changed IDs need: new or changed tasks Todo with the new Version, other tasks kept, Done ones included); asks its Open OQs (answered → spec updated, stays Approved; left open → plan Assumptions), Q&A (Owner proposed from the spec), brownfield codebase-scan with a scope, writes plan.md and tasks.md from the templates (Draft), has the plan-reviewer subagent review them (In review), fixes the findings, then Approve (Approved)/Revise/Cancel (deletes them, or restores the earlier plan)
    feature-implement.md # /feature-implement <featureName>: required argument (exact match, or AskUserQuestion among close names, else lists features and stops); for an Approved spec and plan; writes verify.md from the template with the Baseline (git status) on the first run of each spec Version, kept on resume; runs the Todo tasks one at a time by Depends (test-writer or coder subagent), checks each result and the files changed (git status before/after; outside the task's Files and .claude/ = error), sets Status Done; on an error asks Retry/Stop; then the verifier subagent, report written to verify.md; PASS → Accept (spec and plan Implemented)/Stop; FAIL → Fix (tasks named by findings back to Todo, coder rerun, verify again)/Stop; never commits
    harness-mod.md       # /harness-mod <changes>: Q&A round, then a conflict-check round (one follow-up), shows a step-by-step plan for Approve/Revise/Cancel, applies the approved plan with the harness-update skill
  agents/
    spec-reviewer.md     # subagent used by /feature and /feature-change: reads only one spec.md and the constitution, read-only; returns findings (constitution conflicts, FR without AC, untestable AC/NFR, ambiguity as suggested OQ-n, IDs, empty sections, Version and its Version history row)
    test-writer.md       # subagent used by /feature-implement: writes the tests of one test-writer task (only its Files; each test name starts with its AC ID), from plan.md Interfaces and contracts; run-checks must show the new or changed tests FAIL for the expected reason (older tests may PASS; a task that only removes tests: the tests left PASS; fixes its tests at most 3 runs; a new test that PASSes before its code → reports back); returns READY | PASSED-EARLY | STUCK; never changes a Status
    coder.md             # subagent used by /feature-implement: writes the code of one coder task (only its Files, never a test file) until run-checks shows its tests PASS (the whole suite when those test files were removed), or a setup task (Refs = setup) until its Done when; at most 3 checks, then keeps its changes and reports STUCK; returns DONE | STUCK; never changes a Status
    verifier.md          # subagent used by /feature-implement, edits no file: run-checks test/lint/build on the whole project, trace-check after-code, plan Definition of Done, files changed since verify.md Baseline outside every task's Files (not under .claude/); returns a report in the verify.md format with Result PASS | FAIL
    plan-reviewer.md     # subagent used by /feature-plan: reads only one feature's spec.md, plan.md, tasks.md and the constitution, read-only; returns findings (constitution conflicts, traceability gaps from the trace-check skill in before-code mode, NFR without a measure, strict TDD order, parallel tasks sharing files, vague contracts, Open OQs missing from Assumptions, plan Version = spec Version and a task for each Changed ID above 1.0, IDs, empty sections)
  skills/
    codebase-scan/
      SKILL.md           # used by /onboard (brownfield, whole project) and /feature-plan (brownfield, a scope of keywords/modules plus files one import level away): reads all project code in scope (skips generated/third-party files and .env), returns stack, build/test/lint/format commands (also test one file, lint/format check-only; never run), modules and entry points in a fixed format; writes no file; hidden from the / menu
    run-checks/
      SKILL.md           # used by the test-writer, coder and verifier agents: runs the exact test/lint/build/format command from techstack.md → Tooling (test one file for a scope; never guesses a command, never adds --write/--fix), reports files changed by the run, returns a fixed-format result (PASS | FAIL | NO-COMMAND, counts, at most 20 failures, no full log); hidden from the / menu
    trace-check/
      SKILL.md           # used by plan-reviewer (before-code) and the verifier agent (after-code): reads only one feature's spec.md, plan.md, tasks.md (after-code: Glob for test files), skipping spec IDs marked Removed in <version>; checks AC → Test strategy, US/FR/NFR → Traceability tasks and test files, tasks exist, task Refs → spec IDs (or setup), test files ↔ test-writer task Files; after-code also test files exist and tasks Done; returns mode, OK link count and a GAPS list; runs no command; hidden from the / menu
    harness-update/
      SKILL.md           # used on every harness change: re-checks the harness, syncs related spots (e.g. this layout), and writes the harness log and its line in change-summary/harness.jsonl; hidden from the / menu
docs/
  diagram/
    ai-native-workflow.drawio  # hand drawing of the workflow: the README Mermaid flow uses its drawing conventions (shapes, colors); its content follows the commands
  requirements/          # the developer puts the customer's requirements here
```

The workflow is still being defined. It has two entry cases: a greenfield
project (a person provides the initial software requirements) and a brownfield project
(a person provides the customer's existing repository). The constitution templates are
written (headings plus a `- ` bullet under each saying what to fill in; `mission.md` and
`roadmap.md` still use HTML comments until they are converted, except that the hint above a
table stays an HTML comment (see `rules/templates.md`); the roadmap is a
phase table with a status column). A feature spec template is written at
`template/context/features/YYYYMMDD_HHMMPGGMM_featureName/spec.md` (sections: context, goals, non-goals, user stories US-n,
functional FR-n and non-functional NFR-n requirements, acceptance criteria AC-n in
Given/When/Then, edge cases, open questions OQ-n (table with status), version history (table); **Version** in the header).
Filled-in specs are stored in
`context/features/YYYYMMDD_HHMMPGGMM_featureName/spec.md`, created by `/feature` (stops if there is no constitution; the
user confirms the proposed `featureName`, which no other feature folder, active or archived, uses, and gives the Owner; the spec moves Draft → In review → Approved, and to
Implemented through `/feature-implement`). Plan templates are written next to it: `plan.md` (technical
approach, scope of change, interfaces and contracts, test strategy and traceability tables,
risks and rollback, assumptions, Definition of Done) and `tasks.md` (one task table, strict
TDD: each `coder` task follows the `test-writer` task that writes its tests, except a setup
task (Refs = `setup`, e.g. the project skeleton of a greenfield project) whose Done when is a
Tooling command that runs; each test's name starts with its AC ID; Status `Todo | Done`).
`/feature-plan` writes them for a feature whose spec is Approved and moves the plan
Draft → In review → Approved (then Implemented through `/feature-implement`). The tasks are implemented by the `test-writer` and `coder`
subagents and checked by the `verifier` subagent (read-only), whose report goes into
`verify.md` (template next to the plan templates; its Baseline is the `git status` recorded
when the implementation starts). The agents never change a task's Status: `/feature-implement
<featureName>` does; it runs the tasks one at a time, stops to ask only on an error, writes the
verifier's report into `verify.md`, and when the result is PASS and the user accepts, sets the
spec and the plan to Implemented. It never commits. A feature whose spec is Approved or Implemented is changed from its spec
with `/feature-change <featureName> <change>`. Each feature has a version, `major.minor`
(see `rules/naming.md`), starting at 1.0, in the spec header with a Version history table
(Version, Date, Note, Changed IDs). A change to an Implemented feature raises it (the AI
proposes major or minor and the Note, the user confirms) and first copies spec.md, plan.md,
tasks.md and verify.md into `versions/v<earlier version>/` in the feature folder; a change to
an Approved spec keeps the version. When the changed spec is Approved, an existing plan goes
back to Draft and `/feature-plan` updates it as a delta: only what the changed IDs need,
new or changed tasks `Todo` with the new Version, the other tasks kept as they are.
`/feature-implement` then writes a new `verify.md` (new Baseline) for a new version, runs
the `Todo` tasks, and the verifier checks the whole feature. Once a feature is confirmed
done, its whole folder is moved to `archive/features/` with the same name; how "done" is
confirmed and which command archives it are not decided yet. A harness log template is written at
`template/archive/log/harness/YYYYMMDD_HHMMPGGMM_short-name.md` (placeholder lines plus a filled-in
example in an HTML comment). `/onboard` creates the constitution: it detects greenfield (no project code, a root `README.md`
alone does not count; reads `docs/requirements/` and the root `README.md`) or brownfield (reads all of the existing source code through the `codebase-scan` skill, plus
`docs/requirements/` if it has files and the root `README.md` if there is one), fills the templates, and
asks the user with AskUserQuestion when information is missing.

## Context

Claude's project context lives in three places inside `.claude/`, all in the repository,
so they are versioned and reused together with the harness:

- `.claude/context/` — the working context, including the constitution: read it as needed.
- `.claude/change-summary/` — the short history of changes: read it first when you need
  to know what changed.
- `.claude/archive/` — the detailed history: never read it all; open only the one entry
  whose details you need (for a harness log, its file name is the summary line's `ts` + `_`
  + `name`; an archived feature keeps its feature folder name).

Names (time-stamped names, short names, feature folders, harness logs) are defined only in
`rules/naming.md`; formats and rules per folder are in the rules named below.

- `context/constitution/` — non-negotiable project principles (mission, tech stack, roadmap);
  the constitution overrides everything else; see `rules/constitution.md`.
- `context/features/` — one folder per feature not yet archived, holding its `spec.md`,
  `plan.md`, `tasks.md`, `verify.md`, `versions/v<version>/` (the files of each earlier
  version, see `rules/naming.md`), and later other files.
- `change-summary/harness.jsonl` — one line per harness change, appended by the
  `harness-update` skill; format in `rules/change-summary.md`.
- `change-summary/event.jsonl` — one line per agent action and per loaded instruction file,
  appended only by `hooks/log-event.sh`; gitignored; format in `rules/change-summary.md`.
- `change-summary/features.jsonl` — one line each time a feature reaches a new phase
  (`open`, `change`, `spec`, `plan`, `implement`) or status (`in-progress`, `done`, `cancelled`)
  for a version (`ver`),
  appended only by `hooks/log-feature.sh`; committed; format in `rules/change-summary.md`.
- `archive/log/harness/` — one file per harness change, written by the `harness-update`
  skill (also when `/drift` applies fixes through it) from its template; never edited
  afterwards; the folder always keeps its `.gitkeep`.
- `archive/features/` — feature folders confirmed done, moved whole from
  `context/features/` with the same name (see `rules/naming.md`); open only the folder you
  need, never read them all; the folder always keeps its `.gitkeep`. How a feature is
  confirmed done and which command archives it are not decided yet.
- `archive/log/event/` — record of the work being done (for example `onboard`, a feature).
  Its log file format and which commands write it are not decided yet.
- `template/` — templates of what the harness generates; see `rules/templates.md`.

Rules:
- Save new project knowledge in `.claude/context/` (history goes to `change-summary/` and
  `archive/` as described above; nowhere else), one fact/topic per file.
- Update an existing file instead of creating a duplicate; remove context that is wrong.

## Rules for Claude

- Make a procedure a skill only when it is reused from two or more places (a planned
  place counts) or needs a bundled script; otherwise keep
  it in the command or agent that uses it. `run-checks` is used by the
  test-writer, coder and verifier agents, and `trace-check` by plan-reviewer and verifier.
- Do not assume a folder layout, workflow, command set, or file format that has not been
  agreed with the user. When something is undecided, propose options and ask.
- Keep everything stack-agnostic and reusable across projects; flag anything that would
  tie the harness to one specific project or technology.
- Update this file as decisions are made, so it only describes what is actually known.
- From the moment a session opens, the `hooks/log-event.sh` hook logs every action you take
  to `change-summary/event.jsonl` (format in `rules/change-summary.md`). Never write, edit, or delete that file
  yourself (Edit and Write of it are denied in `settings.json`). To know what was done in a
  session, read it and filter by `ss`. Instruction files loaded into context (this
  file, other `CLAUDE.md` files, rules, `@` imports) appear as `load` lines; what is loaded
  without a hook (the system prompt, skill descriptions, MCP server instructions, auto
  memory) does not appear.
- The `hooks/log-feature.sh` hook records each feature's progress in
  `change-summary/features.jsonl` (format in `rules/change-summary.md`). Never write, edit, or
  delete that file yourself (Edit and Write of it are denied in `settings.json`).
- On every change to the harness, follow the `harness-update` skill: after the change, check
  the whole harness once, update every spot that must stay in sync, then write the harness log
  and its line in `change-summary/harness.jsonl`.
- Every harness change (`harness-update`) and every `/drift` run checks that
  `.claude/template/` mirrors what the harness generates, as `rules/templates.md` defines,
  and adds a missing template.
- Read `rules/naming.md` before naming a file or folder. Define a name format only there;
  everywhere else, point to it.
