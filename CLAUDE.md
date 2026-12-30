# AI-native harness

Harness skeleton (spec, code, test, CI, agent pod), no app code yet. An app built on this skeleton is a pnpm monorepo of the packages in `.claude/harness.json` (`frontend/`, `backend/`); its frameworks and storage are declared in section "App stack" below, and nowhere else.

## App stack
Declared once on `todo-base`; every other harness file points here. The test runner and the test / lint / typecheck
commands are not declared here: they are the stack profile in `.claude/harness.json` (`stack`). Exact versions are
pinned in each package's `package.json` (lockfile `pnpm-lock.yaml` committed). Agents never add, remove or upgrade a
dependency (`package.json` is a harness file): use what is installed.
- Packages:
  - `backend`: Node.js 22 (>= 22.18), TypeScript 6.0 (strictest flags, `backend/tsconfig.json`), ESM, Express 5.3,
    Zod 4.6 (request validation). `src/app.ts` exports `createApp()`; `src/main.ts` only starts the server on `PORT`
    (default 3000). Build: `tsc -p tsconfig.build.json` into `dist/`.
  - `frontend`: React 19.3, Vite 8.4 (`@vitejs/plugin-react` 6.3), TypeScript 6.0 (strictest flags,
    `frontend/tsconfig.json`), ESM. `index.html` → `src/main.tsx` → `src/App.tsx`. The dev server (port 5173) proxies
    `/api` to `http://localhost:3000`. ESLint 10 flat config (`eslint.config.js`: typescript-eslint 8
    `strictTypeChecked`, eslint-plugin-react-hooks 7).
- Storage: none. Data lives in memory in the backend process and is lost when it restarts. Start the app locally:
  `pnpm dev` (backend on 3000, frontend on 5173); no storage to start.
- Test notes:
  - Vitest 5, no globals: import `describe`, `it`, `expect`, `vi` from `vitest`.
  - Backend: `backend/test/public/<name>.test.ts`, environment `node`. Build the app with `createApp()` from
    `src/app.ts` and drive it with supertest (`request(app)`); never call `listen`, no port. A new `createApp()` per
    test gives fresh in-memory data.
  - Frontend UI component tests: `frontend/test/public/<name>.test.tsx`, environment `jsdom` (jsdom 29),
    `@testing-library/react` 16 + `@testing-library/user-event` 14 (`userEvent.setup()`), jest-dom matchers. Setup
    and `cleanup()` after each test are done by `frontend/vitest.setup.ts`; do not repeat them.
  - Mock HTTP only: in frontend tests with MSW 3 (`setupServer` from `msw/node`,
    `server.listen({ onUnhandledFrame: 'error' })` — MSW 3 renamed `onUnhandledRequest` — one server per test file;
    handlers may use relative `/api/...` URLs), never the app's own modules or components. Backend tests mock nothing (storage is in memory).
  - `test/private/**` is excluded by the `test` script of each package, not by the Vitest config (the hidden-test
    runner uses that config). Test file names must match `stack.testFile` (`*.test.ts` / `*.test.tsx`).
- Agent notes:
  - Versions newer than a model may know: TypeScript 6.0 (not 7: typescript-eslint supports < 6.1), Vite 8, Vitest 5,
    ESLint 10 (flat config only), Express 5 (a rejected promise in a handler goes to the error handler; Express 5
    path syntax), Zod 4, MSW 3, React 19. When unsure of an API, read its docs in `node_modules/<pkg>/` first.
  - Backend: relative imports end in `.ts` (`import { createApp } from './app.ts'`; tsc rewrites them to `.js`). No
    `enum`, `namespace` or constructor parameter properties (`erasableSyntaxOnly`). Read env vars as
    `process.env['NAME']`. Indexed access is `T | undefined` (`noUncheckedIndexedAccess`). Routes live under `/api`
    (the Vite proxy forwards the path unchanged). No module-level state: all data hangs off the `createApp()` call.
  - Frontend: relative imports without extension; call the backend with relative `/api/...` URLs.
  - `src/main.ts` / `src/main.tsx` only bootstrap: the pod's mutation gate skips them, so no logic there.
  - `frontend/index.html` (page title, `lang`) is outside the code-writer area.

## Commands
- Public tests (CI runs them, they must pass): `pnpm test`
- Tests of one package: `pnpm --filter backend test`, `pnpm --filter frontend test`
- Filter by test name: `pnpm --filter backend test -t=<scenario ID>` (with `=`, no space; a path argument may only start with
  `test/public/`). The `guard.mjs` hook blocks every other form of the test command, and blocks `test:private` / `typecheck:private` for every role.
