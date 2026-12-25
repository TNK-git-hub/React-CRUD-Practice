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
- Only exit 2 blocks a stop, so a gate can also vanish without a word: if the file a Stop command runs is missing
  (exit 127, e.g. renamed or deleted) or has lost its exec bit (exit 126), Claude Code reports a hook error and lets
  the stop through. `test_gate_shared.py` (`StopCallersTest`) guards against that: the Stop command of
  `settings.json` and the frontmatter Stop command of `code-writer.md` must each run a file that exists, is tracked
  by git with mode `100755` and is executable. Its `SharedBlocksTest` keeps the blocks both gates share
  (`stop_hook_active`, the python3 check, the pod signal, the app marker, the nothing-changed check) identical, so a
  fix to one gate is not forgotten in the other.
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
package `test` script leaves hidden tests out, and the guard blocks arguments naming `test/private`, and any path
argument of a test / typecheck command that holds `..` (e.g. `test/public/../private/<file>`, with or without the
`backend/` / `frontend/` prefix), for every role, the main session included.

Flags of a test / typecheck command are an allow-list too: only `-t=<value>` / `--testNamePattern=<value>`, `--reporter=default`,
`--reporter=verbose` and `--` (always the `=` form; a value without `/` or `..`). Every other flag is blocked, short aliases
included, with one exception: on macOS the guard compares case-insensitively, so case variants of the allowed flags
(e.g. `-T=…`, `--Reporter=Verbose`) also pass. Among the blocked flags: `--root` / `-r`, `--dir` and `--config` / `-c` make vitest skip the package config, so the `test` script's
`--exclude` no longer matches and hidden tests run; `--typecheck.*`, `-u`, `-w`, `--project`, `--outputFile` and other
reporters (a name vitest does not know is loaded as a module) are not needed by any role. A segment counts as a test command when ANY of its
words is a JS tool (`pnpm`, `npx`, `vitest`, `tsc`, …), not only the first: `env -i`, `nice -n 5`, `sudo -u x`,
`time -p` or `xargs` before `pnpm test` do not hide it. Side effect: an unquoted `grep vitest …` / `git grep tsc` /
`ls …/vitest` is blocked as a test command not in the allowed form; quote the pattern or use Grep / Glob. A wrapper
such as `timeout 600 pnpm test` is blocked too, for the same reason.

The guard only recognises a program name written as a plain word. A test command whose program name is quoted
(`"pnpm" test`), split by quotes (`pn''pm test`) or produced by `$(...)` or backticks is not recognised as a test
command, so its flags and paths are not checked. This is pre-existing. The guard is an early warning, not the lock on
hidden tests: the real fix is keeping `test/private` out of the agent's working directory (roadmap Phase 2).

### Writes the guard does not see

For a Bash command the guard works out which files it writes: `>`, the usual programs (`rm`, `cp`, `mv`, `ln`, `install`,
`rsync`, `dd of=`, `curl -o` / `-O`, `wget`, `tar`, `unzip`, `patch`, `git apply` / `am` / `checkout` / `restore`, `sed -i`,
`find -delete` / `-exec`, `xargs`, `pnpm add`, …: `WRITES` in `guard.mjs`), also inside `bash -c '…'`, `eval`, `"$(…)"`, a
heredoc or a pipe into a shell. Each file gets the answer Edit / Write would get. When it only knows the folder (`find .
-delete`, `tar -x` in the project root) and that folder holds code, tests or harness files, it asks.

It is a safety net against mistakes, **not a sandbox**. Left out on purpose:

- **Code it would have to run:** `python -c`, `node -e`, a script file, `make`, a package script (`pnpm lint --fix`).
- **Names only known at run time:** `$(…)` or `read` as a file name, a wildcard in a folder name, `--files-from`, what a tar
  or a patch holds (only the folder it goes into is judged), a decoded string piped into a shell, code a shell reads from
  `<(…)` or a device (`source <(…)`, `. /dev/stdin`), a heredoc that reaches `bash -c` through `read` or a second variable.
- **Git commands on the whole tree:** `git checkout .`, `restore .`, `reset --hard`, `stash`, `clean`, `merge`, `pull`: daily work,
  and git keeps the committed version. A named file is judged.
  A new folder made by `git clone <url> <folder>`, `git worktree add` or `git submodule add` is not.
- **`trap '…' EXIT`:** its code is not read.
- **`.env` written with Bash** (`cp .env.example .env` is a normal setup step); Edit / Write and Read stay blocked.
- **Programs that are not in the list**, commands sent elsewhere (`ssh`, `docker exec`, `kubectl exec`), and files under `.git/`.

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
