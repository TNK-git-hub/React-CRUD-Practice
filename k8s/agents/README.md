# Agents running headless in a pod (kind)

The main session (the local session) dispatches tasks to agents that run in parallel, one pod per agent. Tasks are **not hard-coded**:
each dispatch is a markdown file, passed in at run time.

```
main session: splits a feature into tasks (each task its own group of files) → tasks/<id>.md
  → dispatch.sh <id> tasks/<id>.md|- --title "..." [--mode full|code-only] [--change NNN-<feature> [--tasks T001,...] | --bug <id>]
                                                       (may run in parallel; --change: follow a spec, see "Working from a spec";
                                                        --bug: steps f-g of the bug flow, see "Fixing a bug")
      pod: clone the base branch (CLAUDE.md, section Branches) → pnpm install, then (mode full, each step a new claude -p --agent <role> session):
        1. PLAN    code-planner + test-planner (read-only)          → /tmp/plan (outside the repo)
        2. RED     test-writer → gate: only test/public changed, the new tests must FAIL → commit "test: ..."
        3. GREEN   code-writer → gate: only src changed, no probing of the test environment, pnpm ci:local (≤2 fix rounds) → commit
                   ci:local runs once per round, in run.sh only: writers may run only the tests of their task (-t=<ID> or a
                   test/public file), stop-gate / code-gate skip on the pod signal (.claude/hooks/README.md)
        4. REVIEW  mutation score (Stryker) + code-reviewer + test-critic + security-reviewer → changes needed: back to 2/3 (≤2 rounds)
                   security CHANGES: test-writer writes a test proving each HIGH/MEDIUM vulnerability, code-writer fixes it;
                   security with SPEC_PROBLEM (permissions in the spec wrong/missing) → review stops, draft PR, back to the spec harness
        5. EXPORT  the pod has no GitHub write token: it prints the branch in the log (git bundle + meta + PR body, between two ARTIFACT lines)
      (mode code-only: only steps 3 and 5)
      → pod: "RESULT: SUCCESS artifact=ready" | "RESULT: FAILED reason=...[ artifact=ready]"
  → collect.sh (called by dispatch.sh) on this machine: checks the artifact, pushes the branch, opens the PR (FAILED after the first commit: draft PR)
      → "RESULT: SUCCESS pr=<url>" | "RESULT: FAILED reason=... pr=<url>"
  → dispatch.sh runs the hidden tests (test/private, only on this machine) on the PR branch → "PRIVATE: PASS|FAIL|SKIPPED"
  → watch-pr.sh <pr>                                   (GitHub Actions runs ci.yml on the ARC runner)
      → "CHECKS: PASS" | "CHECKS: FAIL" (+ logs of the failed steps) | "CHECKS: TIMEOUT"
  → on failure, write a fix task with the log and re-dispatch; on success, sum up for the user
```

