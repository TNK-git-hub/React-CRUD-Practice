# AI-native SDLC harness

A harness for building software with Claude Code the **Spec-Driven Development** way. Requirement documents become a
spec, a plan and tasks, which you approve. Agents then write the tests (red first) and the code in an isolated pod.
CI, red-check and hidden tests check the result, and a human merges. This branch (`harness-base`) holds the harness
only, **no app**: each project brings its own app skeleton (see [What your app must provide](#what-your-app-must-provide)).

| Part | Status |
| --- | --- |
| Spec harness (specify → clarify → edge cases → plan → tasks → approvals → archive) | Works; its scripts have unittests in CI |
| Guard hook, stop / code gates, approvals locked by hash, red-check | Work; unittests + guard cases in CI |
| Pod pipeline (`k8s/agents/`: PLAN → RED → GREEN → REVIEW → EXPORT, `collect.sh`, hidden tests) | **One `fast` run on a real kind cluster so far (2026-12-24, every gate passed; the PR was refused by a web proxy)**; `strong` runs, escalation and hidden tests after a pod run: simulation only |
| Stack profile `ts-pnpm-vitest` (pnpm + Vitest) | The only profile meant to work end to end (host, pod, CI) |
| Stack profile `python-pytest` | **Host-side only** (red-check, hidden-test runner, gates); the pod, the guard's command allow-list, `settings.json` and `ci/local-ci.sh` are pnpm-only |
| CI jobs `ci` and `red-check` | Skipped while the repo has no `package.json` (no app yet) |
| CI job `pod-attacks` | Work: attacks on the real `run.sh` in Docker containers, with a fake `claude` |

Details live next to the code: [`CLAUDE.md`](CLAUDE.md) (CODE / TEST rules), [`.claude/CLAUDE.md`](.claude/CLAUDE.md)
(SPEC rules), [`k8s/agents/README.md`](k8s/agents/README.md) (pod), [`.claude/hooks/README.md`](.claude/hooks/README.md)
(hooks), [`ci/README.md`](ci/README.md) (local CI).

## How it works

Two places, one flow. **The interactive session** (Claude Code on your machine) is where a human decides: the spec,
the plan, the approvals, the hidden tests, the root cause of a bug. **The pod** (a Kubernetes Job in a local kind
cluster) is where agents build. The pod is the main path; running the writers as subagents in your local session is
the fallback. The 🧑 boxes need you.

```mermaid
flowchart TD
    subgraph LOCAL["Interactive session on your machine: decide"]
        R0["🧑 Requirement documents<br/>in docs/requirements/"] --> R1["🧑 /spec-bootstrap (once)<br/>specs/_system/ + capabilities + roadmap"]
        R1 --> S1["/speckit-specify<br/>branch NNN-name + delta spec.md"]
        S1 --> S2["🧑 /speckit-clarify<br/>you answer the questions"]
        S2 --> S3["/spec-edge-cases<br/>scenario IDs, P1-P3"]
        S3 --> A1["🧑 approval.py approve --gate spec<br/>(your own terminal)"]
        A1 --> P1["/speckit-plan, /speckit-tasks,<br/>/speckit-analyze"]
        P1 --> A2["🧑 approval.py approve --gate plan<br/>(your own terminal)"]
        A2 --> H1["🧑 claude --agent private-test-writer<br/>hidden tests in test/private"]
    end

    H1 --> D1["dispatch.sh --change NNN-name<br/>(this machine)"]

    subgraph POD["Pod in kind: build (headless agents, no GitHub write token)"]
        D1 --> K1["PLAN<br/>code-planner + test-planner"]
        K1 --> K2["RED<br/>test-writer: new tests must FAIL"]
        K2 --> K3["GREEN<br/>code-writer, then run.sh: pnpm ci:local passes"]
        K3 --> K4["REVIEW<br/>mutation + code-reviewer + test-critic + security-reviewer"]
        K4 -- "changes needed" --> K2
        K4 --> K5["EXPORT<br/>branch printed as an artifact in the log"]
    end

    K5 --> C1["collect.sh (this machine)<br/>checks areas, pushes, opens the PR"]
    C1 --> C2["dispatch.sh runs the hidden tests here<br/>PRIVATE: PASS / FAIL / SKIPPED"]
    C2 --> C3["GitHub Actions: ci + spec-check + red-check + pod-attacks"]
    C3 --> M1["🧑 /spec-archive NNN-name, review, merge"]
    C2 -- "FAIL / SKIPPED" --> X1["🧑 you decide"]
    K1 -. "SPEC_PROBLEM" .-> S2

    classDef human fill:#ffe0b2,stroke:#e65100,stroke-width:2px,color:#000
    class R0,R1,S2,A1,A2,H1,M1,X1 human
```

**Local fallback:** instead of `dispatch.sh`, the main session runs the same roles as subagents in your session:
`code-planner` + `test-planner` → `test-writer` → `code-writer` → `code-reviewer` + `test-critic` + `security-reviewer`.
Only the hook `guard.mjs` and your own checks then separate the roles (no `run.sh` gates).

## Who does what

Areas come from [`.claude/harness.json`](.claude/harness.json): src = `backend/src`, `frontend/src`, `frontend/public`;
public tests = `backend/test/public`, `frontend/test/public`; e2e = `frontend/test/e2e`; hidden tests =
`backend/test/private`, `frontend/test/private`.

| Role | When | Started by | Reads | May write | Runs in |
| --- | --- | --- | --- | --- | --- |
| `spec-writer` | `/speckit-specify`, `/spec-edge-cases` | main session | `specs/`, `docs/requirements/` | `specs/changes/`, `.specify/feature.json`; appends rows to `specs/_system/{traceability,glossary,domain-model}.md`; Bash: `git checkout -b NNN-name`, `mkdir -p specs/changes/NNN-name[/checklists]` | session |
| `planner` | `/speckit-plan` … `/speckit-analyze`, after the spec approval | main session | `specs/`, code | `specs/changes/`, `.specify/feature.json`; in `spec.md` only Edit between `## Architecture Decisions` and `## Clarifications` | session |
| `private-test-writer` | after the plan approval | you: `claude --agent private-test-writer` (own session, never a subagent, never in the pod) | `specs/` only | new `.ts` / `.tsx` files in the hidden-test areas; no Bash | session |
| `code-planner`, `test-planner` | PLAN | `run.sh` (pod) or main session (fallback) | code, `spec.md`, `plan.md`, `tasks.md` | nothing (the pod keeps the plans in `/tmp/plan`) | pod / session |
| `test-writer` | RED, and fixes after REVIEW | `run.sh` or main session | test plan, scenarios, Edge Cases, Test Strategy | pod: public tests; session: public tests + e2e | pod / session |
| `code-writer` | GREEN, and fixes after REVIEW | `run.sh` or main session | code plan, `spec.md` (details, ADRs, Data Model), `plan.md`, `tasks.md` | src areas only; runs only the tests of its task. Session: `code-gate.sh` runs the gate when it stops (trusted folder only). Pod: `ci_gate` of `run.sh` runs `ci:local` after it | pod / session |
| `code-reviewer`, `test-critic`, `security-reviewer` | REVIEW | `run.sh` or main session | the diff, the spec | nothing (read-only) | pod / session |
| `bug-investigator` | bug flow, step d | main session | code, `bugs/<id>/`, test output | nothing; may run `pnpm --filter <pkg> test -t=<scenario ID>` | session |
| main session | always | you | everything except `test/private` and `.env` | `bugs/<id>/`, `k8s/agents/tasks/`; never `src/` or `test/`; asked for harness files and Bash writes to `specs/` | session |
| `run.sh` | inside the Job | the Job that `dispatch.sh` creates | the task, `specs/` (sent through a ConfigMap) | commits on branch `agent/<job-id>-<timestamp>`; checks each step's diff against the role's area | pod |
| `dispatch.sh` | to start a pod run | you or the main session (`/dispatch-agents`) | task file / spec, `specs/`, `test/private` (here only) | ConfigMaps + Job in kind, pod logs in `k8s/agents/logs/`, hidden-test logs in `${XDG_STATE_HOME:-~/.local/state}/ai-native-harness/hidden-test-logs/` (outside the repo, yours only) | this machine |
| `collect.sh` | after the Job | `dispatch.sh` (or you) | the Job log | pushes the branch (no force), opens the PR with `gh` | this machine |
| you | at every 🧑 box | — | everything | approvals (own terminal), hidden tests, `/spec-bootstrap`, `/spec-archive`, merges, pushes | your terminal |

## Requirements

**On your machine**

| Tool | Why |
| --- | --- |
| Claude Code | the interactive session |
| Python 3.9+ with PyYAML (`python3 -m pip install --user pyyaml`) | harness scripts; Spec Kit's template resolver needs PyYAML |
| Node 22 | `guard.mjs` and the other hooks, the app |
| pnpm (through corepack) | the app (`ts-pnpm-vitest`) |
| git, `gh` (logged in: `gh auth login`) | `collect.sh`, the hidden tests, `watch-pr.sh` |
| Docker, kind, kubectl | the pod |

**Pod, once:** the kind cluster, the Secret `agent-secrets` (Claude token only) and the ConfigMap `mwg-ca`: section
"One-time setup" of [`k8s/agents/README.md`](k8s/agents/README.md).

### What your app must provide

The pod (`run.sh`), CI (`ci/local-ci.sh`, `red_check.py`), the hooks and `dispatch.sh` call these. This is the layout the
`ts-pnpm-vitest` profile expects. The app stack itself is declared in section "App stack" of the root `CLAUDE.md` (empty on harness-base; the `plan.md` of the first change proposes it).

| Item | Used by |
| --- | --- |
| A pnpm workspace with the packages `backend/` and `frontend/` and the areas above (`.claude/harness.json`) | every gate |
| `package.json` at the root (the app marker, `stack.appMarker`: without it the gates and the CI app jobs skip; CI fails if `.claude/harness.json` cannot be read, or if the marker is missing while a file is tracked under an `areas.src` path) with a `packageManager` field | stop-gate, code-gate, CI; corepack picks the pnpm version in the pod |
| A committed `pnpm-lock.yaml` | `pnpm install --frozen-lockfile --prefer-offline` (`stack.commands.install`: pod, CI, red-check, hidden tests) |
| Root scripts `test` (public tests of both packages), `lint`, `ci:local` (runs `bash ci/local-ci.sh`) | stop-gate, code-gate, pod GREEN gate, CI |
| `frontend` scripts `lint`, `typecheck`, `typecheck:test`, `build`; `backend` scripts `typecheck:test`, `build`; `test` in both | `ci/local-ci.sh`, code-gate, the agents' allowed commands |
| `typecheck:private` in each package (type check of `test/private`); optionally `test:private` | `dispatch.sh` hidden tests; you, by hand |
| Vitest in each package (`pnpm exec vitest run`, JSON reporter) | RED gate, red-check, hidden tests |
| Each package's `test` script leaves out `test/private` (e.g. `vitest run --exclude 'test/private/**'`); the **Vitest config must NOT exclude it**; so **every other tool that reads that config must ignore `test/private` itself** (Stryker: see below) | the gates run `pnpm test`, which must not run hidden tests; the hidden-test run (`pnpm exec vitest run test/private`) uses the same Vitest config, so a config that excludes the folder sees 0 files (`dispatch.sh`: `files 0 of N expected, N NOT RUN`, a FAIL). A tool that reads the config without the `test` script's exclusion runs the hidden tests whenever the folder exists, i.e. on your machine |
| Stryker in each package (`pnpm exec stryker run --mutate …`) | pod REVIEW (mutation score ≥ `MUTATION_MIN`) |
| `stryker.config.mjs` in each package names its runner: `plugins: ['@stryker-mutator/vitest-runner']`, and ignores the hidden tests: `ignorePatterns: ['test/private']` | with pnpm's isolated `node_modules`, Stryker does not find the runner on its own; the name resolves through pnpm's default `hoistPattern`, so do not set `hoist: false` or narrow `hoistPattern`. Stryker's Vitest runner reads the Vitest config, not the `test` script: without `ignorePatterns` a local run (the `mutation-testing` skill) executes the hidden tests and prints their names into its output and into `reports/mutation/*.json`, which agents read |
| ESLint in `frontend` (`pnpm exec eslint --quiet <file>`) | `lint-changed.mjs` |
| Test files `*.test.ts` / `*.test.tsx` in `<package>/test/public/`, each test name starting with a scenario ID | RED gate, scenario gate, red-check, `spec_check --stage archive` |

`code-writer` cannot edit `package.json`, lockfiles or test config: they are harness files, and its area is `src` only.
So **the app skeleton must exist before the first pod run**. You build it in your session (with your go-ahead for
each harness file) and merge it into the base branch.

## Start a new project with this harness

1. Take the harness into a new repo:
   `git clone --branch harness-base --single-branch <this repo url> my-app`, then
   `git -C my-app remote set-url origin <new repo url>` and `git -C my-app push -u origin harness-base`.
   To name the base branch differently, change the line `- Base branch:` in [`CLAUDE.md`](CLAUDE.md): every script reads it.
2. For the pod: set `REPO` (`<owner>/<repo>`) in `k8s/agents/job-template.yaml`, because the pod clones that repo from GitHub.
   It must be public, or use `GH_READ_TOKEN` ([`k8s/agents/README.md`](k8s/agents/README.md)).
3. Put the requirement documents into `docs/requirements/`, in English (create the folder).
4. Add the app skeleton ([What your app must provide](#what-your-app-must-provide)) and merge it into the base branch.
5. Type `/spec-bootstrap` yourself. It builds `specs/_system/` (glossary, domain model with a Features table per domain,
   NFRs, roadmap, traceability), `specs/capabilities/`, and the domain code table in `.claude/CLAUDE.md`.
   Approve the roadmap, then work through its changes one by one.

## One change end to end

Example: change `001-example`, tasks `T001,T002`. Who: **you** (you type it), **Claude** (the main session),
**pod**, **CI**.

| # | Who | Command | Success looks like |
| --- | --- | --- | --- |
| 1 | you | `/speckit-specify` with the change description | branch `001-example`, `specs/changes/001-example/spec.md` (status `draft`) |
| 2 | you | `/speckit-clarify` (main session only) | at most 5 questions answered, answers in `## Clarifications` |
| 3 | you / Claude | `/spec-edge-cases` | scenarios `ABC-001-S1…` in `spec.md`, `checklists/edge-cases.md` |
| 4 | **you, own terminal** | `python3 .specify/scripts/approval.py approve --change 001-example --gate spec` | asks y/N; writes `approval.json` + `.approved/`, sets `status: approved` |
| 5 | you / Claude | `/speckit-plan`, `/speckit-tasks`, `/speckit-analyze` | `plan.md`, `tasks.md`; analyze reports no CRITICAL |
| 6 | **you, own terminal** | `python3 .specify/scripts/approval.py approve --change 001-example --gate plan` | gate plan recorded (prints a count when hidden tests became stale) |
| 7 | **you, own session** | `claude --agent private-test-writer` | new files `<package>/test/private/001-example/<REQ-ID>.test.ts` |
| 8 | Claude | `python3 .specify/scripts/approval.py verify --change 001-example` and `python3 .specify/scripts/spec_check.py --stage spec --change 001-example` | both exit 0; commit `specs/changes/001-example/` on branch `001-example` (no PR yet) |
| 9 | Claude | `bash k8s/agents/dispatch.sh ex-001 - --title "001 example" --change 001-example --tasks T001,T002 --dry-run` | the manifests print, nothing is created |
| 10 | Claude (you confirm) | the same command without `--dry-run` | `PRIVATE: PASS (...)`, then the last line `RESULT: SUCCESS pr=<url>` |
| 11 | Claude | `bash k8s/agents/watch-pr.sh <pr-number>` | `CHECKS: PASS` (CI jobs `ci`, `spec-check`, `red-check`, `pod-attacks`) |
| 12 | you | review + merge the pod's PR | code and tests are on `harness-base` |
| 13 | you | `git checkout 001-example && git merge harness-base`, then `/spec-archive 001-example` | the change branch has the merged code and tests; the delta is merged into `specs/capabilities/`, the change moves to `specs/archive/` |
| 14 | Claude | `python3 .specify/scripts/spec_check.py --stage archive --change 001-example` | exit 0: change archived, every scenario ID has a test |

Steps 12–14 have not run for real yet; to be confirmed on the first real run. Step 14 needs the change's tests on
`001-example`, which is why step 13 merges `harness-base` in first.
| 15 | you | PR of `001-example` into `harness-base`, review, merge | next change of the roadmap |

`dispatch.sh` sends the whole local `specs/` (except `archive/`) to the pod, so an uncommitted spec works too and
does not get into the PR. Two parallel tasks must never change the same file.

**Local fallback** (replaces steps 9–11): ask the main session to run the subagents in the order above. After
`test-writer`, the main session runs `pnpm --filter <package> test -t=<scenario ID>`, checks the tests fail for the
right reason, and commits only the test files (`test: …`) before `code-writer` starts. Before the PR,
`python3 .specify/scripts/red_check.py --base harness-base` must PASS. The hidden tests then run only when you run
`pnpm test:private` yourself.

## Fixing a bug end to end

The main session follows the skill `bug-fix-flow`; the whole record is `bugs/<YYYYMMDD>-<slug>/`.

| # | Who | Command / action | Success looks like |
| --- | --- | --- | --- |
| 1 | you | describe the bug | Claude names the violated scenario ID (none: a spec gap, back to `/speckit-specify`) |
| 2 | Claude | writes `bugs/<id>/report.md` (asks you for what is missing) | expected / actual / steps / scenario ID |
| 3 | Claude → `test-writer` | reproduction test in `<package>/test/public/`, name starting with the scenario ID | `pnpm --filter <package> test -t=<scenario ID>` fails on the bug's assertion |
| 4 | Claude → `bug-investigator` | read-only investigation | `investigation.md`: evidence, call chain, ranked hypotheses, root cause |
| 5 | **you, own terminal** | `python3 .specify/scripts/approval.py approve --bug <id> --gate root-cause --summary "<one line>"` | gate recorded; it also locks the reproduction test |

No fix before step 5. Then take **one** of the two paths.

**Pod path (main).** Leave the record and the reproduction test uncommitted. The pod commits them itself, and the
test must not already be on the base branch (`run.sh` fails with "reproduction test already on the base branch").

| # | Who | Command / action | Success looks like |
| --- | --- | --- | --- |
| 6 | Claude | `python3 .specify/scripts/approval.py verify --bug <id>` | exit 0 |
| 7 | Claude → pod | `bash k8s/agents/dispatch.sh fix-<id> - --title "<title>" --bug <id>` | the pod checks the approval again, commits `docs: bug record <id>`, checks that the test fails, commits `test: reproduce bug <id>`, then GREEN → REVIEW → PR with a `## Bug` section |
| 8 | CI / you | `bash k8s/agents/watch-pr.sh <pr-number>`, review, merge | `CHECKS: PASS` |

**Local path (fallback).**

| # | Who | Command / action | Success looks like |
| --- | --- | --- | --- |
| 6 | Claude | `python3 .specify/scripts/approval.py verify --bug <id>`, then commit `docs: bug record <id>` (the record only), then `test: reproduce bug <id>` (the test only) | exit 0, two commits of their own |
| 7 | Claude → `code-writer`, then the three reviewers | one fix at the source, at most 3 failed attempts (each written to `fix.md`) | the reproduction test and the other tests pass |
| 8 | Claude, then you | `python3 .specify/scripts/red_check.py --base harness-base` before the PR; review, merge | `red_check` PASS, `CHECKS: PASS` |

## Files the flow produces

```
docs/requirements/                  requirement documents (English), input of /spec-bootstrap
specs/
  _system/                          glossary.md, domain-model.md (Features tables), nfr.md, roadmap.md, traceability.md,
                                    edge-case-catalog.md
  capabilities/<domain>/            states.md, rules.md, history.md (removed IDs, never reissued)
    <feature>/spec.md               the living spec: what the feature does now, + its "Merged changes" table
  changes/NNN-<name>/               a change in progress:
    spec.md                           delta spec (ADDED / MODIFIED / REMOVED / RENAMED / MOVED, scenarios, ADRs, Data Model)
    plan.md                           plan with Test Strategy and Quickstart
    tasks.md                          tasks, each listing its scenario IDs and its tier (fast | strong: which model runs it)
    checklists/                       requirements.md (/speckit-specify), edge-cases.md (/spec-edge-cases); quality.md only if /speckit-checklist is run by hand
    approval.json                     sha256 per approved gate (written only by approval.py approve)
    .approved/<gate>/                 normalized copy of what was approved (verify prints a diff against it)
  archive/NNN-<name>/               changes already merged into capabilities/
bugs/<YYYYMMDD>-<slug>/             report.md, investigation.md, fix.md, approval.json + .approved/ (root-cause gate)
<package>/test/private/<change>/    hidden tests (gitignored, only on your machine)
k8s/agents/logs/                    pod logs (gitignored)
```

Hidden-test logs are not in the repo: `dispatch.sh` writes them, and its temporary worktree, to
`${XDG_STATE_HOME:-~/.local/state}/ai-native-harness/hidden-test-logs/` (mode 0700). They are for you only: a Claude
session must not read them, the main session included. The guard blocks every Read, Grep and Glob that names that
folder or resolves into it (symlinks followed), a Grep / Glob whose search root or glob prefix is a parent of it
(`~/.local/state`, `~`, `/`), and every Bash command that names it. Remaining limit: a Bash command that builds the
name at run time (a variable, a wildcard such as `hidden-test-l*gs`, a string put together by a script) is not caught;
the guard is a reminder there, not a lock.

## Repo map

```
CLAUDE.md                     CODE / TEST rules, commands, base branch line
.claude/
  CLAUDE.md                   SPEC harness rules (domains, IDs, flow of a change)
  agents/                     one file per role (tools, skills, hooks of the role)
  skills/                     speckit-* (generated by Spec Kit), spec-bootstrap, spec-edge-cases, spec-archive,
                              bug-fix-flow, dispatch-agents, review / test skills; SOURCES.md
  hooks/                      guard.mjs, stop-gate.sh, code-gate.sh, lint-changed.mjs, allow_paths.py + their tests
  stacks/                     stack profiles: ts-pnpm-vitest.json, python-pytest.json
  harness.json                the agent areas + the active stack profile (one source of truth)
  settings.json               shared permissions, the hook wiring and the default model of a session (strong of
                              harness/tiers.yaml; change it for one session with /model)
.specify/
  scripts/                    approval.py, spec_check.py, red_check.py, private_tests.py, next_change.py,
                              harness_config.py, stack_adapter.py, tiers.py, runs_csv.py + unittests; bash/ (Spec Kit core scripts)
  templates/                  Spec Kit core templates; overrides/ = this harness's templates
  memory/constitution.md      project principles
  presets/                    speckit-level4/ = the one copy of our preset (replaces specify / clarify / plan); edit it
                              there, bump its version, run `python3 .specify/scripts/preset_lock.py update`, then `check`
                              (procedure and warnings: .claude/CLAUDE.md, "Editing the preset")
  presets.lock.json           hashes of the preset files and of the 3 skills rendered from it (preset_lock.py check)
harness/tiers.yaml            which model each label (strong | fast | judge) is; read by .specify/scripts/tiers.py
docs/harness/governance.md    the controls G-01 … G-24: where each is enforced, how it is checked, what is missing
docs/harness/runs.csv         one row per pod run (tier, model, red gates, result) and per --hidden-only run, written by dispatch.sh
k8s/agents/                   run.sh, dispatch.sh, collect.sh, watch-pr.sh, job-template.yaml, tasks/EXAMPLE.md
ci/                           local-ci.sh (the pipeline of `pnpm ci:local`)
.github/workflows/ci.yml      jobs ci, spec-check, red-check, pod-attacks
```

## Command reference

**Slash commands**

| Command | Who may start it |
| --- | --- |
| `/spec-bootstrap`, `/spec-archive <change>` | **you only** (Claude cannot invoke them) |
| `/speckit-clarify` | you, in the main session (it asks you questions) |
| `/speckit-specify`, `/spec-edge-cases`, `/speckit-plan`, `/speckit-tasks`, `/speckit-analyze`, `/speckit-constitution`, `/speckit-checklist` (optional, not in the default flow) | you or Claude |
| `/dispatch-agents`, `/bug-fix-flow` | you or Claude |

**Scripts** (from the repo root)

| Command | Notes |
| --- | --- |
| `python3 .specify/scripts/approval.py approve --change <c> --gate spec\|plan` | **you run this in your own terminal** (refuses without a TTY) |
| `python3 .specify/scripts/approval.py approve --bug <id> --gate root-cause --summary "<line>"` | **you run this in your own terminal** |
| `python3 .specify/scripts/approval.py verify --change <c> [--gate spec\|plan]` / `--bug <id>` | anyone; exit 0 match, 1 pending / changed, 2 error |
| `python3 .specify/scripts/private_tests.py stale\|restore --change <c>` | **you run this in your own terminal** |
| `python3 .specify/scripts/private_tests.py quarantine --change <c> --kind removed\|modified\|all\|mixed` | **you run this in your own terminal** (asks y/N) |
| `python3 .specify/scripts/spec_check.py --change <branch> [--stage spec\|archive]` | CI job `spec-check` runs `--stage spec` |
| `python3 .specify/scripts/red_check.py --base <branch\|commit> [--head <ref>]` | CI job `red-check` runs it with `--base origin/<base>` |
| `python3 .specify/scripts/next_change.py [--name <kebab-name>] [--json]` | next change number |
| `python3 .specify/scripts/harness_config.py get <key> [--regex\|--list\|--json\|--count]` | read the areas / the stack profile |
| `python3 .specify/scripts/harness_config.py argv <command> [--index N] [--set NAME=VALUE]... [--files F...]` | argv of a profile command |
| `python3 .specify/scripts/stack_adapter.py summary --report <file> [--expect-files N]` | counts of a test report; fewer files than N: `NOT RUN`, exit 1 |
| `python3 .claude/skills/spec-archive/scripts/change.py status\|sync\|archive --change <c> [--dry-run]` | main session only, through `/spec-archive` |
| `bash k8s/agents/dispatch.sh <job-id> <task-file\|-> --title "<t>" [--mode full\|code-only] [--base <b>] [--change NNN-x [--tasks T001,T002] \| --bug <id>] [--no-wait] [--no-private] [--dry-run]` | last line `RESULT: …` |
| `bash k8s/agents/dispatch.sh --hidden-only <PR number\|url> [--base <b>] [--bug <id>]` | only the hidden tests, on an open `agent/*` PR of this repo; no pod. Last line `RESULT: HIDDEN-PASS …`, or `RESULT: FAILED …` when they failed or did not run |
| `bash k8s/agents/collect.sh <job-id> [--log <file>] [--base <b>] [--dry-run]` | normally called by `dispatch.sh` |
| `bash k8s/agents/watch-pr.sh <pr-number\|pr-url> [max-wait-seconds]` | last line `CHECKS: PASS\|FAIL\|TIMEOUT` |

The scripts' `--root` / `--config` options are for tests and `collect.sh`; see each script's docstring.

**pnpm scripts** (provided by your app): `pnpm test`, `pnpm --filter <pkg> test -t=<scenario ID>`, `pnpm lint`,
`pnpm --filter frontend typecheck`, `pnpm --filter <pkg> typecheck:test`, `pnpm ci:local` (must print `CI PASSED`);
`pnpm test:private` / `pnpm typecheck:private` only in your own terminal (the guard blocks them for every role).

## What is enforced, and where

| Guarantee | Mechanism |
| --- | --- |
| Only a person approves a spec, a plan or a root cause | `approval.py approve` refuses without a TTY (an agent has none) and asks y/N; the guard blocks the command anyway |
| An approved spec / plan / bug record does not change silently | sha256 per gate in `approval.json`; `approval.py verify` and `spec_check.py` (CI job `spec-check`) recompute it |
| Tests come first and are red | CI job `red-check` (`red_check.py`) on the PR's history: the first test commit fails at that commit, no src change before it |
| Each pod role writes only its area | `run.sh` gates after each step (diff since the SHA before the step, out of the agent's reach), `specs/` checksum, scenario gate |
| A pod branch cannot widen its own areas | `collect.sh` checks every changed file against `pod.agentAreas` of `harness.json` **at the base commit**, no force push |
| Agents never see hidden tests | hidden tests are gitignored, never sent to the pod; `dispatch.sh` runs them here and prints counts only |
| No GitHub write token in the pod | `run.sh` fails when `GH_TOKEN` is set; `collect.sh` pushes from this machine |
| First line of defence in every session | `guard.mjs` (PreToolUse): areas per role, harness files, `test/private`, test-command allow-list, approval commands |

**Known limits**

- `guard.mjs` matches command strings and tool paths, so it cannot be complete: a shell can build a command it does not
  recognise. Paths are resolved first (`./x`, `../<project>/x`, absolute, `~/x`, `$PWD/x`, `$(pwd)/x`, after `cd dir`);
  commands inside `bash -c '…'`, `eval` or `"$(…)"` are read too. Not recognised: the code of `python -c` / `node -e`, a script
  file that writes, a name built at run time, a program the guard does not know (full list: `.claude/hooks/README.md`,
  "Writes the guard does not see"). It is a safety net against mistakes, not a sandbox. **In an interactive session the hidden tests are protected only by the guard** (and the `Read` deny rules of
  `settings.json`); the locks above apply to the pod and to CI.
- In the local fallback, nothing like the `run.sh` gates checks each role's diff: only the guard and your review do.
- In the pod, commands an agent runs through Bash inherit the Claude token, and outbound network is not filtered yet.
- The pod pipeline has run once on a real cluster (one `fast` task); the rest is tested by simulation only.

**Stack profiles.** Everything stack-specific (test-file pattern, scenario test call, commands as argv arrays, report
format) is the `stack` object of `.claude/harness.json`, a verbatim copy of a profile of `.claude/stacks/`:

| Profile | Test files | Scenario ID in a test | Report | Status |
| --- | --- | --- | --- | --- |
| `ts-pnpm-vitest` (active) | `*.test.ts(x)` | `it('ABC-003-S2 ...')` | vitest JSON | end to end |
| `python-pytest` | `*_test.py` | `@pytest.mark.scenario("ABC-003-S2")` | JUnit XML | host-side only |

The `python-pytest` profile does not cover the pod (`run.sh`), the guard's command allow-list, `settings.json` or
`ci/local-ci.sh`. The guard does not yet treat `pyproject.toml`, `conftest.py`, `pytest.ini`, `setup.cfg` or `tox.ini`
as harness files.

## Troubleshooting

| Symptom | What to do |
| --- | --- |
| The guard itself is broken (every tool call blocked) | stop, and restore it by hand in your own terminal. An uncommitted edit: `git -C <repo> checkout -- .claude/hooks/guard.mjs`. A broken version that was committed or pulled: find a good commit with `git -C <repo> log -- .claude/hooks/guard.mjs`, then `git -C <repo> checkout <good-commit> -- .claude/hooks/guard.mjs` |
| `[guard] …` blocks a call | read the message: it names the allowed form (e.g. `pnpm --filter <pkg> test -t=<ID>`). A block about a harness file, `test/private` or an approval file is the rule working |
| `approval.py verify` exits 1 | the gate is missing or a file changed since the approval (it prints a diff against `.approved/`): review, then approve again in your own terminal |
| `approval.py verify` exits 2 | a file or heading the gate hashes is missing, or `approval.json` is broken |
| `[stop-gate] approval.py verify --bug <id> crashed` | `verify` neither answered (0 / 2) nor printed this bug's pending line first with exit 1, e.g. a syntax error or failed import in `approval.py` (Python exits 1 before `main()`). The hook blocks once and shows the first line and the end of stderr; run `python3 .specify/scripts/approval.py verify --bug <id>` yourself and fix `approval.py` or the Python install. Never edit tests for it |
| `PRIVATE: SKIPPED (…)` | the reason is in brackets: no hidden tests on this machine, the PR branch cannot be read, the install failed, or `harness.json` is invalid. Not a pass. Once the reason is gone: `bash k8s/agents/dispatch.sh --hidden-only <PR>` |
| `PRIVATE: FAIL (…)` | the log is `${XDG_STATE_HOME:-~/.local/state}/ai-native-harness/hidden-test-logs/<job-id>-private-<time>.log`, outside the repo and **for you only**: open it in your own terminal, never pass it to an agent, and do not ask a Claude session to read it (the guard blocks it); decide yourself. `files N of M expected, K NOT RUN`: the runner never saw K hidden test files, usually because the runner config excludes the folder (see [What your app must provide](#what-your-app-must-provide)). `…, NO TEST RAN`: every hidden test file was reported but no test passed or failed (all skipped, or the report gives no counts). Known limits: the check compares counts, not paths, so an extra file the runner collects (a `*.spec.ts`, a file reported twice) can hide a missing one; pytest keys a test by the file where the test function is defined, so tests inherited from a class in another file can give a false NOT RUN |
| red-check FAIL | the branch history is not test commit (failing) → code: see the printed reason, rebuild the commits in that order |
| `RESULT: FAILED reason=gh pr create failed …` (or `git push`, `gh pr list`) | the pod's work is kept: run the `collect.sh … --log …` command it printed, once GitHub is reachable. The hidden tests do **not** run on that PR by themselves: run the `dispatch.sh --hidden-only …` command `collect.sh` prints then |
| Pod `RESULT: FAILED reason=…` | full log in `k8s/agents/logs/<job-id>-<time>.log`; the pod stays 10 minutes (`kubectl logs job/agent-<job-id>`); with `artifact=ready` a draft PR is opened |
| `CHECKS: TIMEOUT` | look at the run in the Actions tab (queued or stuck) |
| `SPEC_PROBLEM: <file> <section> <reason>` | an agent found the spec wrong; the lines are in the PR's "Spec" section. Run `/speckit-clarify` again and approve again; no agent edits `specs/` |

## Maintaining the harness

- **Self-tests**, as CI job `spec-check` runs them:
  ```bash
  python -m pip install pytest==8.3.4
  HARNESS_REQUIRE_PYTEST=1 python -m unittest discover -s .specify/scripts -v
  HARNESS_REQUIRE_PYTEST=1 python -m unittest discover -s .claude/hooks -v
  HARNESS_REQUIRE_PYTEST=1 python -m unittest discover -s .claude/skills/spec-archive/scripts -v
  node .claude/hooks/guard-cases.mjs
  python .specify/scripts/spec_check.py --stage spec --change <branch>
  ```
- **Hooks are live the moment they are saved**: build and test a new version outside the repo, then replace the file
  in one step ([`.claude/hooks/README.md`](.claude/hooks/README.md), "Editing a hook").
- **Language**: every file is in English; `test_language.py` checks the harness files. Product text shown to end users
  stays in the product's language.
- **Spec Kit upgrades**: never hand-edit `speckit-*` skills or core templates; see "Harness status" in
  [`.claude/CLAUDE.md`](.claude/CLAUDE.md).
- **Sources and licenses** of the imported skills: [`.claude/skills/SOURCES.md`](.claude/skills/SOURCES.md) and the
  `LICENSE` / `NOTICE.md` files in the skill folders.