- Lint: `pnpm lint`. Frontend typecheck: `pnpm --filter frontend typecheck`
- Typecheck test files (strict, constitution Principle IV; CI runs it): `pnpm --filter backend typecheck:test`, `pnpm --filter frontend typecheck:test` (`tsconfig.test.json`: `src` + `test/public`, never `test/private`)
- UI tests (webapp-testing): run Python with `.venv/bin/python`. Start the storage first, as the "Storage" item of `## App stack` says.
- UI test scripts go in `frontend/test/e2e/`. CI does not run them yet.

## Test conventions
- Framework: Vitest for both packages.
- New tests go in `<package>/test/public/`, file name `*.test.ts` (UI components: the file name the "Test notes" item of `## App stack` gives).
- UI component tests: set up as the "Test notes" item of `## App stack` says (test environment, testing library, cleanup). Mock only external things (HTTP and what that item lists), never the app's components.
- Do not read, edit or create files in `test/private/`.
- Mock only slow or external things (HTTP, DB, Redis). Do not assert on mocks.
- Do not change production code to make a test pass. If you suspect a bug, report it with evidence.
- What makes a scenario count as tested (one rule, `.specify/scripts/scenario_coverage.py`, used by the pod's scenario gate, `spec_check.py --stage archive` and `private_tests.py`): a test in `<package>/test/public/`, in a file matching `stack.testFile`, whose name STARTS with the scenario ID: an `it(...)` / `test(...)` call whose last argument is a function (arrow, function expression or identifier), or a `describe(...)` that holds at least one such test (pytest: `@pytest.mark.scenario("<ID>")` on a `def test*`). It does not count when the ID is only in a comment, in another string, in a helper file, or after other text in the name; nor for `.skip`, `.todo`, `.fails`, `.skipIf`, `.runIf`, an options object with a `skip` / `todo` / `fails` / `skipIf` / `runIf` key, `xit` / `xtest` / `xdescribe`, a call whose last argument is not a function (`test('ID')`, `test('ID', { timeout: 5 })`, `test('ID', undefined)`: Vitest reports them as todo), an empty describe, or anything inside a skipped describe. Policy: the reader never counts a non-test that the old rule rejected, except a deliberately built JSX text that reads like a call; it does count real tests the old line-based grep missed (multi-line calls, comments before the name, multi-line `.each` tables). A file the reader cannot parse (also: a bracket left open) counts for nothing and is named in the report: in a `.test.tsx`, keep JSX text that holds a quote (`<p>Don't</p>`) or `//` (a URL) in a string literal.
- Known limit: tests in `frontend/test/e2e/` (browser tests, allowed by the constitution) do not count for scenario coverage: CI does not run them. A scenario needs a test in `test/public/` as well.

## Agent workflow
- The main session only orchestrates: it assigns work to subagents and collects their results. It does not edit `src/` or `test/` itself (the hook `.claude/hooks/guard.mjs` blocks it).
- Order: `code-planner` + `test-planner` → `test-writer` (tests fail first) → `code-writer` (code makes them pass) → `code-reviewer` + `test-critic` + `security-reviewer` (may run in parallel, all three read-only). When there is a problem, go back to the matching writer.
- After `test-writer`: the main session runs the new tests itself (`pnpm --filter <package> test -t=<scenario ID>`), checks that they are red for the right reason (an assertion on the missing behaviour, not an import / syntax / setup error), then makes a SEPARATE COMMIT of only the test files (`test: <description>`) before assigning `code-writer`. Before opening the PR: `python3 .specify/scripts/red_check.py --base <base branch>` must PASS (CI job `red-check` checks it again on the git history).
- A HIGH/MEDIUM finding of `security-reviewer` is a serious problem: `test-writer` writes a test proving the vulnerability (e.g. user A calling user B's resource must be denied), `code-writer` fixes the code until it passes. A finding that shows the spec is missing a scenario: write `SPEC_PROBLEM`, go back to the spec harness.
- Write permissions: `code-writer` only `backend/src`, `frontend/src`, `frontend/public`; `test-writer` only `<package>/test/public`, `frontend/test/e2e`; `spec-writer`, `planner` only `specs/changes/`, `.specify/feature.json`. Nobody reads or edits `test/private`.
- Never ask one writer to fix the other writer's part (e.g. asking `test-writer` to change a test to match wrong code).
- Before assigning `test-writer` / `code-writer` work on a change: the main session runs `python3 .specify/scripts/approval.py verify --change <change>`. On an error (not approved, or spec / plan / tasks changed since the approval) stop and tell the user; only the user approves again, with that script's `approve` command in their own terminal.
- Editing a harness file (`.claude/`, `CLAUDE.md`, `package.json`, test config, `.github/`, `ci/`, `k8s/`) always needs the user's go-ahead first.
- Dispatching work to agents that run in a pod (kind), getting their PR opened (by `k8s/agents/collect.sh` on this machine) and watching GitHub Actions: use the skill `dispatch-agents` (`k8s/agents/README.md`).

## Bug-fix workflow
- The user reports a bug, a test fails unexpectedly, or the app behaves wrongly: follow the skill `bug-fix-flow`. No fix before the user has agreed to the root cause.
- Order: classify (which scenario is violated; when no scenario covers it, it is a spec gap: go to the spec harness) → `bugs/<id>/report.md` → RED (`test-writer` writes a reproduction test whose name starts with the scenario ID; it must fail exactly because of the bug) → investigate (`bug-investigator`, read-only) → root-cause gate (stop and wait for the user to agree) → GREEN (`code-writer` fixes one place at the source, at most 3 failed attempts) → review (`code-reviewer` + `test-critic` + `security-reviewer`).
- The main session writes the bug record `bugs/<id>/` (`report.md`, `investigation.md`, `fix.md`). That is the whole record: to go on in a new chat, only this folder is needed, not the old chat log.
- Never edit, delete or skip the reproduction test to make it pass; never edit `specs/`.

## Branches
- Base branch: `todo-base`. Change branches (`NNN-<name>`) start from it and their PRs merge into it. The skills and agents of the spec harness read the base branch name from this line; no other file hard-codes it.

## Spec (spec harness: `.claude/CLAUDE.md`)
- The spec harness (writes spec, plan, tasks) is part of the repo: rules in `.claude/CLAUDE.md`, principles in `.specify/memory/constitution.md`, agents `spec-writer` + `planner`, skills `speckit-*`, `spec-bootstrap`, `spec-edge-cases`, `spec-archive`. Specs are written in English. The machine needs Python 3.9+ with PyYAML.
- Order: `/spec-bootstrap` (once) → per change: `/speckit-specify` → `/speckit-clarify` → `/spec-edge-cases` → spec approval → `/speckit-plan` → `/speckit-tasks` → `/speckit-analyze` → plan + tasks approval → CODE/TEST (below) → `/spec-archive`.
- Layout of `specs/`: `_system/`, `capabilities/<domain>/<feature>/` (one living spec per feature; `states.md`, `rules.md`, `history.md` shared at domain level), `changes/NNN-<feature>/` (spec.md, plan.md, tasks.md, checklists/), `archive/`. Each folder is described in its `.gitkeep`.
- CODE agents read `spec.md` (requirement details, `## Architecture Decisions`, `## Data Model`), `plan.md`, `tasks.md`. TEST agents read the scenarios, `## Edge Cases & Error Handling`, the NFR Verification column of `spec.md`, `checklists/edge-cases.md`, `## Test Strategy` of `plan.md`.
- No agent edits `specs/`. Spec wrong or incomplete: write `SPEC_PROBLEM: <file> <section> <reason>`, go back to the spec harness.
- The name of every test starts with a scenario ID, e.g. `it('ABC-003-S2 ...')`. What counts as a test of a scenario: "Test conventions" above.
- Dispatching to agents in a pod: `dispatch.sh ... --change NNN-<feature> [--tasks T001,T002]` (`k8s/agents/README.md`, section "Working from a spec").

## CI
- `pnpm ci:local`: install → lint, typecheck, build frontend → build backend → `pnpm test`. It must print `CI PASSED`.
- PRs run the same pipeline through `.github/workflows/ci.yml` on GitHub's cloud runner (`ubuntu-latest`).
- Second job `spec-check`: unittests of the spec harness scripts + `python3 .specify/scripts/spec_check.py --stage spec --change <branch>`. It runs locally with that same command.
- Third job `red-check` (PRs only, skipped while there is no `package.json`): `python3 .specify/scripts/red_check.py --base origin/<base branch>` checks the RED → GREEN order on the git history (the first test commit fails at that commit, no `src` change comes before it). Locally: `python3 .specify/scripts/red_check.py --base <base branch>`.
- Fourth job `pod-attacks`: `python3 k8s/agents/attacks/test_attacks.py` attacks the real `k8s/agents/run.sh` in Docker containers, with a fake `claude` and no real token. It runs locally with that same command (needs Docker; skipped with the reason without it).

## Definition of done
Report a task as done only when `pnpm lint`, `pnpm --filter frontend typecheck` and `pnpm test` have just run and passed, with their output as evidence.

## Language
- Every file in this repo is written in English, as the Language rule of `.specify/memory/constitution.md` says: requirement documents in another language are translated to English before they go into `docs/requirements/`; user-facing product text is quoted verbatim in the product's language.
- Reply to the user in the language they write in.