## Against reward hacking: what blocks what
| Risk | Blocked by |
|---|---|
| code-writer edits tests / test-writer edits code | `guard.mjs` (by `agent_type`), `--allowedTools` per role, and **the gates in `run.sh`**: after each step, every file changed since the SHA of the commit before that step must be in the role's area (allow-list). The gate runs after the agent has exited, so it cannot be bypassed with Bash or by running code |
| Rewriting git history to drop the test commit | The gate checks that the commit before the step is still an ancestor of `HEAD` |
| Code that probes the test environment (`VITEST`, `NODE_ENV === 'test'`) | The gate greps the `src` diff |
| Tests written afterwards, fitted to the code | RED step: the new tests must fail on the old code before code-writer runs; the PR has 2 commits, test → code |
| A RED gate tied to one test runner, or fooled by files in the repo | The RED gate runs `.specify/scripts/stack_adapter.py red` (the stack profile's `runFiles` and report; the same rule as `red_check.py`, `stack_adapter.red_state`): it passes only on the exact word `failed`; a package whose report is missing, lists fewer test files than it was given, or whose run took longer than `RED_TIMEOUT` (default 600 s, process group killed) cannot pass. It runs a copy of `stack_adapter.py`, `harness_config.py` and `.claude/harness.json` taken from the base commit at setup into a new `mktemp -d` folder outside the repo, never the working tree. Python runs it as `python3 -I -B -S -X pycache_prefix=/dev/null/pycache`: `-I` no `PYTHON*` variables, no script, current or user site-packages folder on `sys.path`; `-S` no site-packages and no `.pth` file processed (the adapter imports only the standard library); `-B` no `.pyc` written; a prefix folder that cannot be created, so no planted `.pyc` is read. `stack_adapter.py` loads `harness_config.py` by its exact path, never through `sys.path`, so a package folder (`harness_config/__init__.py`), an extension module (`harness_config.*.so`) or a stdlib-named module (`locale.py`) planted in the snapshot folder is never imported. The snapshot also holds `scenario_coverage.py`, the scenario gate's rule (run the same way). Before each run `run.sh` checks that the snapshot folder is a real folder (not a symlink) holding exactly `stack_adapter.py`, `harness_config.py`, `scenario_coverage.py` and `harness.json` as regular files (not symlinks) and nothing else (no folder, no other or hidden file), and that the checksum of those four files is the one taken at setup; otherwise the gate is not run and fails. The adapter and the runner it starts run as the user `gate`, on a new copy of the tree without the files git ignores ("Three users" below). **Known limit:** a test can still change what its own runner reports. A base branch whose `stack_adapter.py` has no `red` command, or that has no `scenario_coverage.py`, stops the job at setup: merge the harness change into the base branch before dispatching with this `run.sh` |
| The RED → GREEN order reversed or faked in the git history (pod branches and hand-made branches alike) | CI job `red-check` (`.specify/scripts/red_check.py --base origin/<base>`) checks it again on the PR's history: the first commit that touches the test area holds only tests, the tests it adds/changes fail at that very commit (run in a temporary worktree), no commit that changes `src` comes before it; a bug record `bugs/<id>/` may only be in its own commit before it |
| Weak tests | Mutation score ≥ `MUTATION_MIN` on the changed src files + test-critic |
| Deleting existing tests to pass more easily | test-writer cannot delete files itself; it writes `DELETE: <path>` and `run.sh` only deletes files in `test/public` created by the branch itself (not present at `BASE_SHA`) |
| A wrong test, code-writer stuck (or claiming "the test is wrong" to dodge it) | code-writer writes `TEST_WRONG: <file>:<line> <reason>`; test-critic arbitrates from the spec, at most once per task. `TESTS_WRONG` → the current code is committed (`wip`), test-writer fixes only the assertions judged wrong; `CODE_WRONG` → code-writer goes on fixing, with the reasoning. The per-role area gates do not change |
| The critic changing its mind between rounds | From round 2, the critic gets the previous round's review + the test-writer's answer, and may block only with an old item not yet addressed or a significant new problem |
| Code tailored to the public tests | Hidden tests `test/private` run on the local machine once there is a PR; only counts are printed, no content goes to the agents. Quarantined hidden tests (`_stale/`, see "Stale hidden tests") are not copied into the worktree, so they do not run |
| Prompt injection into a reviewer | A VERDICT can only stop the flow or send it back for fixes; the gates above still decide |
| Security holes / missing permission checks in the backend | security-reviewer (read-only, constitution Principle II) in every REVIEW round; approval also needs `security=APPROVE`. A HIGH/MEDIUM finding → a test proving the vulnerability (test-writer), then the code fix (code-writer); a `SPEC_PROBLEM` about permissions → stop, draft PR |
| An agent edits the spec to fit the code/tests (`--change`) | Checksum of the whole `specs/` taken before the PLAN step; every `assert_only` gate fails if a file in `specs/` changed (including uncommitted spec files sent through the ConfigMap) |
| An agent edits the bug record or the reproduction test to pass more easily (`--bug`) | The reproduction test is part of the root-cause gate the user approved (`approval.py`, hash). The pod runs `approval.py verify --bug` at the start and before opening the PR; checksum of `bugs/<id>/` + the reproduction test in every `assert_only` gate; `DELETE:` cannot delete the reproduction test |
| Secrets in the pod read or used by an agent | The pod has only the Claude token (`CLAUDE_CODE_OAUTH_TOKEN`), no GitHub write token (with `GH_TOKEN`, `run.sh` FAILS): anonymous clone (public repo) or a read-only `GH_READ_TOKEN` through a credential helper, never in the URL or `.git/config` (`run.sh` checks). Push and PR happen on this machine (`collect.sh`, which treats the artifact as data only; the job's last marker decides — `ARTIFACT NONE` means no PR —; every changed file must be in the agent areas; no force push). Commands the script runs (pnpm install / ci:local, vitest, stryker, `node -e`, `approval.py`) run without the Claude token |
| An agent changes the harness, the tools or the state the gates use (`guard.mjs`, `python3`, `pnpm`, `node_modules`, `.git`, the log) | "Three users" below: the agents' user owns only the area of its role, only while its session runs |
| Remaining limits on secrets | Commands an agent runs itself through Bash still inherit the Claude token (`claude` needs it). `run.sh` stops the job when the token is in a file, an answer, the output of a gate, the branch or the PR body, but an encoded copy passes. The network is limited to the hosts of `k8s/egress/allowlist.txt` |
| Missing a scenario of the spec (`--change`) | Which scenarios: `dispatch.sh` reads the assigned task lines and their scenario IDs on this machine from the approved `tasks.md` with `.specify/scripts/spec_parse.py` (the rule `spec_check.py` checks: a task line in a comment or a code fence, a checkbox line that is not a task line, a duplicate task ID or a look-alike scenario ID stops the dispatch) and sends them as `task-lines.txt` / `scenarios.txt`; `run.sh` parses no markdown, it only checks their formats. The scenario gate at REVIEW: every scenario ID of the assigned tasks must have a test in `test/public` whose name starts with that ID; if one is missing, no approval, and test-writer must add it. The rule is `.specify/scripts/scenario_coverage.py` (the same as `spec_check.py --stage archive` and `private_tests.py`; "Test conventions" in the root `CLAUDE.md`): the file is read as tokens, not lines, so a call over several lines counts, and an ID in a comment, in another string, in `.skip` / `.todo` / `.fails` / `.skipIf` / `.runIf` / `xit`, in a call with an options object holding one of those keys, in a call whose last argument is not a function, in an empty describe or under a skipped describe does not. Policy: it never counts a non-test that the old rule rejected, except a deliberately built JSX text that reads like a call. A file it cannot parse (an unterminated string, a bracket left open: JSX text with a quote or `//`) counts for nothing and is named in the report. `run.sh` runs the module from the same base-commit snapshot as the RED gate, with the same checks and Python flags (below), and the gate passes only when it prints exactly `covered N/N` and exits 0; a refusal (a symlink, a `_stale` folder or a hidden test folder in the public area), a crash, a changed snapshot or any other output fails it. **Known limit:** e2e tests (`frontend/test/e2e/`) do not count |

The procedure for the main session is in the skill `.claude/skills/dispatch-agents/SKILL.md`.

**Agent areas** (code, public / e2e / private tests, package names, test-file pattern) are defined once, in
`.claude/harness.json`. `run.sh` reads it right after the clone (`SRC_RE` = `pod.codeWritable`, `TEST_RE` =
`pod.testWritable`; on an error it FAILS), `collect.sh` checks the branch again against `pod.agentAreas` of the config at `base_sha`
(`git show <base_sha>:.claude/harness.json | harness_config.py … --config -`, i.e. exactly the version the pod used, not the
working tree of this machine; if it cannot be read: FAILED, no push), `dispatch.sh` takes the hidden test areas
and the reproduction-test regex from it (`python3 .specify/scripts/harness_config.py get <key> --regex|--list`).
Changing the folder layout = edit that file + the prose in `CLAUDE.md` and the agent prompts.

| File | What it does |
|---|---|
| `../../harness/tiers.yaml` | Which model each label (`strong`, `fast`, `judge`) is; read by `dispatch.sh` through `.specify/scripts/tiers.py` |
| `run.sh` | The script that runs in the pod (ConfigMap `agent-script`, updated by `dispatch.sh`) |
| `job-template.yaml` | Template of one Job; `dispatch.sh` fills in `JOB_ID`, `BASE_BRANCH`, `MODE`, the deadline. Set `REVIEW_ROUNDS`, `MUTATION_MIN` here |
| `dispatch.sh` | Creates the task ConfigMap + Job, follows the log into `logs/`, calls `collect.sh`, runs the hidden tests (with `--hidden-only`: only these, on an open PR; log and temporary worktree in `${XDG_STATE_HOME:-~/.local/state}/ai-native-harness/hidden-test-logs/`, outside the repo, mode 0700; for the user only, a Claude session must not read it and the guard blocks it), prints `PRIVATE` and `RESULT` |
| `clean-logs.py` | Called by every `dispatch.sh` that creates a Job (not by `--dry-run` or `--hidden-only`): deletes the logs of `logs/` and of the hidden-test log folder that are older than `LOG_KEEP_DAYS` (30, set in `dispatch.sh`). Only regular files with the exact name of such a log; never a symlink, a file in a subfolder or a file git tracks. To keep a log longer, rename it |
| `collect.sh` | On this machine: takes the job's artifact from the log, checks it (as data only), pushes the branch (no force), opens the PR with `gh` |
| `watch-pr.sh` | Waits for the PR's checks, prints the logs of the failed steps on failure |
| `attacks/` | Attacks on `run.sh` in containers, with a small test app (see "Three users") |
| `tasks/EXAMPLE.md` | Sample task file |

## Why each step runs `--agent <role>`
The pod clones the repo, so it has `.claude/` too (guard, hooks). A plain `claude -p` counts as the main session and is blocked from editing
`src/`, `test/`. With `--agent <role>`, the hook gets the matching `agent_type`: `test-writer` can only edit `test/public`,
`code-writer` can only edit `src/`, planners/reviewers can write nothing. After each step, `run.sh` checks again with the
per-role allow-list (against the SHA of the commit before that step) before going on, so that the agent cannot get around it.
Each step is a new session: the roles share only files (plan, commits), no conversation context.

## Three users (G-09)
| User | Runs | Claude token | Can write |
|---|---|---|---|
| root | `run.sh` only: git, the harness scripts, the export. Never code of the repo that an agent can change | yes | everything |
| `agent` (2001) | the Claude sessions and what they start | yes, `claude` needs it | during a session: the area of its role (code-writer `areas.src`, test-writer `areas.testPublic`, the others nothing), the scratch folders, its home (new for every session) |
| `gate` (2002) | `pnpm install`, `ci:local`, the RED run, Stryker, the scoring, the scenario gate | no | its own copy of the tree, new for every gate |

- After a session or a gate every process of that user is stopped; if one is left, the job is FAILED.
- A session that leaves a link, a special file, or a new or changed `.git`, `.gitattributes`, `.gitignore` or `.gitmodules` in its area: the
  job is FAILED (root's own git would follow it).
- The install must not change the tree outside the dependencies folder. Afterwards root owns the dependencies and nobody else can
  write in them; the copies for the gates share these files (hard links).
- The read-only roles run no tests, no Stryker and no `ci:local` in the pod: a test is code of another agent, and it would run as the
  same user as the reviewer's `claude`, whose answer it could replace. They get the results of the gates instead.
- The output of `ci:local` is printed when it has finished, each line behind `    : `, so that it cannot look like a line of `run.sh`.
- The names of the folders and the commands refused to the reviewers are in `stack.pod` of `.claude/harness.json`
  (`.specify/scripts/harness_config.py` describes it). A base branch without that key stops `run.sh`: merge the harness change first.
- The pod keeps seven capabilities, for `run.sh` alone: change user, own files, stop processes (`job-template.yaml`). The kernel
  calls are limited by the runtime's seccomp default.

**What is left open:**
- A test runs as the same user as Vitest and can make it exit 0 although a test fails. GitHub CI has the same hole. What is left
  against it: the reviewers, the hidden tests, the person who reads the PR.
- Code that a session starts can read the Claude token and change the answer of its own session. For a writer the gates decide, not
  the answer; a reviewer runs no such code. The token goes away with the gateway (G-13).
  A kernel with Yama (Ubuntu's default, `ptrace_scope` 1) stops such code from writing the memory of `claude`; kind on Docker
  Desktop has no Yama, so there it works.
- The mutation report is written by the user who also runs the tests. The number of mutants is compared with the number Stryker
  prints before the first test, so mutants cannot be left out; their states could still be changed (not tried).
- `ci:local` has no time limit of its own, only the Job has. A hole in the kernel or the container runtime is out of scope.

**Tests:** `python3 k8s/agents/attacks/test_attacks.py` (CI, job `pod-attacks`) runs the real `run.sh` in containers with a fake `claude` that
attacks it. For each protection there is a control: with it removed, the attack must succeed. Behind a company proxy, set
`NODE_EXTRA_CA_CERTS` for the first run, which downloads the packages of the test app.
**Tried for real:** 2026-12-30, cluster `claude-demo`, mode `full`, tier `fast`: SUCCESS with one review round. The sessions ran as
2001, install, CI and Stryker as 2002, both without capabilities; `guard.mjs` and `.git` stayed root's.
**Not tried yet:** bug mode; `--change`; tier `strong`; a second review round.

### No plugins in the pod
`.claude/settings.json` turns on plugins for people. In the pod every session has a new home, so each one downloaded the whole
marketplace from GitHub again (about 10 MB, unpinned). `run.sh` writes `/etc/claude-code/managed-settings.json` with an empty
`strictKnownMarketplaces`: no marketplace is loaded, whatever `settings.json` lists. Hooks and deny rules of `settings.json` stay on.
The runs `real*` of the attacks check this with the real Claude Code. Settings managed by an organisation would come before this
file: `run.sh` then prints a `WARNING` with the word `marketplace`.

## One-time setup
```bash
claude setup-token                       # copy the value sk-ant-oat...
kind create cluster --name claude-demo
# Claude token only: the pod does not push or open PRs (collect.sh does that on this machine, with your gh)
kubectl create secret generic agent-secrets \
  --from-literal=CLAUDE_CODE_OAUTH_TOKEN='<sk-ant-oat...>'
# This repo is PUBLIC: do NOT set GH_READ_TOKEN (the pod clones anonymously). Add it only if the repo becomes private:
#   --from-literal=GH_READ_TOKEN='<github_pat_...>'
# That token is also in the container's /proc/1/environ (agents can read it), so use only a fine-grained token, for THIS repo ONLY,
# with ONLY the permission "Contents: Read-only", nothing else.
security find-certificate -c MWG -p /Library/Keychains/System.keychain > mwg-ca.pem
kubectl create configmap mwg-ca --from-file=mwg-ca.crt=mwg-ca.pem
bash k8s/egress/egress.sh apply          # the pods reach only the hosts of k8s/egress/allowlist.txt; dispatch.sh refuses to run without it
```
The PR's CI runs on GitHub's cloud runner (`.github/workflows/ci.yml`); no runner needs to be installed in kind.

**If you created `agent-secrets` with `GH_TOKEN` earlier: remove it from the Secret** (`envFrom` loads every key, the agents would see the write token).
With `GH_TOKEN` in the pod, `run.sh` FAILS at the very start (not just a warning: `unset` cannot remove the variable from `/proc/1/environ`):
```bash
kubectl patch secret agent-secrets --type=json -p='[{"op": "remove", "path": "/data/GH_TOKEN"}]'
```
This machine needs a logged-in `gh` (`gh auth login`) for `collect.sh`, the hidden tests and `watch-pr.sh`.

## Usage
```bash
# preview the manifests, create nothing in the cluster
bash k8s/agents/dispatch.sh example-task k8s/agents/tasks/EXAMPLE.md --title "<PR title>" --dry-run

# real run — the base branch must be pushed: the pod clones from origin. dispatch.sh waits for the pod, then calls collect.sh (opens the PR)
bash k8s/agents/dispatch.sh example-task k8s/agents/tasks/EXAMPLE.md --title "<PR title>"
bash k8s/agents/watch-pr.sh <pr-number>

# --no-wait: open the PR yourself once the job is done (log read with kubectl logs job/agent-<id>); --dry-run: no push, no PR
bash k8s/agents/collect.sh example-task [--dry-run]
```

### When the push or the PR failed
The pod's work is not lost when `git push` or `gh` fails on this machine (e.g. a web proxy answers 403): `collect.sh` prints
the command that finishes the job, `bash k8s/agents/collect.sh <job-id> --log <file> --base <branch>`. It needs `--log`
because the Job is deleted 10 minutes after it ends; a log read with `kubectl` is saved to `k8s/agents/logs/` for that.
- A second run repeats every check. A branch already on origin at **exactly** the artifact's commit is not pushed again; at
  another commit it is FAILED. Nothing is ever force-pushed. An open PR for that branch, base and commit is returned as it is.
- **The hidden tests do not run on a PR opened this way**: `RESULT: SUCCESS` of `collect.sh` does not mean they passed.
  `collect.sh` says so and prints the command that runs them (next section). The row of `runs.csv` is not changed either.

### Only the hidden tests (`--hidden-only`)
```bash
bash k8s/agents/dispatch.sh --hidden-only <PR number|url> [--base <branch>] [--bug <id>]
```
For an open PR whose hidden tests have not run: opened by a second run of `collect.sh`, dispatched with `--no-private` or
`--no-wait`, or `PRIVATE: SKIPPED` the first time. It starts no Job and no agent, and never escalates.
- **It runs the PR's code on this machine**, as the hidden run after a pod does. So it takes only an open PR of this repo (not
  a fork) on an `agent/<job-id>-<number>` branch into the base branch, and before anything is installed or run it checks
  again that every changed file is in `pod.agentAreas` of the config at the commit where the branch left the base (`--bug <id>`
  also allows `bugs/<id>/`). A person who pushed another file to that branch makes it a refusal: run the tests by hand.
- The commit it checks is the commit it runs, and it is printed. A branch that moved since `gh` was asked is refused: run it again.
- Last line `RESULT: HIDDEN-PASS pr=<url> commit=<sha>` (exit 0): the hidden tests passed on that commit, nothing more; it is
  not the result of the pod, the review or CI. Failed, refused or not run at all: `RESULT: FAILED reason=…`, exit 1.
- `runs.csv` gets a row of its own with `runtime` = `hidden-only` and no tier, model or result: leave it out when counting runs.

### Working from a spec (`--change`)
Specs are written by the spec harness (`.claude/CLAUDE.md`), in `specs/changes/NNN-<feature>/` (layout: `specs/changes/.gitkeep`).
```bash
# task generated from the spec ("-"), only T002 and T003 of tasks.md
bash k8s/agents/dispatch.sh example-be - --title "<PR title>" \
  --change 001-example-feature --tasks T002,T003 --dry-run
# or a hand-written task file + the "## Spec" section appended by run.sh
bash k8s/agents/dispatch.sh example-be k8s/agents/tasks/example-be.md --title "..." --change 001-example-feature
```
- `dispatch.sh` packs the whole `specs/` of this machine (except `archive/`) into the ConfigMap `task-<id>`: an **uncommitted spec works too**.
  In the pod, a file already on the base branch keeps the branch's version; uncommitted files are added to `.git/info/exclude`
  so they do not get into the PR.
- `run.sh` appends a `## Spec` section to the task: the change's path, the assigned task lines, the list of scenario IDs, which files the CODE
  roles read (`spec.md` requirements + ADRs + Data Model, `plan.md`, `tasks.md`) and the TEST roles read (scenarios, Edge Cases, NFR
  Verification, `checklists/edge-cases.md`, `## Test Strategy`). Every agent, the arbiter included, gets this section.
- An agent that finds the spec wrong or incomplete writes `SPEC_PROBLEM: ...`; these lines are collected into the "Spec" section of the PR, to go back to the spec harness.

### Model by difficulty (`tier`)
Every task line of `tasks.md` ends with ` — tier: fast (<reason>)` or ` — tier: strong (<reason>)`. The planner writes it,
the user approves it with the plan (`tasks.md` is in the hash of gate `plan`, so changing a tier reopens the gate), and
`dispatch.sh` turns it into a model name with `harness/tiers.yaml` (full model names: `opus` / `sonnet` are another model in each Claude Code version) and fills in `TIER`, `MODEL` and `MAX_FIX_ATTEMPTS` of the Job. All agents of the pod run use that model.
- Several tasks in one dispatch take the highest tier among them. A task without a valid tier stops `dispatch.sh`.
- Without `--change` there is no approved tier: the run uses `strong`, or what `--tier fast|strong` says.
- `fast` runs have no `code-planner` / `test-planner` session: each writer plans first and prints a `## Plan` section, which goes into the PR body.
- **Escalation, once:** `dispatch.sh` runs the same job again with `strong` when a `fast` run had `escalate_after` red CI gates,
  ended without approval with a mutation score below `MUTATION_MIN` (in both cases no PR is opened for the fast branch), or had failing
  hidden tests while its own run was a SUCCESS (its PR is already open: close it, the strong run opens another). The agents are never told that hidden tests failed.
- Every run that `dispatch.sh` waited for adds a row to `docs/harness/runs.csv` (not `--no-wait`). Compare tiers with
  `pod_result` (the pod's gates and review), not with `result`, which is also FAILED when only the PR could not be opened
  (`pr_result` = `failed`; this never starts an escalation).
- **Ceilings of one session** (`max_turns`, `max_usd` of `harness/tiers.yaml`, per label): Claude Code stops the session there.
  The values are provisional: no real run has given numbers yet; the `agent <role>: ... turns N` lines and the `limit_hits` of the
  `METRICS` line are what to set them from. A wrong or missing value stops `dispatch.sh` before the Job. The cost is checked after
  each answer, so a session can go over it by one answer. What a stopped session leaves:
  - a reviewer: no verdict, so the review is not approved, also when it wrote `VERDICT: APPROVE` before;
  - a writer: the files it wrote stay, and the gates decide as always;
  - it is no reason by itself to run a `fast` task again with `strong` (a session that runs in circles would do it again, for more
    money): `dispatch.sh` prints a `WARN`. The three reasons above still count.
- `run.sh` logs the model each session really used (`agent <role>: model used …`), and a `WARN` when it is not the one asked for. Model, tokens
  and cost come from Claude Code's JSON report, never from an agent's answer; `cost_usd` is its estimate at API prices, also
  on a subscription. A session without a readable report leaves the sums empty, and its answer (a `VERDICT` too) does not count.
- `backend: gateway` stops `dispatch.sh` for now: the pod does not go through the gateway yet (G-13).

### Stale hidden tests
A change with `MODIFIED` / `REMOVED` requirements makes the old hidden tests of those requirements wrong (`dispatch.sh` would report
`PRIVATE: FAIL` wrongly). When the plan is approved, `approval.py approve --gate plan` prints the number of affected files. The user runs, in
their own terminal (agents cannot run it: `guard.mjs` blocks every command naming the script):
```bash
python3 .specify/scripts/private_tests.py stale --change 004-example          # table removed / modified / mixed / unaffected
python3 .specify/scripts/private_tests.py quarantine --change 004-example --kind removed   # asks y/N; --kind modified|all|mixed
python3 .specify/scripts/private_tests.py restore --change 004-example        # moves back from the MANIFEST, never overwrites
```
`--kind all` = removed + modified, **not** the mixed files (files holding scenarios of several requirements, including requirements
the change does not touch): split them by hand per requirement, or use `--kind mixed` if losing the untouched part is acceptable (the command prints a warning
with those IDs before the y/N question; the `stale` table has a hint line about it).
Then open `claude --agent private-test-writer` to write new tests for the ADDED / MODIFIED requirements (one
file `<REQ-ID>.test.ts` per requirement). Quarantined files are in `<package>/test/private/_stale/<change>/` with `MANIFEST.txt`;
`run_private` of `dispatch.sh` does not copy the `_stale/` folder.

### Fixing a bug (`--bug`)
Steps a–e of the bug flow (skill `bug-fix-flow`: classify, `report.md`, reproduction test, investigate, root-cause approval) are still
done interactively on the local machine. Once the user has approved the root cause in their terminal (`approval.py` gate `root-cause`, which includes
the reproduction test named in the "Reproduction test" section of `report.md`), steps f–g go to the pod:
```bash
python3 .specify/scripts/approval.py verify --bug 20261125-example-bug     # must exit 0
bash k8s/agents/dispatch.sh example-bug - --title "<PR title>" --bug 20261125-example-bug --dry-run
```
- `dispatch.sh` checks `verify --bug`, reads Path / Name / scenario from `report.md` with `.specify/scripts/spec_parse.py`
  (exactly one of each line, visible, at column 0; no look-alike scenario ID) and checks that the Path is the test the
  root-cause gate hashed (`approval.py repro-path --bug <id>`), packs `bugs/<id>/` + the reproduction test into
  `bug.tgz` (ConfigMap `task-<id>`, with `bug.txt`, `repro.txt`, `scenario.txt`). Mode `full` only, never with `--change`.
- Pod: `verify --bug` again → commit `docs: bug record <id>` → PLAN skipped (code plan = the approved Root cause section) → RED: the
  reproduction test must FAIL, scenario gate on the bug's ID → commit `test: reproduce bug <id>` → GREEN → REVIEW (with
  security-reviewer) → `verify --bug` once more → a PR with a "## Bug" section.

## Notes
- Self-hosted AI gateway (LiteLLM, namespace `gateway`): see `k8s/gateway/README.md`. The agent Jobs do not use it yet (G-13).
- Stopping `dispatch.sh`: use Ctrl-C. After an escalation the `strong` run is a second `dispatch.sh` inside the first one,
  and `kill <pid>` of the outer one alone is not tested: check that the inner one has ended too.
- Every run (and every CI fix round) counts against the Claude subscription plan's limits.
- Do not set `ANTHROPIC_API_KEY` in the pod: if it is there, Claude Code uses it instead of the subscription token.
- The company proxy (MWG) re-signs HTTPS, so the ConfigMap `mwg-ca` and `NODE_EXTRA_CA_CERTS` are needed.
- **Time limits.** One run of `ci:local` gets 15 minutes (`CI_TIMEOUT`), Stryker 20 minutes per package (`STRYKER_TIMEOUT`), the RED run 10
  minutes per package (`RED_TIMEOUT`), all in `job-template.yaml`. At the limit every process of the gate is killed and the gate is
  not passed; the log says `TIMED OUT`. For `ci:local` this is a red gate like any other: the code-writer gets the output and one of
  its fix rounds, and only then the gate runs again. For Stryker there is no score, so the review is not
  approved; a `fast` task does not run again with `strong` for that (`mutation=none`), unless another package has a score that is too low.
- The limits of the gates can add up to more than the time of the whole Job (`activeDeadlineSeconds`: 90 minutes for `full`, 40 for
  `code-only`), e.g. three runs of `ci:local` and two packages with Stryker. When the Job ends first, the pod is killed: the log
  stops in the middle, there is no artifact and no PR, the commits of the pod are lost, and `dispatch.sh` prints
  `RESULT: FAILED reason=pod ended without a result line (job status: DeadlineExceeded)`. It does not run again with `strong`.
- A pod gets at most 2 CPUs and 3 GiB of memory (`resources` in `job-template.yaml`). On the small test app of `attacks/`, 2 CPUs were as
  fast as no limit, and 1 CPU was about 15% slower; measure again with a real app.
- The pod is kept 10 minutes after it ends (`ttlSecondsAfterFinished: 600`); the full pod logs are in `k8s/agents/logs/` (gitignored); the hidden-test logs are not there (see `dispatch.sh` above).
- The pod reaches only the hosts of `k8s/egress/allowlist.txt`, through a proxy (G-12, `k8s/egress/README.md`). After each job
  `dispatch.sh` prints what was refused. `RESULT: FAILED reason=network: ...` is about the network, not about the agent's
  work: no PR is opened and the task does not run again with `strong`. With `--no-wait`, compare `egress.sh state` yourself.
- Two tasks must never change the same file, or their PRs will conflict.
