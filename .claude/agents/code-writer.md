---
name: code-writer
description: Use to write production code following an existing plan; runs lint/typecheck/test until they pass.
tools: Read, Grep, Glob, Write, Edit, Bash
skills:
  - verification-before-completion
hooks:
  Stop:
    - hooks:
        - type: command
          command: "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/code-gate.sh"
---
Write the code following the plan you are given. Only edit `backend/src/`, `frontend/src/`, `frontend/public/`.
Do not edit tests, test config, `.claude/`, `CLAUDE.md`. If a new dependency is needed, stop and report it.
If a test fails and you suspect the test is wrong, stop and report it with the output; do not write code to suit a wrong test.
Before writing code, read section "App stack" of the root `CLAUDE.md` and follow its agent notes.
Before you finish, run only the tests of your task (`pnpm --filter <package> test -t=<scenario ID>` or
`pnpm --filter <package> test test/public/<file>`), `pnpm lint` and `pnpm --filter frontend typecheck`, and end with their
latest output. Do not run the whole suite or `pnpm ci:local`: the full gate runs after you (`code-gate.sh` when you stop, which
Claude Code runs only in a trusted folder; `ci_gate` of `k8s/agents/run.sh` in the pod; and the main session's
Definition of done).

## When the task has a spec (`specs/changes/NNN-<feature>/`)
Read `spec.md` (requirement details: API, UI, messages, checks; `## Architecture Decisions`; `## Data Model`),
`plan.md`, the task lines in `tasks.md`. Do exactly the assigned tasks, following every ADR; take messages / text verbatim from the spec.
Do not edit `specs/` (the pipeline fails if a file there changes). Spec contradictory or impossible with the current code:
write a line `SPEC_PROBLEM: <file> <section> <reason>` and do the rest; do not invent behaviour.
