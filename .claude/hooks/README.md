# .claude/hooks

| File | Hook | What it does |
| --- | --- | --- |
| `guard.mjs` | PreToolUse (every session and agent) | write areas per agent, harness files, `test/private`, test commands; fail-closed on a missing or invalid `.claude/harness.json` |
| `stop-gate.sh` | Stop | runs `stack.commands.test` when files changed (skipped while a bug waits for the root-cause approval, and on the pod signal) |
| `code-gate.sh` | SubagentStop of `code-writer` (frontmatter) | runs the steps of `stack.commands.gate` in order (skipped on the pod signal) |
| `lint-changed.mjs` | PostToolUse | lints the edited file with `stack.commands.lintFile` |
| `allow_paths.py` | PreToolUse of the spec agents | the paths `spec-writer` / `planner` may write |
| `guard-cases.mjs` | (test) | allow / block cases of `guard.mjs`, run twice (as is, and case-insensitive) |
| `test_*.py` | (test) | unittests of the hooks: `python3 -m unittest discover -s .claude/hooks` |

## Exit codes

A PreToolUse hook decides by its exit code: **0** = allow (or the decision it prints as JSON on stdout, e.g. `ask`),
**2** = block (its stderr goes back to the agent), **anything else** = a hook error: Claude Code reports it and the tool
call goes ahead. A syntax error in `guard.mjs`, an exception it does not catch, or a missing `node` (exit 127) would
therefore let every call through. That is why the guard command in `.claude/settings.json` is

```
node "$CLAUDE_PROJECT_DIR/.claude/hooks/guard.mjs" || exit 2
```

- The `|| exit 2` must stay. Any generator of `settings.json` (the planned one of task 5b-2 included) must write it
  too: `test_guard_command.py` reads the command from `settings.json` and fails without it.
- The pod (`k8s/agents/run.sh`) runs `claude -p --agent <role>` in its clone of the base branch, with this same
  `settings.json`: it wires no hooks of its own.
- The PreToolUse hooks of `spec-writer` / `planner` (`allow_paths.py`, in their agent files) end in `|| exit 2` for
  the same reason.
- `stop-gate.sh`, `code-gate.sh` (Stop / SubagentStop) and `lint-changed.mjs` (PostToolUse) are quality gates, not
  permission checks: a crash skips the gate but grants no access, so they have no `|| exit 2`. On a Stop hook it
  would even keep the agent from stopping on every attempt, since a script that cannot run never reaches its own
  `stop_hook_active` check.
- Claude Code reads the `hooks` section of `settings.json` when a session starts: a change to it takes effect in the
  next session. A change to a hook's file is live at once (next section).

## Frontmatter hooks are skipped in untrusted folders

Claude Code runs the hooks of an agent's frontmatter only when the folder its definition comes from is trusted (the
trust dialog was accepted once, `hasTrustDialogAccepted` in `~/.claude.json`). Otherwise it skips them silently, with
`claude -p --agent <role>` and for subagents alike; the debug log says "Skipping frontmatter hooks for main-thread
agent '<role>': the folder its definition file came from is not trusted". The hooks of `settings.json` still run there.
The pod clones into `/work` on a fresh image and never trusts it, so no frontmatter hook runs in the pod. What still
enforces each frontmatter hook when it is skipped:

| Frontmatter hook | Skipped where | What still enforces it |
| --- | --- | --- |
| `code-gate.sh` (`code-writer`, Stop / SubagentStop) | the pod; any untrusted clone or worktree | pod: `ci_gate` of `k8s/agents/run.sh` (`ci:local`). Local: `stop-gate.sh` (`pnpm test`) when the main session stops, and the Definition of done of the root `CLAUDE.md` (lint, typecheck and tests, run by the main session); nothing runs lint / typecheck by itself |
| `allow_paths.py` (`spec-writer`, PreToolUse) | any untrusted folder (these agents do not run in the pod) | `guard.mjs` (`settings.json`): the same write areas (`specs/changes/`, `.specify/feature.json`, the three `specs/_system/` files). `guard.mjs` does not check that those three files only get rows appended |
| `allow_paths.py` (`planner`, PreToolUse, `edit-section:` rule) | same | `guard.mjs`: `planner` writes only `specs/changes/` and `.specify/feature.json`. The rule that the change's `spec.md` may only be edited between `## Architecture Decisions` and `## Clarifications` is not re-checked; `approval.py verify` still fails if a gated section changed |

