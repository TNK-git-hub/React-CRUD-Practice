# Local CI

CI (Continuous Integration) checks every change automatically, so broken code never reaches a PR.
The pipeline is [`local-ci.sh`](local-ci.sh). It runs in three places: your machine, the agent pods
(before they open a PR), and GitHub-hosted runners (`ubuntu-latest`) for every PR (`.github/workflows/ci.yml`).

```bash
pnpm ci:local        # from the repo root (or: bash ci/local-ci.sh)
```

> Don't use `pnpm ci`: that's a built-in pnpm command (clean reinstall of `node_modules`), not this script.

## Pipeline

```
setup:     install (pnpm install --frozen-lockfile --prefer-offline, = stack.commands.install)
frontend:  lint → typecheck → build
backend:   build
test:      pnpm test  (public tests of both packages, <package>/test/public)
                                    all ✅ → "CI PASSED", exit 0
                                    any ❌ → "CI FAILED", exit 1
```

- If install fails, nothing else runs.
- Inside a job the steps run in order, and the job stops at its first failing step (later steps are skipped).
- Every job still runs, so one run shows all the jobs that are broken.
- At the end it prints a ✅ / ❌ / ⏭ summary of every step.
- Private tests (`pnpm test:private`) are not part of this pipeline yet.

## Leftover build folders

A framework's build output folder (e.g. `frontend/.next/`) must be ignored by both git (`.gitignore`) and the
package's lint config, so it can't add false lint errors to a local run.

## Agents

The agent pods run `pnpm ci:local` after changing the code, and only open a PR if it passes. In the pod it is run by
`k8s/agents/run.sh` (`ci_gate`), once per round; the agents themselves run only the tests of their task.
See [`k8s/agents/README.md`](../k8s/agents/README.md).
