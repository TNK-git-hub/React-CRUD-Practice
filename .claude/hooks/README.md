# .claude/hooks

| File | Hook | What it does |
| --- | --- | --- |
| `guard.mjs` | PreToolUse (every session and agent) | write areas per agent, harness files (`.claude/`, `.specify/` except `feature.json`, test-runner / package-manager config in any folder, commands that rewrite a manifest or a lock), `test/private`, test commands (only `harness_run.py`, the harness self-tests and until 5b-4 the pnpm form; a fixed list of other runners is blocked); fail-closed on a missing or invalid `.claude/harness.json` |
| `stop-gate.sh` | Stop | runs `stack.commands.test` when files changed (skipped while a bug waits for the root-cause approval) |
| `code-gate.sh` | SubagentStop of `code-writer` | runs the steps of `stack.commands.gate` in order |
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

- The `|| exit 2` must stay. `settings.json` is generated (`.specify/scripts/settings_gen.py`) from
  `.claude/settings.template.json`, which holds the hooks, plus a fragment of the active stack profile
  (`.claude/stacks/settings/<profile>.json`: plugins and allow entries only, no hooks). The generator refuses a template
  whose guard command lacks `|| exit 2`; `test_guard_command.py` reads the command from `settings.json` and fails
  without it; CI checks that `settings.json` is the render of the active profile (`settings_gen.py check`).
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

## Test commands and the hidden tests

Agents run tests only through `python3 -I .specify/scripts/harness_run.py` (root `CLAUDE.md`, "Commands"). The guard
allows it only as the whole command (at most `2>&1` and one `| tail -n N` / `| head -n N` after it), from the project
root. The script checks its arguments again (no symlink anywhere on a path or under a folder to run, no hard-linked test
file, no hidden-test folder), gives the runner the exact test files, adds the profile's `excludeHidden` arguments (pinned
per runner) and runs it with an allow-listed environment.
- `ts-pnpm-vitest`: `check`, `ci` and the stop-gate / code-gate hooks run `pnpm test` (`stack.commands.test`, the gate),
  which keeps `test/private` out only through the app's vitest config. `vitest.config.*` is a protected harness file,
  but a new app must set that exclusion (e.g. `test: { exclude: [...configDefaults.exclude, "**/test/private/**"] }`).
- `python-pytest`: its `test` and gate commands carry `--ignore-glob=*/test/private/*`; `conftest.py`, `pytest.ini`,
  `pyproject.toml` and the other config files are harness files in any folder (they change what runs, e.g.
  `addopts = --deselect`).
- Out of scope: a public test file that imports code from a hidden-test folder.

## What really locks

`guard.mjs` matches command strings and tool paths. It cannot be complete: a shell can build a command the guard never
sees as such. It is a reminder that stops the usual mistakes, not a lock. The real locks are elsewhere:
- **TTY approvals**: `approval.py approve` and `private_tests.py stale|quarantine|restore` refuse to run when stdin or
  stdout is not a terminal; an agent has none.
- **Hashes checked again**: an approval records the sha256 of its files in `approval.json`; `approval.py verify` and
  `spec_check.py` (CI job `spec-check`) recompute them, so a spec / plan / bug record changed after the approval fails.
- **red-check**: CI job `red-check` (`red_check.py`) checks on the git history that the test commit came first and was
  red at that commit.
- **run.sh gates** (the pod): RED may change only the public test area and its new tests must fail; GREEN may change only
  the src area; a checksum of the bug record and the reproduction test fails every gate if an agent changed them.
- **collect.sh area check** (this machine): before it pushes a pod branch, it checks that the branch changes only
  `pod.agentAreas` of `.claude/harness.json` as it was at the base commit, so a branch cannot widen its own areas.
- **Hidden tests never enter the pod**: the hidden-test folders exist only on this machine (gitignored);
  `dispatch.sh` runs them here, on the PR's branch, and never copies them into the pod.

**In the interactive session, the hidden tests are protected only by the guard.** Nothing above stops a session on this
machine from reading them; the guard (and the Read deny rules of `settings.json`) only make it hard to do by accident.

Known limits of the guard:
- The harness self-test exception (`python3 -m unittest discover -s <harness script folder> …`) is checked per
  segment: `cd /tmp/x && python3 -m unittest discover -s .specify/scripts` runs whatever tests a `.specify/scripts`
  folder under `/tmp/x` holds. Tightening it closes nothing, because the main session may run any `python3 <script>`.
- A command inside a quoted string (`bash -c "pytest"`, `sh -c '…'`) or a heredoc body is not recognised as a test
  runner or a write.
- A Bash write target given as an unknown `$VAR` is not judged (only `~`, `$HOME` and variables set on the same line,
  e.g. `T=$(mktemp -d)`, are resolved).
- On a case-insensitive file system the command is folded to lower case, so `xargs -I {}` and `xargs -i` look the same
  (both are read as taking a value).
- The main session may still run any `python3 <script>` or `node <script>`; what that script does is not checked.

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