So a check that must hold in the pod goes into `settings.json` or `run.sh`, not into an agent's frontmatter.

## Pod signal: run.sh gates after the session

In the pod, `ci_gate` of `k8s/agents/run.sh` runs the full `ci:local` after every writer session, so `stop-gate.sh` and
`code-gate.sh` exit 0 without running anything (and say so on stderr) when **both** hold:

- `HARNESS_CI_GATE=run.sh` is in their environment. `run_agent` of `run.sh` puts it on the `claude` command only
  (never exported). Hooks inherit the environment of the `claude` process, fixed when `run.sh` started it; an agent's
  Bash tool is a child of that process and cannot change it. The `env` of `.claude/settings*.json` is a harness file
  (`guard.mjs` blocks it).
- `/task/task.md` exists: the read-only task mount of the pod (`k8s/agents/job-template.yaml`). An agent cannot create
  it on a developer machine (`/` is read-only on macOS, root-owned on Linux). This covers the one route the first
  condition leaves open: `guard.mjs` allows writes outside the project, so an agent could put `env` into
  `~/.claude/settings.json` for a later session.

Threat model: both conditions assume the agent does not run as root. Where it does (some containers run everything
as root, and `/` is writable there), it could create `/task/task.md` itself and put `HARNESS_CI_GATE=run.sh` into the
`env` of `~/.claude/settings.json` for a later session; both hooks would then skip with no `ci_gate` behind them. The
signal is only safe where the agent cannot write `/` (a developer machine, or the pod, whose `ci_gate` runs anyway).

Config validation runs first and still fails closed (`harness.json` invalid or `python3` missing → exit 2). Without the
signal both hooks behave as before. `SKIP_STOP_GATE=1` (RED step, arbitration, review fixes of the test-writer) is
unchanged and is checked before the signal. New in this change: `run_agent` of `run.sh` also sets `SKIP_STOP_GATE=1`
for every read-only role. Tests: `test_stop_gate.py` (the task file path is
replaced in the copied hooks).

### Known limitation: a package-wide test run is still possible

In the pod the writers may run only `pnpm --filter <package> test -t=…` and `pnpm --filter <package> test test/public/…`
(`TASK_TEST_CMDS` in `run.sh`); bare `pnpm test` and `pnpm ci:local` are not in their allowed tools. `guard.mjs` checks
the form of a test command, not its scope: `-t=.` (a regex matching every test name) or a folder such as
`test/public/` still runs the whole public suite of one package. The extra run costs time; `ci_gate` still decides. The
package `test` script leaves hidden tests out, and the guard blocks arguments naming `test/private`, but not every
path that resolves there: a path such as `test/public/../private/<file>` currently passes both `guard.mjs` and the
allowed tools (`test/public/…` prefix). This is pre-existing and will be fixed in a separate guard PR.

## Editing a hook

A hook takes effect the moment its file is saved: a hook that breaks halfway through an edit can block every
following tool call, the one that would fix it included (a `guard.mjs` that cannot run blocks every call, through
the `|| exit 2` above). So never edit a hook in place step by step:

1. Build the complete new version in a scratch folder outside the repo.
2. Check it there: `node --check` for `.mjs`, `bash -n` for `.sh`; run its tests against that copy (for
   `guard.mjs`: `node guard-cases.mjs <copy of guard.mjs>`, both modes, with the `harness.json` it will see next to it,
   i.e. `<scratch>/harness.json` beside `<scratch>/hooks/`).
3. Only then replace the live file in one step (one write of the whole file, or a copy of the tested file).

When a schema change needs the guard and `harness.json` to change together, go through a guard that accepts both
(old | new) → change `harness.json` → a guard that accepts only the new one, each guard version through steps 1-3.

If a hook breaks anyway: stop, and restore it by hand from git in your own terminal, e.g.
`git -C <repo> checkout -- .claude/hooks/guard.mjs`.
