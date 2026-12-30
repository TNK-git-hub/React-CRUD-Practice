# Governance controls

The one list of controls of this harness. Each has a place that enforces it and a way to check it; a control without a
check is not `met` unless the check column says none and the reason is plain from the enforcing file.
`.specify/scripts/test_governance.py` (CI, job `spec-check`) fails when an ID is missing, a status is unknown, an open
control does not say what is missing, or a file named here does not exist.

Status: `met` = enforced now. `partial` = enforced in part, the last column says what is missing. `todo` = not enforced.

Order of work: G-12, G-09, G-11, G-05, G-14, G-24, G-18, G-03, G-04.

| ID | Group | Control | Enforced by | Checked by | Status | Missing |
| --- | --- | --- | --- | --- | --- | --- |
| G-01 | Cost | Budget per virtual key, per day (per change: not done) | Gateway | `k8s/gateway/check.sh`, budget step (needs the cluster) | partial | The agent pods do not use the gateway yet, so their spending is not capped |
| G-02 | Cost | Model by difficulty | `harness/tiers.yaml`, `k8s/agents/dispatch.sh` | `.specify/scripts/test_tiers.py`, `.specify/scripts/test_run_agent.py` (model really used); `docs/harness/runs.csv` | partial | One `fast` run in a real pod so far (2026-12-24); no `strong` run and no escalation there yet |
| G-03 | Cost | Small context: short `CLAUDE.md`, skills loaded on demand | harness-base | none | todo | A script that counts sizes and warns above a threshold |
| G-04 | Cost | Stable start of the prompt, for the vendor's cache | harness-base | none | todo | Needs the cache ratio of the gateway log |
| G-05 | Cost | Ceiling on output tokens and turns per session | Runtime + gateway | none | todo | Today only the time limit of the Job stops a session |
| G-06 | Permission | List of allowed tools and commands | `k8s/agents/run.sh` (`--allowedTools`), `.claude/settings.json` | `.specify/scripts/test_run_gates.py`, `.specify/scripts/test_stack_commands.py` | partial | The runtime-independent suite of forbidden actions is not written |
| G-07 | Permission | A person approves spec, plan, root cause | `.specify/scripts/approval.py` (hash) | `.specify/scripts/test_approval.py` | met | — |
| G-08 | Permission | Agents cannot run the commands meant for the user | `.claude/hooks/guard.mjs` + a TTY check | `.claude/hooks/guard-cases.mjs` | met | — |
| G-09 | Permission | Harness files are read-only for agents | In the pod: file owners and three Unix users (`k8s/agents/run.sh`, block `users`; `k8s/agents/job-template.yaml`). In a session on the user's machine: `.claude/hooks/guard.mjs` | `k8s/agents/attacks/test_attacks.py` (CI, job `pod-attacks`), `.claude/hooks/guard-cases.mjs` | partial | Enforced in the pod: attacked with a fake `claude` in containers, and one real run on kind (2026-12-30, mode `full`, tier `fast`). Not run in a pod yet: bug mode, `--change`, tier `strong`, a second review round. On the user's machine the guard is the only lock: code that a subagent starts (a test) can still write harness files there |
| G-10 | Isolation | Agents run in a pod, not on the Mac | `k8s/agents/job-template.yaml` | none | met | — |
| G-11 | Isolation | Gates run in a clean environment | `k8s/agents/run.sh`: every gate runs as its own user, on a new copy of the tree without ignored files, without the Claude token (`python3 -I -B -S`, snapshot of the gate tools) | `k8s/agents/attacks/test_attacks.py`, `.specify/scripts/test_red_gate.py` | partial | A test runs as the same user as its runner: it can make Vitest exit 0 (shown by the run `open-gate`; GitHub CI has the same hole) and could change the mutation report. No container of their own for the gates, and no time limit for `ci:local` |
| G-12 | Isolation | The agent pod reaches only the gateway and the registries it needs | `k8s/egress/egress.yaml` (NetworkPolicy + proxy) with `k8s/egress/allowlist.txt`; `k8s/agents/dispatch.sh` refuses to run without them | `k8s/egress/proxy.test.mjs`, `k8s/egress/scripts.test.mjs`, `.specify/scripts/test_egress.py`; in the pod `k8s/egress/preflight.mjs` | partial | Enforced for the agent pods, proven once on a throwaway kind cluster (`k8s/egress/README.md`). Open: data can leave through an allowed host; the network is open for about 0.5 s when a pod starts (no agent runs yet); a kindnet filter that fails without a restart of its pod is seen only by the checks between agent steps; `--no-wait` leaves the restart check to the user |
| G-13 | Isolation | The pod holds only a virtual key | k8s Secret | none | todo | The pod holds `CLAUDE_CODE_OAUTH_TOKEN`; `dispatch.sh` refuses `backend: gateway` until this is done |
| G-14 | Isolation | Limits on CPU, memory and time | `k8s/agents/job-template.yaml` | none | partial | Memory and time are limited, CPU is not |
| G-15 | Audit | Log of every model call: key, alias, model, tokens, cost | Gateway | `k8s/gateway/check.sh`, alias step (needs the cluster) | partial | Pod calls on the subscription do not go through it |
| G-16 | Audit | Session logs kept for a limited time, never committed | `.gitignore`; hidden-test logs outside the repo, mode 0700 (`dispatch.sh`) | `.specify/scripts/test_dispatch_hidden.py` (hidden-test logs only) | partial | Nothing deletes old files of `k8s/agents/logs/` or of the hidden-test log folder |
| G-17 | Audit | Who approved what | `approval.json` + the PR | none | met | — |
| G-18 | Data | Code goes only to allowed vendors | Gateway (vendor list) | none | todo | Waits for API keys; every vendor is allowed for now (answer of 2026-12-04) |
| G-19 | Data | Agents cannot read `.env` and secret files | `.claude/hooks/guard.mjs` | `.claude/hooks/guard-cases.mjs` | partial | Guard only on the user's machine. In the pod an agent cannot read root's files or environment, but it can read the Claude token of its own session, until the pod holds none (G-13) |
| G-20 | Quality | Hidden tests, mutation score, `spec_check`, CI | Gates + CI | `.specify/scripts/test_dispatch_private.py`, `.specify/scripts/test_dispatch_hidden.py`, `.specify/scripts/test_hidden_only.py`, `.specify/scripts/test_spec_check.py` | met | — |
| G-21 | Quality | The judge is another vendor than the coder | Gateway (`judge`) | none | todo | `judge` is a Claude model until `backend: gateway` |
| G-22 | Supply chain | Pinned versions of runtime, gateway, images, actions | This repository | `.specify/scripts/test_governance.py` | partial | Debian packages, the runner image of GitHub and the Node / Python patch version of `ci.yml` (`node-version: 22`, `python-version: "3.12"`) are not pinned |
| G-23 | Supply chain | Agents install no package or plugin outside the plan | `k8s/agents/run.sh` (`--allowedTools`; managed settings that refuse every plugin marketplace), area gates | `.specify/scripts/test_stack_commands.py`; plugins: `k8s/agents/attacks/test_attacks.py` (run `real`) | partial | No test that tries to install a package on a live session. Plugins are refused in the pod only, and settings managed by an organisation would replace the pod's file (`run.sh` prints a WARNING) |
| G-24 | Emergency stop | One command revokes the key of every pod | Gateway | `k8s/gateway/check.sh`, revocation step (needs the cluster) | partial | Stops nothing until the pods use the gateway key (G-13) |
