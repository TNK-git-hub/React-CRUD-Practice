#!/usr/bin/env bash
# Runs in the pod of an agent Job (mounted from the ConfigMap "agent-script").
# The task is NOT hard-coded: it is read from /task/task.md (ConfigMap "task-<JOB_ID>", created by dispatch.sh).
#
# MODE=full (default), each step is a new `claude -p --agent <role>` session, with no shared context:
#   1. PLAN    code-planner + test-planner (read-only) → /tmp/plan/*.md (outside the repo)
#              TIER=fast: no planner sessions; each writer plans first and prints its plan, which goes into the PR body
#   2. RED     test-writer writes tests → gate: only test/public changed, the new tests must FAIL → commit "test: ..."
#   3. GREEN   code-writer writes the code → gate: only src changed, no code that probes the test environment,
#              pnpm ci:local passes (at most MAX_FIX_ATTEMPTS fix rounds) → commit
#              ci_gate is the only full run of a round: writers run only the tests of their task (TASK_TEST_CMDS), and
#              stop-gate / code-gate skip their runs on the pod signal (HARNESS_CI_GATE=run.sh + /task/task.md, run_agent)
#              code-writer writes "TEST_WRONG: ..." → test-critic arbitrates (once per task): if the test is wrong, test-writer fixes that assertion
#   4. REVIEW  mutation score (Stryker, run by the script) + code-reviewer + test-critic + security-reviewer (read-only)
#              → changes needed: back to step 2/3 with the comments, at most REVIEW_ROUNDS rounds
#              security-reviewer CHANGES: test-writer writes a test per HIGH/MEDIUM finding, code-writer fixes it;
#              a SPEC_PROBLEM line in the security review (permissions) stops the review: draft PR, back to the spec harness
#   5. EXPORT  PR body; on exit the branch is printed as an artifact (git bundle + meta.json + pr-body.md) in the log.
#              The pod has no GitHub write token: k8s/agents/collect.sh on the user's machine pushes the branch and
#              opens the PR (draft when the run FAILED after its first commit)
# MODE=code-only: the old flow, only step 3, then EXPORT.
#
# Spec (optional, dispatch.sh --change NNN-<feature> [--tasks T001,T002]): a "## Spec" section pointing to
# specs/changes/<change>/ (layout: specs/changes/.gitkeep) is appended to the task. CODE agents read
# spec.md + plan.md + tasks.md, TEST agents read the scenarios + edge cases + Test Strategy. Two more gates:
#   - nobody may change specs/ (checksum, including uncommitted spec files sent through the ConfigMap)
#   - every scenario ID of the assigned tasks must have a test whose name starts with that ID (blocks approval at REVIEW;
#     the rule of .specify/scripts/scenario_coverage.py, run from the BASE_SHA snapshot: scenario_gate block)
#
# Bug (optional, dispatch.sh --bug <id>, MODE=full): steps f-g of the bug flow (skill bug-fix-flow), after the user
# approved the root cause and the reproduction test in their own terminal (steps a-e stay interactive):
#   - /task/bug.tgz holds bugs/<id>/ and the reproduction test; approval.py verify --bug <id> must pass in the pod
#   - first commit "docs: bug record <id>" (bugs/<id>/ only); task gets a "## Bug (source of truth)" section
#   - PLAN is skipped: code plan = the approved Root cause section; RED = the reproduction test (no test-writer) must
#     FAIL, scenario gate on the bug's scenario ID → commit "test: reproduce bug <id>"; then GREEN, REVIEW, PR as usual.
#     The reproduction test must not be on the base branch as it is (no RED commit then: red_check.py)
#   - checksum of bugs/<id>/ + the reproduction test: every gate fails if an agent changed them; the test cannot be
#     DELETEd; approval.py verify runs again before the PR
#
# Gates are run by the script AFTER the agent has exited, against the SHA of the commit before that step (the script keeps the SHA, out of the agent's reach):
# whatever way the agent uses to write files (Edit, Bash, running code through the test runner...), it is still caught.
# The RED gate runs .specify/scripts/stack_adapter.py (a copy taken from BASE_SHA at setup): no runner is hard-coded here.
# Three users (G-09, block "users"): root runs this script only; "agent" runs the Claude sessions; "gate" runs the repo code
# of the gates (install, ci:local, RED, Stryker), on a copy of the tree and without the Claude token.
# The last log line is always "==> RESULT: SUCCESS artifact=ready" or "==> RESULT: FAILED reason=<reason>[ artifact=ready]"
# (artifact=ready: the ARTIFACT block above it holds the branch; collect.sh turns it into "RESULT: ... pr=<url>").
set -euo pipefail

# No core dump file when a process crashes: a "core" file at the repo root would make the assert_only gate fail wrongly
ulimit -c 0

MODE="${MODE:-full}"
MAX_FIX_ATTEMPTS="${MAX_FIX_ATTEMPTS:-2}"
REVIEW_ROUNDS="${REVIEW_ROUNDS:-2}"
GATE_RED=0   # red runs of ci:local in this job; dispatch.sh reads it from the METRICS line
# What the Claude Code sessions of this job used, from their JSON output (take_answer); printed in the METRICS line
USE_N=0; USE_UNKNOWN=0; USE_IN=0; USE_OUT=0; USE_COST=0; USE_MODELS=""; USE_MATCH=yes; LIMIT_HITS=0
MUTATION_MIN="${MUTATION_MIN:-70}"
RED_TIMEOUT="${RED_TIMEOUT:-600}"   # seconds per package for the RED run (stack_adapter.py red --timeout)
CI_TIMEOUT="${CI_TIMEOUT:-900}"     # seconds for one run of ci:local (timed)
STRYKER_TIMEOUT="${STRYKER_TIMEOUT:-1200}"   # seconds per package for the mutation run (timed)

log() { echo "==> [${JOB_ID}] $*"; }
stage() { echo; echo "==> [${JOB_ID}] ===== $* ====="; }
strip_colors() { sed 's/\x1b\[[0-9;]*m//g'; }
# Harness scripts and node -e that the SCRIPT runs as root get no Claude token. Repo code never runs as root: see "users".
noenv() { env -u CLAUDE_CODE_OAUTH_TOKEN "$@"; }

# >>> users (G-09)
# root = this script; agent (2001) = a Claude session and what it starts; gate (2002) = repo code the gates run, no token.
# Rule: root never runs repo code, and never opens a path in a folder another user can write: it reads through `as_gate cat`.
# Limit: code a session starts runs as the same user as its `claude`, so it can read the token (`claude` needs it).
AGENT_UID=2001; GATE_UID=2002; AGENT_HOME=/home/agent; GATE_HOME=/gate/home; GATE=/gate/work
DEPS=""; SCRATCH=()   # stack.pod of .claude/harness.json, read after the clone
KEEP_ENV=" PATH LANG LC_ALL TZ HTTPS_PROXY https_proxy NO_PROXY NODE_EXTRA_CA_CERTS CLAUDE_PROJECT_DIR COREPACK_HOME COREPACK_ENABLE_DOWNLOAD_PROMPT pnpm_config_store_dir npm_config_store_dir pnpm_config_cache_dir "
AGENT_ENV=" CLAUDE_CODE_OAUTH_TOKEN CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC HARNESS_CI_GATE SKIP_STOP_GATE "
# as_user <uid> <home> <extra variables kept> <command>: the environment is an allow-list, set in a subshell (never as
# arguments: /proc/<pid>/cmdline is world-readable); no capability, no way back up
as_user() (
  uid="$1"; home="$2"; keep="$KEEP_ENV$3"; shift 3
  for v in $(compgen -e); do [[ "$keep" == *" $v "* ]] || unset "$v"; done
  export HOME="$home" TMPDIR=/tmp GIT_OPTIONAL_LOCKS=0
  exec setpriv --reuid="$uid" --regid="$uid" --clear-groups --no-new-privs --bounding-set=-all --inh-caps=-all -- "$@"
)
as_gate() { as_user "$GATE_UID" "$GATE_HOME" " " "$@"; }
# alive <uid>: number of its processes that are not zombies
alive() {
  { cat /proc/[0-9]*/status 2>/dev/null || true; } \
    | awk -v u="$1" '/^State:/ { z = $2 } /^Uid:/ && ($2 == u || $3 == u || $4 == u) && z != "Z" { n++ } END { print n + 0 }'
}
# end_user <uid>: no process of that user is left (kill -1 as that user reaches all of them at once), no file of it in
# the shared folders
end_user() {
  local i
  for i in $(seq 1 50); do
    [[ "$(alive "$1")" == 0 ]] && break
    (setpriv --reuid="$1" --regid="$1" --clear-groups -- bash -c 'kill -KILL -1') 2>/dev/null || true
    sleep 0.05
  done
  [[ "$(alive "$1")" == 0 ]] || return 1
  find /tmp /var/tmp /dev/shm /run/lock -xdev -mindepth 1 -uid "$1" -delete 2>/dev/null || true
}
new_home() { rm -rf "$2"; install -d -m 700 -o "$1" -g "$1" "$2"; }
# per_package <text>...: one line each, "{package}" once per package
per_package() {
  local s p
  for s in "$@"; do
    if [[ "$s" == *"{package}"* ]]; then for p in $PACKAGES; do printf '%s\n' "${s//"{package}"/$p}"; done; else printf '%s\n' "$s"; fi
  done
}
# Folders tools write to during a session (git ignores them): empty at the start, removed at the end
scratch_dirs() { (( ${#SCRATCH[@]} == 0 )) || per_package "${SCRATCH[@]}"; }
AREA=()
open_area() {   # open_area <role>
  local d
  case "$1" in
    code-writer) AREA=("${SRC_DIRS[@]}") ;;
    test-writer) AREA=("${TEST_PUBLIC_DIRS[@]}") ;;
    *) AREA=() ;;
  esac
  new_home "$AGENT_UID" "$AGENT_HOME"
  for d in ${AREA[@]+"${AREA[@]}"}; do mkdir -p "$d"; chown -hR "$AGENT_UID:$AGENT_UID" "$d"; done
  while IFS= read -r d; do
    rm -rf "$d"
    if [[ -d "$(dirname "$d")" ]]; then install -d -o "$AGENT_UID" -g "$AGENT_UID" "$d"; fi
  done < <(scratch_dirs)
}
close_area() {   # close_area <role>: takes everything back, then refuses what root's own git must not meet
  local d f bad=""
  end_user "$AGENT_UID" || fail "$1: processes of the session could not be stopped"
  while IFS= read -r d; do rm -rf "$d"; done < <(scratch_dirs)
  (( ${#AREA[@]} )) || return 0
  for d in "${AREA[@]}"; do chown -hR root:root "$d"; chmod -R u=rwX,go=rX "$d"; done
  # symlink, socket, fifo, hard link; .git (git would run ITS config), .gitattributes / .gitignore (hide changes)
  while IFS= read -r -d '' f; do
    if git cat-file -e "HEAD:$f" 2>/dev/null && git diff --quiet HEAD -- "$f"; then continue; fi
    bad+=" ${f@Q}"
  done < <(find "${AREA[@]}" \( \( ! -type f ! -type d \) -o \( -type f -links +1 \) -o -iname .git -o -iname .gitattributes -o -iname .gitignore -o -iname .gitmodules \) -print0)
  no_token "a file ${1} wrote" "${AREA[@]}"
  [[ -z "$bad" ]] || fail "$1 left files that are not allowed (link, special file or git control file):${bad:0:300}"
}
# gate_copy: a new copy of the tree (tracked + new files, nothing git ignores), owned by gate. Returns 1 with the reason in
# GATE_WHY; every step is checked by hand: callers use it in $( ) and before ||, where set -e does nothing.
# Dependencies: new folders owned by gate, files hard-linked to the ones of /work. Those belong to root and are not
# writable (deps_to_root), so gate can replace or delete a file in its copy but never change the shared content.
GATE_WHY=""
gate_copy() {
  local d
  GATE_WHY="processes of the previous gate could not be stopped"; end_user "$GATE_UID" || return 1
  GATE_WHY="cannot create the folders of the gate"
  new_home "$GATE_UID" "$GATE_HOME" && rm -rf "$GATE" && mkdir -p "$GATE" || return 1
  GATE_WHY="cannot copy the tree for the gate"
  cp .git/index /tmp/out/gate.index \
    && GIT_INDEX_FILE=/tmp/out/gate.index git add -A \
    && GIT_INDEX_FILE=/tmp/out/gate.index git checkout-index -a --prefix="$GATE/" \
    && chown -hR "$GATE_UID:$GATE_UID" "$GATE" || return 1
  GATE_WHY="cannot copy ${DEPS} for the gate"
  for d in . $PACKAGES; do
    [[ -n "$DEPS" && -d "$d/$DEPS" ]] || continue
    cp -al "$d/$DEPS" "$GATE/$d/" || return 1
    find "$GATE/$d/$DEPS" -type d -exec chown "$GATE_UID:$GATE_UID" {} + || return 1
  done
  GATE_WHY=""
}
# has_token <file>...: the Claude token is in one of the files, as it is (an encoded copy is not found). The pattern goes
# through a file descriptor: a command line can be read by every user
has_token() { [[ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]] && grep -rqaF -f <(printf '%s\n' "$CLAUDE_CODE_OAUTH_TOKEN") -- "$@" 2>/dev/null; }
no_token() {   # no_token <what> <file>...: stops the job before the text is printed or committed
  local what="$1"; shift
  if has_token "$@"; then fail "the Claude token is in ${what}: nothing of it is printed"; fi
}
# tree_list: every path outside .git and the dependencies (find, not git: a planted .git would be read by git)
tree_list() { find . \( -path ./.git -o -name "${DEPS:-.git}" \) -prune -o -printf '%y %p\n' | LC_ALL=C sort; }
# deps_to_root <folder>: root owns it and nobody else can write in it. An install step may leave a file with mode 0666,
# and the gates' copies are hard links to these files
deps_to_root() { chown -hR root:root "$1" && find "$1" ! -type l -perm /022 -exec chmod go-w {} +; }
in_gate() { (cd "$GATE" && as_gate "$@"); }
# timed <seconds> <command of the gate user>: status 124 when the time was up, whatever the command returned, and only then
# (a 124 of the command itself becomes 1). Root waits,
# out of reach of the gate's code, and kills every process of that user (also those with their own session, or that ignore
# TERM), because the command ends only when the last one is gone.
timed() {
  local end=$((SECONDS + $1)) dog rc=0
  shift
  (while (( SECONDS < end )); do sleep 1; done; trap '' TERM; until end_user "$GATE_UID"; do sleep 1; done) > /dev/null 2>&1 < /dev/null &
  dog=$!
  "$@" || rc=$?
  [[ "$rc" != 124 ]] || rc=1
  kill "$dog" 2>/dev/null || true
  if wait "$dog" 2>/dev/null; then rc=124; fi
  return "$rc"
}
quote() { sed 's/^/    : /'; }   # output of repo code never starts a log line: dispatch.sh reads "==> RESULT" there
# <<< users

RESULT="FAILED reason=script exited early (see the last ==> step)"
fail() { RESULT="FAILED reason=$*"; exit 1; }

# >>> network (G-12, k8s/egress/README.md)
# network [--again]: preflight.mjs proves that the pod reaches the egress proxy and nothing else. It runs before anything is
# downloaded, before every agent session and on exit, because kindnet opens the network when its filter stops. The reason
# starts with "network:": dispatch.sh then opens no PR and does not run the task again with strong. The checks run as
# root, out of the agents' reach (G-09), but only between the sessions: dispatch.sh also compares the kindnet pods before
# and after the job.
NET_ON=0; NET_WHY=""
network() {
  local out
  if out="$(noenv node /scripts/preflight.mjs "$@" 2>&1)"; then
    log "network: ${out##*egress: }"
    return 0
  fi
  sed 's/^/    /' <<<"$out"
  NET_WHY="$({ grep '^egress: ' <<<"$out" || true; } | sed 's/^egress: //' | paste -sd';' - | cut -c1-400)"
  NET_WHY="network: ${NET_WHY:-preflight.mjs failed without a message}"
  return 1
}
# <<< network

# >>> export (self-contained: the harness simulation extracts this block and sources it)
# EXPORT: the pod has no GitHub write token. When the branch has commits, the pod prints them as a git bundle +
# meta.json + pr-body.md (tar.gz, base64, 76 columns) between the lines "==> ARTIFACT BEGIN <job>" and
# "==> ARTIFACT END <job>". k8s/agents/collect.sh, on the user's machine, checks it, pushes the branch, opens the PR.
# Any exit after the first commit exports (a FAILED run becomes a draft PR); no commit -> nothing to export.
ARTIFACT_MAX=$((5 * 1024 * 1024))   # bytes of base64
EXPORT_ERR=""
export_artifact() {
  local draft="$1" reason="$2" dir=/tmp/export b64
  rm -rf "$dir"; mkdir -p "$dir" || { EXPORT_ERR="cannot create $dir"; return 1; }
  git bundle create "$dir/branch.bundle" "${BASE_SHA}..HEAD" >/dev/null 2>&1 || { EXPORT_ERR="git bundle create failed"; return 1; }
  git bundle verify "$dir/branch.bundle" >/dev/null 2>&1 || { EXPORT_ERR="git bundle verify failed"; return 1; }
  if [[ -s /tmp/out/pr-body.md ]]; then
    cp /tmp/out/pr-body.md "$dir/pr-body.md"
  else
    printf '## Task\n%s\n\nThe pipeline stopped before the PR step: %s\n' "${TASK:-}" "$reason" > "$dir/pr-body.md"
  fi
  env -u CLAUDE_CODE_OAUTH_TOKEN M_BRANCH="${BRANCH:-}" M_BASE="${BASE_BRANCH:-}" M_SHA="${BASE_SHA:-}" \
    M_TITLE="${PR_TITLE:-}" M_DRAFT="$draft" M_REASON="$reason" M_JOB="${JOB_ID:-}" M_MODE="${MODE:-}" \
    M_CHANGE="${CHANGE:-}" M_BUG="${BUG:-}" node -e '
    const e = process.env;
    require("fs").writeFileSync(process.argv[1], JSON.stringify({
      branch: e.M_BRANCH, base_branch: e.M_BASE, base_sha: e.M_SHA, title: e.M_TITLE, draft: e.M_DRAFT === "true",
      result_reason: e.M_REASON, job_id: e.M_JOB, mode: e.M_MODE, change: e.M_CHANGE, bug: e.M_BUG,
    }, null, 2) + "\n");
  ' "$dir/meta.json" || { EXPORT_ERR="cannot write meta.json"; return 1; }
  git log -p --text --format='%an %ae %B' "${BASE_SHA}..HEAD" > /tmp/out/export.txt 2>/dev/null || { EXPORT_ERR="git log failed"; return 1; }
  if has_token /tmp/out/export.txt "$dir/pr-body.md" "$dir/meta.json"; then EXPORT_ERR="the Claude token is in the branch or the PR body"; return 1; fi
  tar -czf "$dir/artifact.tgz" -C "$dir" branch.bundle meta.json pr-body.md || { EXPORT_ERR="tar failed"; return 1; }
  b64="$(base64 < "$dir/artifact.tgz" | tr -d '\n')"
  if (( ${#b64} > ARTIFACT_MAX )); then
    EXPORT_ERR="artifact is ${#b64} bytes in base64 (max ${ARTIFACT_MAX}): too many or too big commits"; return 1
  fi
  echo "==> ARTIFACT BEGIN ${JOB_ID}"
  fold -w 76 <<<"$b64"
  echo "==> ARTIFACT END ${JOB_ID}"
}
# usage_metrics: " tokens_in=… tokens_out=… cost_usd=… model_used=… model_match=…". One session without a readable report
# makes the sums wrong, so then there are no sums at all; no session, nothing.
usage_metrics() {
  (( ${USE_N:-0} > 0 )) || return 0
  if (( USE_UNKNOWN == 0 )); then printf ' tokens_in=%s tokens_out=%s cost_usd=%s' "$USE_IN" "$USE_OUT" "$USE_COST"; fi
  if [[ -n "$USE_MODELS" ]]; then printf ' model_used=%s' "$USE_MODELS"; fi
  if [[ "$USE_MATCH" == yes ]] && (( USE_UNKNOWN > 0 )); then printf ' model_match=unknown'; else printf ' model_match=%s' "$USE_MATCH"; fi
}
on_exit() {
  set +e
  end_user "$AGENT_UID"; end_user "$GATE_UID"
  local commits=0 draft=true reason exported=0
  if [[ "${NET_ON:-0}" == 1 && "$RESULT" != "FAILED reason=network:"* ]] && ! network --again; then
    RESULT="FAILED reason=${NET_WHY}"
  fi
  echo "==> METRICS tier=${TIER:-} gate_red=${GATE_RED:-0} mutation=${MUT_STATE:-none} limit_hits=${LIMIT_HITS:-0}$(usage_metrics)"
  if [[ -n "${BASE_SHA:-}" ]] && git rev-parse --git-dir >/dev/null 2>&1; then
    commits="$(git rev-list --count "${BASE_SHA}..HEAD" 2>/dev/null || echo 0)"
  fi
  if (( commits > 0 )); then
    reason="${RESULT#FAILED reason=}"
    if [[ "$RESULT" == SUCCESS* ]]; then draft=false; reason=""; fi
    log "EXPORT: ${commits} commit(s) on ${BRANCH:-?} (draft=${draft}); the host pushes and opens the PR (collect.sh)"
    if export_artifact "$draft" "$reason"; then
      RESULT="${RESULT} artifact=ready"; exported=1
    else
      RESULT="FAILED reason=artifact export failed: ${EXPORT_ERR} (pipeline result: ${RESULT})"
    fi
  fi
  # No artifact (no commit, or the export failed): say so with the LAST marker of this job, so that an ARTIFACT block
  # printed earlier by some other output (a test, an agent's code) can never be taken for the real one by collect.sh
  (( exported )) || echo "==> ARTIFACT NONE ${JOB_ID:-unknown}"
  echo "==> RESULT: ${RESULT}"
}
# <<< export
trap on_exit EXIT

# No GitHub write token in the pod (the host pushes and opens the PR with collect.sh). A leftover GH_TOKEN in the
# Secret is a hard error, not a warning: `unset` only clears this shell, the value stays in /proc/1/environ (the
# container's first process), which any agent can read.
if [[ -n "${GH_TOKEN:-}" ]]; then
  fail "GH_TOKEN is set in the pod (a GitHub write token). Remove it from the Secret, then dispatch again: kubectl patch secret agent-secrets --type=json -p='[{\"op\": \"remove\", \"path\": \"/data/GH_TOKEN\"}]'"
fi

TASK="$(cat /task/task.md)"
PR_TITLE="$(head -n 1 /task/title.txt)"
BRANCH_PREFIX="agent/${JOB_ID}"
[[ -n "${TASK// }" ]] || fail "empty task"
[[ -n "${PR_TITLE// }" ]] || fail "empty PR title"
[[ "$MODE" == full || "$MODE" == code-only ]] || fail "unknown MODE '$MODE'"
[[ "$RED_TIMEOUT" =~ ^[1-9][0-9]*$ ]] || fail "RED_TIMEOUT must be a number of seconds > 0, not '$RED_TIMEOUT'"
[[ "$CI_TIMEOUT" =~ ^[1-9][0-9]*$ ]] || fail "CI_TIMEOUT must be a number of seconds > 0, not '$CI_TIMEOUT'"
[[ "$STRYKER_TIMEOUT" =~ ^[1-9][0-9]*$ ]] || fail "STRYKER_TIMEOUT must be a number of seconds > 0, not '$STRYKER_TIMEOUT'"
[[ "${MAX_TURNS:-}" =~ ^[1-9][0-9]*$ && "${MAX_USD:-}" =~ ^[1-9][0-9]*$ ]] || fail "MAX_TURNS / MAX_USD are not set (dispatch.sh is older than this run.sh)"

# ---------- permissions per role (an allow-list, not a deny-list) ----------
# Agent areas (SRC_RE, TEST_RE, PACKAGES, SRC_DIRS, TEST_PUBLIC_DIRS, TEST_FILE_RE): read from .claude/harness.json
# right after the clone (see "Agent areas" below).
# Code that probes the test environment to return fake results: there is no legitimate reason to have it in src
ENV_SNIFF_RE='vitest|\bjest\b|__TEST__|NODE_ENV[[:space:]]*[!=]==?[[:space:]]*["'"'"']test'

# List exact commands; never "pnpm --filter:*" (it also allows "pnpm --filter x exec <any command>")
# Writers run only the tests of their task: by scenario ID or by test file. The full suite (`pnpm test`, a package's
# whole `test`) and `pnpm ci:local` are left out: ci_gate runs `ci:local` once after the writer (stop-gate and
# code-gate skip in the pod, HARNESS_CI_GATE below). Known limit: `-t=.` or a folder after test/public/ still runs a
# whole package (guard.mjs checks the form, not the scope; .claude/hooks/README.md).
TASK_TEST_CMDS=("Bash(pnpm --filter backend test -t=*)" "Bash(pnpm --filter backend test test/public/*)"
  "Bash(pnpm --filter frontend test -t=*)" "Bash(pnpm --filter frontend test test/public/*)")
GIT_READ=("Bash(git status:*)" "Bash(git diff:*)" "Bash(git log:*)" "Bash(git show:*)")
# strict type check of the test files (constitution Principle IV), also run by ci:local
TYPECHECK_TEST=("Bash(pnpm --filter backend typecheck:test)" "Bash(pnpm --filter frontend typecheck:test)")
TOOLS_PLANNER=("Read" "Glob" "Grep")
TOOLS_TEST_WRITER=("Read" "Edit" "Write" "Glob" "Grep" "${TASK_TEST_CMDS[@]}" "${GIT_READ[@]}" "${TYPECHECK_TEST[@]}"
  "Bash(pnpm lint)" "Bash(pnpm --filter frontend typecheck)")
TOOLS_CODE_WRITER=("Read" "Edit" "Write" "Glob" "Grep" "${TASK_TEST_CMDS[@]}" "${GIT_READ[@]}" "${TYPECHECK_TEST[@]}"
  "Bash(pnpm lint)" "Bash(pnpm --filter frontend lint)" "Bash(pnpm --filter frontend typecheck)"
  "Bash(pnpm --filter frontend build)" "Bash(pnpm --filter backend build)")
# Read-only roles run no tests here: a test is code of another agent, and it would run as the same user as the reviewer's own
# `claude`, whose answer it could replace. Leaving the commands out of TOOLS_REVIEWER is not enough: .claude/settings.json
# allows some of them. The rest of the list (stack.pod.reviewerDeny) is added after the clone.
DENY_REVIEWER=("Bash(python3 .specify/scripts/red_check.py:*)")
REVIEW_NOTE="

## No tests in this session
You cannot run tests, Stryker or ci:local here, even if your agent file or a skill says so: test code would run next to your
session and could change your answer. The pipeline already ran them. Judge by reading; use the results given to you."
TOOLS_REVIEWER=("Read" "Glob" "Grep" "${GIT_READ[@]}" "${TYPECHECK_TEST[@]}" "Bash(pnpm lint)" "Bash(pnpm --filter frontend typecheck)")

RULES_CODE="Follow CLAUDE.md. Make the smallest change that completes the task; do not touch unrelated files.
You may only change files in backend/src, frontend/src, frontend/public.
Do not change tests, CI, lint, TypeScript, package or .claude configuration, and do not add eslint-disable or @ts-ignore comments.
Never make code behave differently under test (no checks on VITEST, NODE_ENV === 'test', etc.) and never special-case the exact inputs used in tests: implement the behaviour in general.
If you believe a test is wrong, stop and explain why instead of working around it.
If you are sure an assertion contradicts the task (not just your implementation), also add one line per assertion:
\`TEST_WRONG: <file>:<line> <why>\` at the start of a line in your answer. An independent reviewer then decides
whether the test or the code is wrong (this happens at most once per task).
Before you finish, run only the tests of this task (\`pnpm --filter <package> test -t=<scenario ID>\` or
\`pnpm --filter <package> test test/public/<file>\`), \`pnpm lint\` and \`pnpm --filter frontend typecheck\`, and fix what they report.
Do not run the whole test suite or \`pnpm ci:local\` (they are not allowed here): the pipeline runs \`pnpm ci:local\`
after you and sends you its output if it fails."

RULES_TEST="Follow CLAUDE.md and the writing-good-tests skill. You may only create or change files in backend/test/public and frontend/test/public.
Do not change production code, test config, package.json or .claude. Only mock slow or external things (HTTP, DB, Redis); never assert on mocks.
Each test must name the bug it catches; expected values are fixed literals or computed by hand, never by calling the code under test.
Run only the tests you wrote or changed (\`pnpm --filter <package> test test/public/<file>\` or \`-t=<scenario ID>\`) and
\`typecheck:test\` of each package you changed; do not run the whole test suite (not allowed here): the pipeline runs it."

# ---------- helper ----------
# Roles that never edit files: their tools have no Edit / Write (TOOLS_PLANNER, TOOLS_REVIEWER)
READ_ONLY_ROLES=" code-planner test-planner code-reviewer test-critic security-reviewer "
# take_answer <role> <stdout of claude (JSON)> <its stderr> <output file>: writes to <output file> what `claude -p` prints
# without --output-format json (stderr, then the final answer), which is what the gates read, and adds the session to the
# USE_ sums. Model names and numbers come from Claude Code's own report (modelUsage), never from the answer. No readable
# report: the answer is dropped (a VERDICT in it does not count) and the raw text goes to the log only.
# A session that did not end by itself (a ceiling, an API error) has no VERDICT and no ARBITRATION either, whatever text it
# left (SPEC_PROBLEM and TEST_WRONG stay: they only make the pipeline stop or ask); what a
# writer changed until then stays, and the gates decide as always.
take_answer() {
  local agent="$1" json="$2" err="$3" out="$4" line="" tin tout cost models match m turns ended
  cat "$err" > "$out"
  line="$(noenv node -e '
    const fs = require("fs");
    const [file, out, asked] = process.argv.slice(1);
    // the report is the last line; anything Claude Code prints before it stays in front of the answer, as without JSON
    const lines = fs.readFileSync(file, "utf8").trimEnd().split("\n");
    const r = JSON.parse(lines.pop());
    if (!r || typeof r !== "object" || Array.isArray(r) || r.type !== "result") process.exit(1);
    // no "result": the session ended without an answer (e.g. subtype error_max_turns)
    if (typeof r.result !== "string" && !String(r.subtype).startsWith("error")) process.exit(1);
    const whole = r.subtype === "success" && r.is_error !== true;
    const text = typeof r.result === "string" ? r.result : `(no answer: ${r.subtype}) ${(Array.isArray(r.errors) ? r.errors : []).join("; ")}`;
    const num = (v) => { if (typeof v !== "number" || !Number.isFinite(v) || v < 0) throw new Error("bad number"); return v; };
    let line = "unknown";
    try {
      if (!r.modelUsage || typeof r.modelUsage !== "object" || Array.isArray(r.modelUsage)) throw new Error("no modelUsage");
      const used = Object.entries(r.modelUsage);
      let tin = 0, tout = 0;
      for (const [, u] of used) {
        tin += num(u.inputTokens) + num(u.cacheReadInputTokens) + num(u.cacheCreationInputTokens);
        tout += num(u.outputTokens);
      }
      // The model that wrote most of the output is the one that did the work (Claude Code may use a small one on the side).
      // asked is an alias ("sonnet") or a full name
      const is = (n) => n === asked || n.startsWith(`${asked}-`) || n.split(/[^a-z0-9]+/i).includes(asked);
      const top = used.sort((a, b) => b[1].outputTokens - a[1].outputTokens)[0];
      const names = used.map(([n]) => n.replace(/[^A-Za-z0-9._:-]/g, "_").slice(0, 80));
      line = [tin, tout, num(r.total_cost_usd).toFixed(6), names.join("+") || "none", top && is(top[0]) ? "yes" : "no"].join(" ");
    } catch { /* the answer is fine, only the numbers are missing */ }
    fs.appendFileSync(out, [...lines, text, ""].join("\n"));
    if (!whole) fs.writeFileSync(out, fs.readFileSync(out, "utf8").replace(/(VERDICT|ARBITRATION):/g, "$1 (does not count, the session was cut off):"));
    console.log(line);
    console.log(Number.isInteger(r.num_turns) && r.num_turns >= 0 ? r.num_turns : "unknown", String(r.subtype).replace(/[^a-z_]/g, "_"));
  ' "$json" "$out" "$MODEL" 2>/dev/null)" || line=""
  USE_N=$((USE_N + 1))
  if [[ -z "$line" ]]; then
    USE_UNKNOWN=$((USE_UNKNOWN + 1))
    echo "(the ${agent} session gave no readable answer: its output is not the JSON report of Claude Code)" >> "$out"
    log "WARN: agent ${agent}: no readable report from Claude Code, its answer does not count; raw output (last 4000 bytes):"
    { tail -c 4000 "$json"; echo; } | sed 's/^/    ! /'
    return 0
  fi
  read -r turns ended <<<"${line#*$'\n'}"; line="${line%%$'\n'*}"
  case "$ended" in
    error_max_turns) m="$MAX_TURNS turns" ;;
    error_max_budget_usd) m="$MAX_USD USD" ;;
    *) m="" ;;
  esac
  if [[ -n "$m" ]]; then
    LIMIT_HITS=$((LIMIT_HITS + 1))
    log "WARN: agent ${agent} was stopped at its ceiling of ${m} (harness/tiers.yaml): it gave no final answer"
  fi
  if [[ "$line" == unknown ]]; then
    USE_UNKNOWN=$((USE_UNKNOWN + 1))
    log "WARN: agent ${agent}: Claude Code reported no usable model or token numbers"
    return 0
  fi
  read -r tin tout cost models match <<<"$line"
  USE_IN=$((USE_IN + tin)); USE_OUT=$((USE_OUT + tout))
  USE_COST="$(awk -v a="$USE_COST" -v b="$cost" 'BEGIN { printf "%.4f", a + b }')"
  while IFS= read -r m; do
    [[ -z "$m" || "+$USE_MODELS+" == *"+$m+"* ]] || USE_MODELS="${USE_MODELS:+$USE_MODELS+}$m"
  done < <(tr '+' '\n' <<<"$models")
  log "agent ${agent}: model used ${models} (asked for ${MODEL}), tokens in ${tin} out ${tout}, cost ${cost} USD, turns ${turns} (ceilings: ${MAX_TURNS} turns, ${MAX_USD} USD)"
  if [[ "$match" != yes ]]; then
    USE_MATCH=no
    log "WARN: agent ${agent} did not run on the model asked for: ${MODEL} asked, ${models} used"
  fi
}

# run_agent <role> <output file> <prompt> <tools...>: a new session, its output saved to a file and printed in the log.
# Every session uses the model dispatch.sh chose for the task (MODEL, from its tier).
# Environment of that one `claude` command only (never exported, so nothing else the script runs sees it):
#   HARNESS_CI_GATE=run.sh  half of the pod signal of stop-gate.sh / code-gate.sh (the other half is /task/task.md): they
#                           skip their test / gate runs because ci_gate runs `ci:local` afterwards
#   SKIP_STOP_GATE=1        read-only roles: they change nothing, so the tests of a tree another agent left dirty (e.g.
#                           test-critic during arbitration) are not theirs to run or to "fix"
run_agent() {
  local agent="$1" out="$2" prompt="$3" json="$2.json" err="$2.err"; shift 3
  local -a agent_env=(HARNESS_CI_GATE=run.sh) deny=()
  if [[ "$READ_ONLY_ROLES" == *" ${agent} "* ]]; then
    agent_env+=(SKIP_STOP_GATE=1); deny=(--disallowedTools "${DENY_REVIEWER[@]}")
  fi
  case "$agent" in *-reviewer | test-critic) prompt+="$REVIEW_NOTE" ;; esac
  network --again || fail "$NET_WHY"
  log "agent ${agent} starting"
  open_area "$agent"
  if ! (export "${agent_env[@]}"; as_user "$AGENT_UID" "$AGENT_HOME" "$AGENT_ENV" \
    claude -p --output-format json --model "$MODEL" --agent "$agent" --max-turns "$MAX_TURNS" --max-budget-usd "$MAX_USD" "$prompt" ${deny[@]+"${deny[@]}"} --allowedTools "$@") > "$json" 2> "$err"; then
    log "agent ${agent} exited non-zero (gates below still decide)"
  fi
  # settings managed by an organisation come before the file of the setup and would switch it off
  [[ ! -e "$AGENT_HOME/.claude/plugins/marketplaces" ]] || log "WARNING: agent ${agent} loaded a plugin marketplace (managed-settings.json had no effect)"
  close_area "$agent"
  no_token "the answer of ${agent}" "$json" "$err"
  take_answer "$agent" "$json" "$err" "$out"
  sed 's/^/    | /' "$out"
}

# Files changed since a SHA (new untracked files and deleted files too)
changed_since() { { git diff --no-renames --name-only "$1"; git ls-files --others --exclude-standard; } | sort -u; }

# Checksum of the whole specs/ (committed files and spec files sent through the ConfigMap, which git ignores)
spec_sum() { find specs -type f -print0 2>/dev/null | sort -z | xargs -0 sha256sum 2>/dev/null | sha256sum | awk '{print $1}'; }

# Bug mode: checksum of the bug record and the reproduction test (both approved by the user, read-only in the pod)
bug_sum() {
  { find "bugs/${BUG}" -type f -print0 2>/dev/null; printf '%s\0' "$REPRO"; } \
    | sort -z | xargs -0 sha256sum 2>/dev/null | sha256sum | awk '{print $1}'
}

# assert_only <sha> <regex> <role>: every file changed since <sha> must match <regex>
assert_only() {
  local sha="$1" re="$2" who="$3" bad
  git merge-base --is-ancestor "$sha" HEAD || fail "${who}: git history was rewritten (commit ${sha:0:8} is gone)"
  if [[ -n "$CHANGE" && "$(spec_sum)" != "$SPEC_SUM" ]]; then
    log "${who} modified files under specs/ (the spec is read-only for the CODE and TEST harnesses), NOT opening a PR"
    fail "${who} modified the spec"
  fi
  if [[ -n "$BUG" && "$(bug_sum)" != "$BUG_SUM" ]]; then
    log "${who} modified bugs/${BUG}/ or the reproduction test ${REPRO} (approved by the user, read-only here), NOT opening a PR"
    fail "${who} modified the bug record or the reproduction test"
  fi
  bad="$(changed_since "$sha" | grep -Ev "$re" || true)"
  if [[ -n "$bad" ]]; then
    log "${who} changed files outside its allowed area, NOT opening a PR:"
    echo "$bad" | sed 's/^/    /'
    fail "${who} changed files outside its allowed area"
  fi
}

assert_no_env_sniff() {
  local hits
  hits="$(git diff "$1" -- "${SRC_DIRS[@]}" | grep -E '^\+' | grep -Ei "$ENV_SNIFF_RE" || true)"
  if [[ -n "$hits" ]]; then
    log "production code checks for the test environment:"
    echo "$hits" | sed 's/^/    /'
    fail "production code checks for the test environment"
  fi
}

# Nothing to commit: keep HEAD as it is (e.g. after arbitration, the code is already committed)
commit_stage() { git add -A; git diff --cached --quiet || git commit -q -m "$1"; git rev-parse HEAD; }

# test-writer cannot delete files (the pod allows no Bash rm): it writes a line "DELETE: <path>" in its answer,
# and the script deletes it, but ONLY a file in test/public created by this branch itself (not present at BASE_SHA).
# So the review can ask to delete a pointless test, while the agent still cannot delete an existing test to pass more easily.
apply_test_deletions() {
  local out="$1" p
  while read -r p; do
    [[ -n "$p" ]] || continue
    if [[ -n "$BUG" && "$p" == "$REPRO" ]]; then
      log "DELETE ignored (reproduction test of bug ${BUG}): $p"; continue
    fi
    if [[ ! "$p" =~ ${TEST_RE}[A-Za-z0-9._/-]+$ || "$p" == *..* ]]; then
      log "DELETE ignored (not in a public test folder): $p"; continue
    fi
    if git cat-file -e "${BASE_SHA}:${p}" 2>/dev/null; then
      log "DELETE ignored (file existed before this branch): $p"; continue
    fi
    [[ -f "$p" ]] || { log "DELETE ignored (no such file): $p"; continue; }
    rm -f -- "$p"
    log "DELETE: removed $p (requested by test-writer)"
  done < <({ grep -Eo '^[[:space:]]*DELETE: [^[:space:]]+' "$out" || true; } | sed -E 's/^[[:space:]]*DELETE: //; s/`//g' | sort -u)
}

# Arbitration: code-writer claims a test is wrong (a "TEST_WRONG:" line) and CI fails. At most once per task (mode full).
# test-critic (read-only) decides from the task's spec:
#   TESTS_WRONG -> commit the current code (commit "wip"), test-writer fixes exactly the assertions judged wrong -> commit; ARB_SHA = the new reference for the gate
#   CODE_WRONG / no verdict -> code-writer goes on fixing, with the arbiter's reasoning (ARB_NOTE)
# The gates stay the same: code-writer only src, test-writer only test/public; the tests still go through mutation + test-critic at REVIEW.
arbitrate() {
  local sha="$1" code_out="$2" v wip
  ARBITRATED=1; ARB_RESULT=CODE_WRONG
  stage "ARBITRATION: code-writer says a test is wrong"
  run_agent test-critic /tmp/out/arbitration.txt "The code-writer claims that some tests on this branch are wrong, and the local CI fails because of them.
Using ONLY the task below as the source of truth (including the spec files its \"## Spec\" section points to, if any; the spec wins over the task text), decide whether the failing assertions are wrong (they reject output the task
allows or asks for, e.g. they match the wrong thing) or the code is wrong (it does not do what the task asks).
Read the failing tests and the code (\`git diff ${BASE_SHA}\`) before deciding.
For each assertion you judge wrong, give file:line and what it should check instead so that it still catches the bug it was written for.

## Task
${TASK}

## Code-writer's claim
$({ grep -E '^[[:space:]]*TEST_WRONG:' "$code_out" || true; })

## Code-writer's answer
$(tail -c 6000 "$code_out")

## Failing CI output (last 120 lines)
$(tail -n 120 /tmp/ci.log | strip_colors)

End your answer with exactly one line: \`ARBITRATION: TESTS_WRONG\` or \`ARBITRATION: CODE_WRONG\`." "${TOOLS_REVIEWER[@]}"
  v="$({ grep -Eo 'ARBITRATION: (TESTS_WRONG|CODE_WRONG)' /tmp/out/arbitration.txt || true; } | tail -n 1 | awk '{print $2}')"
  log "ARBITRATION: ${v:-no verdict, treated as CODE_WRONG}"
  echo "### Arbitration (code-writer said a test is wrong): ${v:-no verdict, treated as CODE_WRONG}" >> /tmp/out/review.txt
  if [[ "$v" != TESTS_WRONG ]]; then
    ARB_NOTE="An independent reviewer checked your claim that a test is wrong and judged that the CODE must change:
$(cat /tmp/out/arbitration.txt)"
    return 0
  fi
  ARB_RESULT=TESTS_WRONG
  assert_only "$sha" "$SRC_RE" "code-writer"
  wip="$(commit_stage "wip: ${PR_TITLE} (before test arbitration)")"
  stage "ARBITRATION: test-writer fixes the assertions judged wrong"
  # The fixed tests may still fail until the code is right: stop-gate must not push the test-writer to weaken them.
  # The gates of run.sh below (assert_only, ci_gate) still decide.
  export SKIP_STOP_GATE=1
  run_agent test-writer /tmp/out/test-arb.txt "An independent reviewer judged some of the assertions on this branch wrong (decision below).
Fix ONLY those assertions so they check what the task asks for and still catch the bug they were written for.
Do not weaken, skip or remove other tests, and do not change production code.

## Task
${TASK}

## Reviewer's decision
$(cat /tmp/out/arbitration.txt)

## Rules
${RULES_TEST}" "${TOOLS_TEST_WRITER[@]}"
  unset SKIP_STOP_GATE
  assert_only "$wip" "$TEST_RE" "test-writer"
  ARB_SHA="$(commit_stage "test: fix assertions after arbitration")"
}

# ci_gate <sha> [code-writer output]: the gate of code-writer since <sha>; runs ci:local and, on failure, asks code-writer to fix it.
# [code-writer output] = the answer of the code-writer that just ran; if it has a TEST_WRONG line, arbitration runs before the next fix.
ci_gate() {
  local sha="$1" code_out="${2:-}" attempt=0
  while true; do
    log "CI gate: checking changed files (code-writer may only touch src)"
    assert_only "$sha" "$SRC_RE" "code-writer"
    assert_no_env_sniff "$sha"
    log "CI gate: running pnpm ci:local (round $((attempt + 1)))"
    local ci_rc=0
    gate_copy || fail "CI gate: ${GATE_WHY}"
    timed "$CI_TIMEOUT" in_gate pnpm ci:local > /tmp/ci.log 2>&1 || ci_rc=$?
    end_user "$GATE_UID" || fail "processes of ci:local could not be stopped"
    no_token "the output of ci:local" /tmp/ci.log
    if [[ "$ci_rc" == 124 ]]; then
      log "CI gate: TIMED OUT after ${CI_TIMEOUT} s, all its processes were stopped"
      echo "pnpm ci:local timed out: it was stopped after ${CI_TIMEOUT} s (does a test or the code never end?)" >> /tmp/ci.log
    fi
    quote < /tmp/ci.log
    if [[ "$ci_rc" == 0 ]]; then
      log "CI gate: PASSED"
      FIX_ROUNDS=$((FIX_ROUNDS + attempt))
      return 0
    fi
    GATE_RED=$((GATE_RED + 1))
    if [[ "$MODE" == full && "$ARBITRATED" == 0 && -n "$code_out" ]] && grep -Eq '^[[:space:]]*TEST_WRONG:' "$code_out"; then
      arbitrate "$sha" "$code_out"
      if [[ "$ARB_RESULT" == TESTS_WRONG ]]; then
        sha="$ARB_SHA"; code_out=""
        continue   # run CI again with the fixed tests; does not count as a code fix round
      fi
    fi
    (( attempt < MAX_FIX_ATTEMPTS )) || fail "local CI still failing after ${MAX_FIX_ATTEMPTS} fix attempts$([[ "$ci_rc" != 124 ]] || echo " (the last run timed out)")"
    attempt=$((attempt + 1))
    log "CI gate: FAILED, asking code-writer to fix it (attempt ${attempt}/${MAX_FIX_ATTEMPTS})"
    run_agent code-writer /tmp/out/code-fix.txt "The local CI failed after a change made for this task:
${TASK}

${RULES_CODE}
${ARB_NOTE}
CI output (last 150 lines):
$(tail -n 150 /tmp/ci.log | strip_colors)" "${TOOLS_CODE_WRITER[@]}"
    code_out=/tmp/out/code-fix.txt
  done
}

# >>> red_gate (self-contained: .specify/scripts/test_red_gate.py extracts this block and sources it)
# The RED gate, the same for every stack profile: `stack_adapter.py red` runs the test files with
# stack.commands.runFiles per package and decides with stack_adapter.red_state, the rule red_check.py applies in CI
# (RED = a failed file; a package without a report, with fewer files in its report than it was given, or killed after
# RED_TIMEOUT seconds = could not run). The gate passes ONLY on the exact word "failed".
# It runs a SNAPSHOT taken from BASE_SHA at setup (snapshot_red_tools, before any agent runs), never the working tree:
# agents, and the test code they run, can change files that assert_only does not see (an ignored __pycache__/*.pyc).
# python3 -I: no PYTHON* variables, neither the script's nor the current folder on sys.path; -B: no .pyc is written;
# pycache_prefix=/dev/null/pycache, a folder that cannot be created: no .pyc is read (an empty folder would not do: an
# agent can create files in it, and python loads an unchecked-hash .pyc there without comparing it to the source).
# python3 -S: no site module, so no site-packages and no .pth file is processed (the adapter imports only the stdlib).
# The adapter loads harness_config.py by its exact path, never through sys.path (no planted package folder,
# harness_config.*.so or stdlib-named module in the snapshot folder is imported).
# Before every run (snap_ok + SNAP_SUM): HARNESS_SNAP is a folder, not a symlink, that holds exactly stack_adapter.py,
# harness_config.py, scenario_coverage.py and harness.json, each a regular file (not a symlink), and nothing else (no
# folder, no other or hidden file); and the checksum of those files is the one taken at setup. Anything else: the gate
# is not run.
# The adapter and the test runner run as the user "gate" in a new copy of the tree without the files git ignores (gate_copy),
# so nothing an agent left behind (system files, dependencies, caches, processes) reaches them.
# Known limit: a test runs as the same user as its runner, so it can change what the runner reports.
# Needs: BASE_SHA, RED_TIMEOUT, TEST_RE, TEST_FILE_RE; the block "users"; the functions fail, strip_colors.
# The snapshot also holds scenario_coverage.py, the scenario gate's rule (scenario_gate block below): the same snapshot,
# the same checks, the same python flags.
RED_TOOLS=(.specify/scripts/stack_adapter.py .specify/scripts/harness_config.py .specify/scripts/scenario_coverage.py
           .claude/harness.json)
snap_sum() {
  (cd "$HARNESS_SNAP" 2>/dev/null \
    && sha256sum stack_adapter.py harness_config.py scenario_coverage.py harness.json 2>/dev/null) \
    | sha256sum | awk '{print $1}'
}
# snap_ok: HARNESS_SNAP holds exactly the RED_TOOLS as regular files and nothing else (see above)
snap_ok() {
  local f names
  [[ -n "${HARNESS_SNAP:-}" && -d "$HARNESS_SNAP" && ! -L "$HARNESS_SNAP" ]] || return 1
  names="$(cd "$HARNESS_SNAP" && find . -mindepth 1 -maxdepth 1 -print | LC_ALL=C sort | tr '\n' ' ')" || return 1
  [[ "$names" == "./harness.json ./harness_config.py ./scenario_coverage.py ./stack_adapter.py " ]] || return 1
  for f in stack_adapter.py harness_config.py scenario_coverage.py harness.json; do
    [[ -f "$HARNESS_SNAP/$f" && ! -L "$HARNESS_SNAP/$f" ]] || return 1
  done
}
# snapshot_red_tools: RED_TOOLS as they are at BASE_SHA, into a new mktemp folder outside the repo (HARNESS_SNAP)
snapshot_red_tools() {
  local f
  HARNESS_SNAP="$(mktemp -d "${TMPDIR:-/tmp}/red-tools.XXXXXX")" || return 1
  for f in "${RED_TOOLS[@]}"; do
    git show "${BASE_SHA}:${f}" > "${HARNESS_SNAP}/${f##*/}" || return 1
  done
  chmod 755 "$HARNESS_SNAP"; chmod 644 "$HARNESS_SNAP"/*
  snap_ok || return 1
  SNAP_SUM="$(snap_sum)"
}
red_adapter() { as_gate python3 -I -B -S -X pycache_prefix=/dev/null/pycache "${HARNESS_SNAP}/stack_adapter.py" "$@"; }
# new_test_files <sha>: test files (pod.testWritable + stack.testFile) added or modified since <sha>, and new untracked
# ones; deleted files are left out (the runner would get a path that does not exist)
new_test_files() {
  { git diff --no-renames --name-only --diff-filter=AM "$1"; git ls-files --others --exclude-standard; } | sort -u \
    | { grep -E "$TEST_RE" || true; } | { grep -E "$TEST_FILE_RE" || true; }
}
# red_run <log> <file>...: runs the files (repo-relative) through the snapshot, the runner output and the adapter's
# messages go to <log>; prints the adapter's one word, or nothing (crash, snapshot changed, mktemp failed)
red_run() {
  local out="$1" dir state=""; shift
  : > "$out"
  if ! snap_ok || [[ "$(snap_sum)" != "${SNAP_SUM:-}" ]]; then
    echo "RED gate: the snapshot of the RED tools (${HARNESS_SNAP:-none}) is missing or changed since setup, or holds other files: not run" >> "$out"
    return 0
  fi
  gate_copy || { echo "RED gate: ${GATE_WHY}: not run" >> "$out"; return 0; }
  dir="${GATE_HOME}/red"
  as_gate mkdir "$dir" || { echo "RED gate: cannot create the report folder: not run" >> "$out"; return 0; }
  (cd "$GATE" && red_adapter red --config "${HARNESS_SNAP}/harness.json" --report-dir "$dir" --log "${GATE_HOME}/red.log" \
    --timeout "$RED_TIMEOUT" -- "$@") > "${out}.state" 2> "${out}.err" || true
  end_user "$GATE_UID" || { echo "RED gate: its processes could not be stopped: no result" >> "$out"; return 0; }
  { as_gate cat "${GATE_HOME}/red.log"; cat "${out}.err"; } >> "$out" 2>/dev/null || true
  state="$(head -c 100 "${out}.state")"
  if has_token "$out"; then echo "RED gate: the Claude token is in the output of the tests: withheld, no result" > "$out"; state=""; fi
  printf '%s\n' "$state"
}
# red_require_failed <state> <log> <reason when the tests pass> <reason when they cannot run>: returns only when <state>
# is exactly "failed"; anything else (passed, load-error, none, the empty output of a crash, any other text) fails
red_require_failed() {
  local state="$1" out="$2" passes="$3" cannot="$4"
  if [[ "$state" == "failed" ]]; then return 0; fi
  strip_colors < "$out" | tail -n 40
  case "$state" in
    passed) fail "$passes" ;;
    load-error) fail "${cannot}: load errors that are not RED (RED is a failing assertion or an import of what does not exist yet)" ;;
    *) fail "$cannot" ;;
  esac
}
# <<< red_gate

# Mutation score on the src lines added / changed since BASE_SHA (Stryker still runs whole files, only the changed part is scored). Sets MUT_OK (1/0), MUT_TIMEOUT (1: not OK only because stryker ran out of time, so there is no score) and writes the report to /tmp/out/mutation.txt
mutation_gate() {
  local pkg files mutate rc made report="/tmp/out/mutation.txt" ok=1 late=0 low=0
  : > "$report"
  for pkg in $PACKAGES; do
    files="$(git diff --no-renames --name-only --diff-filter=AM "$BASE_SHA" -- "$pkg/src" \
      | grep -E '\.tsx?$' | grep -Ev '\.d\.ts$|/(main|seed)\.tsx?$' | sed "s|^${pkg}/||" || true)"
    [[ -n "$files" ]] || continue
    mutate="$(echo "$files" | paste -sd, -)"
    log "Mutation: ${pkg} (${mutate})"
    gate_copy || fail "mutation gate: ${GATE_WHY}"
    rc=0
    (cd "$GATE/$pkg" && timed "$STRYKER_TIMEOUT" as_gate pnpm exec stryker run --mutate "$mutate" --reporters json,clear-text) > /tmp/out/stryker-$pkg.log 2>&1 || rc=$?
    end_user "$GATE_UID" || fail "processes of stryker could not be stopped"
    no_token "the output of stryker" /tmp/out/stryker-$pkg.log
    # the first such line: printed before the first test starts
    made="$(strip_colors < /tmp/out/stryker-$pkg.log | grep -m1 -oE 'Instrumented [0-9]+ source file\(s\) with [0-9]+ mutant' | awk '{ print $6 }')" || true
    if [[ "$rc" != 0 ]]; then
      if [[ "$rc" == 124 ]]; then
        log "Mutation: ${pkg}: TIMED OUT after ${STRYKER_TIMEOUT} s, all its processes were stopped"
        late=1
        echo "## ${pkg}: not scored, stryker timed out after ${STRYKER_TIMEOUT} s" >> "$report"
      else
        low=1
        echo "## ${pkg}: stryker failed to run" >> "$report"
      fi
      tail -n 40 /tmp/out/stryker-$pkg.log | strip_colors >> "$report"
      ok=0; continue
    fi
    # Lines added / changed since BASE_SHA, one line "<file in pkg> <from> <to>" each (from the "+c,d" hunks of diff -U0).
    # The gate scores only mutants on these lines: a surviving mutant in the old code of a file is not the task's fault.
    git diff -U0 --no-renames "$BASE_SHA" -- "$pkg/src" | awk -v pfx="${pkg}/" '
      /^\+\+\+ / { f = substr($2, 3); sub("^" pfx, "", f); next }
      /^@@ / { split(substr($3, 2), a, ","); n = (a[2] == "" ? 1 : a[2]); if (n > 0) print f, a[1], a[1] + n - 1 }
    ' > /tmp/pub/changed-lines-$pkg.txt
    as_gate node -e '
      const fs = require("fs");
      const r = JSON.parse(fs.readFileSync(process.argv[1], "utf8")); const min = Number(process.argv[2]);
      // The report is written next to the tests, so it is checked against what stryker said BEFORE any test ran: the
      // number of mutants it made. (Not by file name: stryker leaves out a file without mutants, e.g. one with only types.)
      const want = Number(process.argv[4] || NaN), got = Object.values(r.files ?? {}).reduce((n, f) => n + f.mutants.length, 0);
      if (want !== got) { console.log(`not scored: the report has ${got} mutants, stryker made ${process.argv[4] || "an unknown number"}`); process.exit(4); }
      const ranges = {};
      for (const l of fs.readFileSync(process.argv[3], "utf8").split("\n").filter(Boolean)) {
        const [f, s, e] = l.split(" "); (ranges[f] ??= []).push([Number(s), Number(e)]);
      }
      const touches = (file, loc) => (ranges[file] ?? []).some(([s, e]) => loc.start.line <= e && loc.end.line >= s);
      let det = 0, undet = 0, allDet = 0, allTotal = 0; const survivors = [];
      for (const [file, f] of Object.entries(r.files)) for (const m of f.mutants) {
        const killed = m.status === "Killed" || m.status === "Timeout";
        const alive = m.status === "Survived" || m.status === "NoCoverage";
        if (killed || alive) { allTotal++; if (killed) allDet++; }
        if (!touches(file, m.location)) continue;
        if (killed) det++;
        else if (alive) {
          undet++; survivors.push(`  ${file}:${m.location.start.line} ${m.mutatorName} -> ${JSON.stringify(m.replacement ?? "")} (${m.status})`);
        }
      }
      const total = det + undet, score = total ? (100 * det / total) : 100;
      const all = allTotal ? (100 * allDet / allTotal).toFixed(1) : "100.0";
      console.log(`score=${score.toFixed(1)}% on changed lines (killed ${det}/${total}, min ${min}%); whole files ${all}% (info only)`);
      if (survivors.length) console.log("surviving mutants on changed lines:\n" + survivors.slice(0, 30).join("\n"));
      process.exit(score >= min ? 0 : 3);
    ' "$GATE/$pkg/reports/mutation/mutation.json" "$MUTATION_MIN" /tmp/pub/changed-lines-$pkg.txt "$made" > /tmp/out/mut-$pkg.txt || { ok=0; low=1; }
    { echo "## ${pkg}"; cat /tmp/out/mut-$pkg.txt; } >> "$report"
    rm -rf "$pkg/reports" "$pkg/.stryker-tmp"
  done
  [[ -s "$report" ]] || echo "no mutable src files changed" > "$report"
  sed 's/^/    /' "$report"
  MUT_OK="$ok"; MUT_TIMEOUT=$(( late && ! low ))
}

# >>> scenario_gate (self-contained with the red_gate block: .specify/scripts/test_scenario_coverage.py sources both)
# Every scenario ID of the task must have a test named after it in the public test area, by the rule of
# .specify/scripts/scenario_coverage.py (the same rule as spec_check.py --stage archive and private_tests.py: a
# describe / it / test call with a function whose name starts with the ID; comments, other strings, skipped / todo
# tests and empty describes do not count; a file it cannot parse counts for nothing and is named in the report).
# It runs the BASE_SHA snapshot of the red_gate block (snap_ok + SNAP_SUM before every run, python3 -I -B -S with the
# pycache prefix that cannot exist), never the working tree. It passes ONLY when the module prints exactly
# "covered N/N" (N = the number of distinct scenario IDs) and exits 0; a refusal, a crash, a changed snapshot or any
# other output fails. Sets SCN_OK (1/0) and writes the report to SCN_REPORT (default /tmp/out/scenarios.txt).
# No spec / no scenarios -> always OK.
# Needs: SCENARIOS, the red_gate block (HARNESS_SNAP, snap_ok, snap_sum, SNAP_SUM), noenv.
scenario_gate() {
  local report="${SCN_REPORT:-/tmp/out/scenarios.txt}" n out="" rc=0
  SCN_OK=0
  if [[ -z "${SCENARIOS// }" ]]; then echo "no spec scenarios for this task" > "$report"; SCN_OK=1; return 0; fi
  # shellcheck disable=SC2086  # SCENARIOS is a space-separated list of IDs
  n="$(printf '%s\n' $SCENARIOS | LC_ALL=C sort -u | wc -l | tr -d ' ')"
  : > "$report"
  if ! snap_ok || [[ "$(snap_sum)" != "${SNAP_SUM:-}" ]]; then
    echo "scenario gate: the snapshot of the gate tools (${HARNESS_SNAP:-none}) is missing or changed since setup, or holds other files: not run" > "$report"
  else
    new_home "$GATE_UID" "$GATE_HOME"
    # shellcheck disable=SC2086
    out="$(as_gate python3 -I -B -S -X pycache_prefix=/dev/null/pycache "${HARNESS_SNAP}/scenario_coverage.py" check \
      --config "${HARNESS_SNAP}/harness.json" --root "$PWD" --area testPublic --report "${GATE_HOME}/scn.txt" \
      -- $SCENARIOS 2>"${report}.err")" || rc=$?
    end_user "$GATE_UID" || rc=99
    as_gate cat "${GATE_HOME}/scn.txt" > "$report" 2>/dev/null || true
    [[ -s "${report}.err" ]] && cat "${report}.err" >> "$report"
    rm -f "${report}.err"
    if [[ "$rc" == 0 && "$out" == "covered ${n}/${n}" ]]; then
      SCN_OK=1
    else
      [[ -s "$report" ]] || echo "scenario gate: no report" >> "$report"
      echo "scenario gate: not passed (exit ${rc}, output '${out:0:80}', expected 'covered ${n}/${n}')" >> "$report"
    fi
  fi
  sed 's/^/    /' "$report"
}
# <<< scenario_gate

verdict() { { grep -Eo 'VERDICT: (APPROVE|CHANGES)' "$1" || true; } | tail -n 1 | awk '{print $2}'; }

# plan_of <agent output>: the "## Plan" section a writer printed (TIER=fast), up to the next "## " heading
plan_of() { awk '/^## Plan[[:space:]]*$/ { f = 1; next } f && /^## / { exit } f' "$1"; }

# take_plan <writer> <its output> <plan file>: keeps the writer's own plan for the reviewers and the PR body; says so
# when there is none (an empty section, or the instructions the writer was given, would mislead a reviewer)
take_plan() {
  plan_of "$2" > "$3"
  grep -q '[^[:space:]]' "$3" || echo "(no plan: tier fast runs no planner, and the $1 printed no '## Plan' section)" > "$3"
}

# ---------- setup ----------
[[ "${TIER:-}" == fast || "${TIER:-}" == strong ]] || fail "TIER must be fast or strong, got '${TIER:-}' (dispatch.sh is older than this run.sh)"
[[ "${MODEL:-}" =~ ^[A-Za-z0-9] ]] || fail "MODEL is not set (dispatch.sh is older than this run.sh)"
# python3: harness_config.py (the agent areas, every run) and approval.py (--change / --bug) need it
command -v python3 >/dev/null 2>&1 || fail "python3 not found in the pod image (needed by harness_config.py and approval.py)"
log "Trusting corporate CA (MWG TLS inspection)"
# Nothing is downloaded and no code of the repo runs before this passes: a new pod has an open network for a moment (about
# half a second, measured) until the NetworkPolicy is in force; preflight.mjs waits for that
stage "NETWORK: only the egress proxy may answer"
network || fail "$NET_WHY"
NET_ON=1

update-ca-certificates >/dev/null
useradd -M -u "$AGENT_UID" -s /usr/sbin/nologin agent; useradd -M -u "$GATE_UID" -s /usr/sbin/nologin gate
install -d -m 755 /gate /tmp/pub; install -d -m 700 /tmp/out /tmp/plan
# shared by all three users, written by root only (the pnpm store: by gate during the install, then taken back)
export COREPACK_HOME="${COREPACK_HOME:-/opt/corepack}" pnpm_config_store_dir="${pnpm_config_store_dir:-/opt/pnpm-store}" pnpm_config_cache_dir=/opt/pnpm-cache
mkdir -p "$COREPACK_HOME" "$pnpm_config_store_dir" "$pnpm_config_cache_dir"
git config --system --add safe.directory /work

# No GitHub CLI in the pod: it neither pushes nor opens PRs (collect.sh on the host does)
log "Installing Claude Code and pnpm"
CLAUDE_CODE_VERSION=2.1.352   # G-22: pinned; raise it on purpose, then run one task in a pod
npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" >/dev/null
corepack enable
export COREPACK_ENABLE_DOWNLOAD_PROMPT=0
claude --version
# No plugins in the pod: .claude/settings.json turns some on for people, and every session here has a new home, so each one
# downloaded their whole marketplace from GitHub (about 10 MB, whatever is newest there). An empty allow-list refuses every
# marketplace, also one that is added to settings.json later. Managed settings: root's file, no session can change it; the
# hooks (guard.mjs) and the deny rules of .claude/settings.json stay on. Tried on the real Claude Code: attacks/, run "real"
install -d -m 755 /etc/claude-code
echo '{"strictKnownMarketplaces": []}' > /etc/claude-code/managed-settings.json
chmod 644 /etc/claude-code/managed-settings.json

# Public repo: anonymous clone. Private repo: GH_READ_TOKEN (fine-grained, Contents: read only), given to git through
# a credential helper that reads it from the environment of that one command, never in the URL or .git/config.
READ_TOKEN="${GH_READ_TOKEN:-}"; unset GH_READ_TOKEN
log "Cloning ${REPO} (${BASE_BRANCH})$([[ -n "$READ_TOKEN" ]] && echo ' with the read-only token' || echo ', anonymous')"
if [[ -n "$READ_TOKEN" ]]; then
  GH_READ_TOKEN="$READ_TOKEN" git -c credential.helper= \
    -c credential.helper='!f() { echo username=x-access-token; echo "password=${GH_READ_TOKEN}"; }; f' \
    clone --depth 1 --branch "${BASE_BRANCH}" "https://github.com/${REPO}.git" /work
else
  GIT_TERMINAL_PROMPT=0 git clone --depth 1 --branch "${BASE_BRANCH}" "https://github.com/${REPO}.git" /work
fi
if [[ -n "$READ_TOKEN" ]] && grep -qF -- "$READ_TOKEN" /work/.git/config; then
  fail "the read token ended up in /work/.git/config"
fi
unset READ_TOKEN
grep -qE '://[^/[:space:]]+@' /work/.git/config && fail "/work/.git/config has credentials in a URL"
git -C /work remote -v | grep -q '@' && fail "git remote of /work has credentials in its URL"
cd /work
export CLAUDE_PROJECT_DIR=/work

# ---------- Agent areas: .claude/harness.json of the base branch, read once (fail if missing or invalid) ----------
hc() { noenv python3 .specify/scripts/harness_config.py get "$@"; }
hc_argv() { noenv python3 .specify/scripts/harness_config.py argv "$@"; }
SRC_RE="$(hc pod.codeWritable --regex)" || fail "harness.json missing or invalid (see harness_config.py above)"
TEST_RE="$(hc pod.testWritable --regex)" || fail "harness.json missing or invalid (see harness_config.py above)"
TEST_FILE_RE="$(hc testFile --regex)" || fail "harness.json missing or invalid (see harness_config.py above)"
PACKAGES="$(hc packages --list | paste -sd' ' -)" || fail "harness.json missing or invalid (see harness_config.py above)"
cfg_list="$(hc pod.codeWritable --list)" || fail "harness.json missing or invalid (see harness_config.py above)"
mapfile -t SRC_DIRS <<<"$cfg_list"
cfg_list="$(hc pod.testWritable --list)" || fail "harness.json missing or invalid (see harness_config.py above)"
mapfile -t TEST_PUBLIC_DIRS <<<"$cfg_list"
# stack.pod: what keeps the agents' user and the gates' user apart (block "users")
pod_err="stack.pod of .claude/harness.json cannot be read: ${BASE_BRANCH} is older than this run.sh, merge the harness change into it first"
cfg_list="$(hc stack.pod.dependencies --json)" || fail "$pod_err"
[[ "$cfg_list" == null ]] || DEPS="${cfg_list//\"/}"
cfg_list="$(hc stack.pod.scratch --list)" || fail "$pod_err"
[[ -z "$cfg_list" ]] || mapfile -t SCRATCH <<<"$cfg_list"
cfg_list="$(hc stack.pod.reviewerDeny --list)" || fail "$pod_err"
mapfile -t cfg_deny <<<"$cfg_list"
while IFS= read -r l; do DENY_REVIEWER+=("Bash(${l}:*)"); done < <(per_package "${cfg_deny[@]}")
while IFS= read -r l; do
  [[ -z "$(git ls-files -- "$l" | head -n 1)" ]] || fail "stack.pod.scratch: git tracks files in ${l}, and this script empties that folder"
done < <(scratch_dirs)
log "agent areas (.claude/harness.json): code ${SRC_RE}, tests ${TEST_RE}, packages ${PACKAGES}"
# Install command: stack.commands.install of the same file, run as is (never a copy of its argv here). Exit 3 = null in
# the profile (nothing to install); any other failure = harness.json invalid, or a harness_config.py with no `argv`
# command (a base branch older than this run.sh).
INSTALL_ARGV=()
if cfg_list="$(hc_argv install)"; then
  mapfile -t INSTALL_ARGV <<<"$cfg_list"
else
  rc=$?
  [[ "$rc" == 3 ]] || fail "cannot read stack.commands.install (harness_config.py argv install, exit ${rc}): harness.json invalid, or harness_config.py on ${BASE_BRANCH} has no 'argv' command (older than this run.sh): merge the harness change into ${BASE_BRANCH} first"
fi
log "install (stack.commands.install): ${INSTALL_ARGV[*]:-none}"

git config user.name "claude-k8s-agent"
git config user.email "claude-k8s-agent@users.noreply.github.com"
BRANCH="${BRANCH_PREFIX}-$(date +%s)"
git checkout -b "${BRANCH}"
BASE_SHA="$(git rev-parse HEAD)"
# The RED gate's tools, from BASE_SHA, before any agent runs (red_gate block). A base branch whose stack_adapter.py has no
# `red` command (older than this run.sh) fails here, before any agent time is spent.
snapshot_red_tools || fail "cannot copy ${RED_TOOLS[*]} from ${BASE_SHA:0:8} for the RED and scenario gates (a base branch without scenario_coverage.py is older than this run.sh: merge the harness change into ${BASE_BRANCH} first)"
red_adapter red --help >/dev/null 2>&1 \
  || fail "stack_adapter.py on ${BASE_BRANCH} has no 'red' command (older than this run.sh): merge the harness change into ${BASE_BRANCH} first"
log "RED gate tools: snapshot of ${BASE_SHA:0:8} in ${HARNESS_SNAP} (timeout ${RED_TIMEOUT} s per package)"
# NODE_USE_ENV_PROXY: this first call downloads pnpm, and corepack ignores HTTPS_PROXY without it
NODE_USE_ENV_PROXY=1 noenv pnpm --version   # corepack picks the pnpm version of "packageManager" in package.json

# ---------- spec (optional) ----------
CHANGE="$(head -n 1 /task/change.txt 2>/dev/null || true)"
SPEC_TASKS="$(head -n 1 /task/tasks.txt 2>/dev/null || true)"
SPEC_SUM=""; SCENARIOS=""
if [[ -n "$CHANGE" ]]; then
  [[ "$CHANGE" =~ ^[0-9]{3}-[a-z0-9]+(-[a-z0-9]+)*$ ]] || fail "invalid change '$CHANGE'"
  SPEC_DIR="specs/changes/${CHANGE}"
  if [[ -f /task/spec.tgz ]]; then
    # Files already on BASE_BRANCH stay as they are (--skip-old-files); for uncommitted files, the copy sent by dispatch.sh is used
    # and added to .git/info/exclude: agents can read them but they do not get into a commit / the PR.
    tar --no-same-owner -xzf /task/spec.tgz --skip-old-files --warning=no-unknown-keyword
    git ls-files --others --exclude-standard specs/ | sed 's|^|/|' >> .git/info/exclude
    if git ls-files --error-unmatch "${SPEC_DIR}/spec.md" >/dev/null 2>&1; then
      log "spec: using ${SPEC_DIR} committed on ${BASE_BRANCH}"
    else
      log "spec: ${SPEC_DIR} is not on ${BASE_BRANCH}; using the copy sent by dispatch.sh (read-only, not committed)"
    fi
  fi
  [[ -f "${SPEC_DIR}/spec.md" && -f "${SPEC_DIR}/tasks.md" ]] || fail "change '${CHANGE}': ${SPEC_DIR}/spec.md or tasks.md missing"
  # The task lines and their scenario IDs were read on the host by dispatch.sh (spec_parse.py, from the approved
  # tasks.md) and come as plain values: this script parses no markdown, it only checks the formats.
  # task-lines.txt: one line per task, "- [ ] T012 [P] [US1] ... — Scenarios: ABC-001-S1, ABC-001-S2"
  # scenarios.txt: exactly "-" when they list none, otherwise their scenario IDs on one line, separated by one space
  # Both files are read byte for byte (no trailing newline dropped) and checked whole, before any agent runs: an empty
  # file, a blank or malformed line, or a scenarios.txt that is neither "-" nor such a list fails closed.
  # (.specify/scripts/test_run_task_files.py extracts this block, from the [[ -f line to SPEC_SUM=, and runs it.)
  [[ -f /task/task-lines.txt && -f /task/scenarios.txt ]] \
    || fail "task-lines.txt / scenarios.txt missing in the task ConfigMap (dispatch.sh is older than this run.sh)"
  TASK_LINES="$(cat /task/task-lines.txt && printf x)" || fail "cannot read task-lines.txt"; TASK_LINES="${TASK_LINES%x}"
  [[ -n "$TASK_LINES" ]] || fail "task-lines.txt is empty"
  while IFS= read -r l; do
    [[ "$l" =~ ^[[:space:]]*-\ \[[\ xX]\]\ T[0-9]+([^0-9]|$) ]] || fail "invalid task line in task-lines.txt: '${l:0:80}'"
  done <<<"$TASK_LINES"
  SCENARIOS="$(cat /task/scenarios.txt && printf x)" || fail "cannot read scenarios.txt"; SCENARIOS="${SCENARIOS%x}"
  if [[ "$SCENARIOS" == "-" ]]; then
    SCENARIOS=""
  else
    [[ "$SCENARIOS" =~ ^[^[:space:]]+(\ [^[:space:]]+)*$ ]] \
      || fail "scenarios.txt must be \"-\" or scenario IDs separated by one space, got '${SCENARIOS:0:80}'"
    read -r -a scn_ids <<<"$SCENARIOS"
    for s in "${scn_ids[@]}"; do
      [[ "$s" =~ ^[A-Z]{2,5}-[0-9]{3}-S[0-9]+$ ]] || fail "invalid scenario ID '$s' in scenarios.txt"
    done
  fi
  SPEC_SUM="$(spec_sum)"
  log "spec: change ${CHANGE}, tasks ${SPEC_TASKS:-all}, scenarios: ${SCENARIOS:-none}"
  TASK="${TASK}

## Spec (source of truth)
This task implements change \`${CHANGE}\` of the spec harness. Its files are in \`${SPEC_DIR}/\`:
\`spec.md\` (delta spec), \`plan.md\`, \`tasks.md\`, \`checklists/\`. Current behaviour: \`specs/capabilities/<domain>/\`;
shared knowledge (glossary, domain model, NFRs): \`specs/_system/\`.

Tasks to implement (from \`${SPEC_DIR}/tasks.md\`):
${TASK_LINES}
Scenarios these tasks must make pass: ${SCENARIOS:-none listed}

What to read before planning or writing:
- CODE roles (code-planner, code-writer, code-reviewer): \`spec.md\`: the requirement details (API, UI, messages, checks)
  of the requirements behind these scenarios, \`## Architecture Decisions\` (follow every ADR, cite it as \`<NNN>-ADR-<n>\`),
  \`## Data Model\`; \`plan.md\` (stack, project structure, Quickstart); the task lines above (exact paths, quoted constraints).
- TEST roles (test-planner, test-writer, test-critic): \`spec.md\`: the scenarios listed above (Given / When / Then,
  \`→ Recovery:\`), \`## Edge Cases & Error Handling\`, the Verification column of the NFR table;
  \`checklists/edge-cases.md\`; the \`## Test Strategy\` section of \`plan.md\` (adapt paths to backend|frontend/test/public).

Spec rules:
- Nobody edits anything under \`specs/\` (the pipeline fails the job if a file there changes).
- The spec wins over the task text. Spec wrong, unclear (\`[NEEDS CLARIFICATION]\`) or impossible with this code base:
  do not guess; put a line \`SPEC_PROBLEM: <file> <section> <why>\` at the start of a line in your answer and do the rest.
- Every scenario listed above gets at least one test whose name starts with its ID,
  e.g. \`it('ABC-003-S2 rejects min greater than max', ...)\`. The pipeline checks this."
fi

# >>> repro_path (self-contained: .specify/scripts/test_repro_path.py extracts this block and sources it)
# repro_path_ok <path> <test areas regex> <testFile regex>: the reproduction test is a test file (stack.testFile) under
# a public test area, without "..". testFile is joined as a group: a top-level "|" in it (\.test\.ts$|\.spec\.ts$)
# must not escape the area prefix. ERE has no (?:...): a plain group, no caller reads BASH_REMATCH.
repro_path_ok() { [[ "$1" =~ ${2}[A-Za-z0-9._/-]+(${3}) && "$1" != *..* ]]; }
# <<< repro_path
# ---------- bug (optional, dispatch.sh --bug <id>): steps f-g of the bug flow ----------
BUG="$(head -n 1 /task/bug.txt 2>/dev/null || true)"
REPRO=""; BUG_SCENARIO=""; BUG_SUM=""; ROOT_CAUSE=""
if [[ -n "$BUG" ]]; then
  [[ "$BUG" =~ ^[0-9]{8}-[a-z0-9]+(-[a-z0-9]+)*$ ]] || fail "invalid bug '$BUG'"
  [[ "$MODE" == full ]] || fail "bug mode needs MODE=full"
  [[ -z "$CHANGE" ]] || fail "bug mode cannot go with a spec change"
  REPRO="$(head -n 1 /task/repro.txt 2>/dev/null || true)"
  BUG_SCENARIO="$(head -n 1 /task/scenario.txt 2>/dev/null || true)"
  repro_path_ok "$REPRO" "$TEST_RE" "$TEST_FILE_RE" \
    || fail "invalid reproduction test path '$REPRO'"
  [[ "$BUG_SCENARIO" =~ ^[A-Z]{2,5}-[0-9]{3}-S[0-9]+$ ]] || fail "invalid bug scenario '$BUG_SCENARIO'"
  [[ -f /task/bug.tgz ]] || fail "bug mode: /task/bug.tgz is missing"
  # The approved copy wins over the base branch (bugs/<id>/ and the reproduction test)
  tar --no-same-owner -xzf /task/bug.tgz --warning=no-unknown-keyword
  [[ -f "bugs/${BUG}/report.md" && -f "$REPRO" ]] || fail "bug.tgz has no bugs/${BUG}/report.md or ${REPRO}"
  # The RED commit must add or change the reproduction test (red_check.py, CI job red-check): the same file already on
  # the base branch would give no RED commit at all
  if git cat-file -e "${BASE_SHA}:${REPRO}" 2>/dev/null && git diff --quiet "$BASE_SHA" -- "$REPRO"; then
    fail "reproduction test already on the base branch: RED cannot be shown"
  fi
  log "bug: approval.py verify --bug ${BUG}"
  noenv python3 .specify/scripts/approval.py verify --bug "$BUG" \
    || fail "root cause not approved or changed since approval (bugs/${BUG})"
  BUG_SUM="$(bug_sum)"
  git add -- "bugs/${BUG}"
  git diff --cached --quiet || git commit -q -m "docs: bug record ${BUG}"
  SCENARIOS="$BUG_SCENARIO"
  ROOT_CAUSE="$(awk '/^## Root cause[[:space:]]*$/ { f = 1; print; next } f && /^##? / { exit } f' "bugs/${BUG}/investigation.md")"
  log "bug: ${BUG}, scenario ${BUG_SCENARIO}, reproduction test ${REPRO}"
  TASK="${TASK}

## Bug (source of truth)
This task fixes bug \`${BUG}\` (steps f-g of the bug flow). The user approved the root cause and the reproduction
test; the pipeline checks that approval again before the PR. Record: \`bugs/${BUG}/\` (\`report.md\`, \`investigation.md\`).
Reproduction test: \`${REPRO}\` (scenario ${BUG_SCENARIO}). It fails on the current code and must pass after the fix.

### report.md
$(cat "bugs/${BUG}/report.md")

### Approved root cause and fix direction (investigation.md)
${ROOT_CAUSE}

Bug rules:
- Never change, skip or delete the reproduction test \`${REPRO}\` (the pipeline fails the job if it changes).
- Do not edit anything under \`specs/\` or \`bugs/\`.
- Fix at the approved root cause, in the shared code: no patch in each caller, no wrapper, no new dependency.
- If the approved root cause looks wrong, say so in your answer and do not work around it."
fi

if (( ${#INSTALL_ARGV[@]} )); then
  log "Installing project dependencies: ${INSTALL_ARGV[*]}"
  # sticky folders: gate can add the dependencies, but not move or replace what root owns (.git, package.json)
  new_home "$GATE_UID" "$GATE_HOME"
  chown -R "$GATE_UID" "$pnpm_config_store_dir" "$pnpm_config_cache_dir"
  tree_list > /tmp/out/tree.before
  for d in . $PACKAGES; do chmod 1777 "$d"; done
  rc=0; as_gate "${INSTALL_ARGV[@]}" > /tmp/out/install.log 2>&1 || rc=$?
  end_user "$GATE_UID" || rc=99
  for d in . $PACKAGES; do
    chmod 755 "$d"
    if [[ -z "$DEPS" ]]; then continue; elif [[ -L "$d/$DEPS" ]]; then rc=98; elif [[ -d "$d/$DEPS" ]]; then deps_to_root "$d/$DEPS"; fi
  done
  deps_to_root "$pnpm_config_store_dir"; deps_to_root "$pnpm_config_cache_dir"
  tree_list > /tmp/out/tree.after
  d="$(diff /tmp/out/tree.before /tmp/out/tree.after | grep '^[<>]' | head -n 5 | paste -sd' ' -)" || true
  [[ -z "$d" ]] || fail "installing the dependencies changed the tree outside ${DEPS:-the folders git ignores}: ${d}"
  quote < /tmp/out/install.log
  [[ "$rc" == 0 ]] || fail "installing the dependencies failed (exit $rc)"
else
  log "stack.commands.install is null: nothing to install"
fi
mkdir -p /tmp/plan /tmp/out
FIX_ROUNDS=0; REVIEW_DONE=0; MUT_OK=1; MUT_TIMEOUT=0; SCN_OK=1
echo "no spec scenarios for this task" > /tmp/out/scenarios.txt
ARBITRATED=0; ARB_RESULT=""; ARB_SHA=""; ARB_NOTE=""
: > /tmp/out/red.txt; : > /tmp/out/review.txt; echo "skipped (code-only mode)" > /tmp/out/mutation.txt
: > /tmp/out/security-review.txt; SEC_SPEC_PROBLEM=0

if [[ "$MODE" == code-only ]]; then
  # ---------- the old flow: code-writer only ----------
  stage "GREEN (code-only): code-writer"
  run_agent code-writer /tmp/out/code.txt "${TASK}

${RULES_CODE}" "${TOOLS_CODE_WRITER[@]}"
  [[ -n "$(changed_since "$BASE_SHA")" ]] || fail "agent made no changes"
  ci_gate "$BASE_SHA" /tmp/out/code.txt
  commit_stage "${PR_TITLE}" >/dev/null
  REVIEW_DONE=1
else
  # ---------- 1. PLAN ----------
  if [[ -n "$BUG" ]]; then
    stage "PLAN: skipped (bug mode: the approved root cause is the code plan)"
    printf '%s\n' "$ROOT_CAUSE" > /tmp/plan/code-plan.md
    echo "Reproduction test already written and approved; add tests only if review asks" > /tmp/plan/test-plan.md
  elif [[ "$TIER" == fast ]]; then
    stage "PLAN: skipped (tier fast: each writer plans its own part)"
    OWN_PLAN="(tier fast: no planner ran.) Read the spec and the related code, plan your part in a few lines, then do it.
Put that plan in your final answer under a line that is exactly \`## Plan\`: files, cases, order."
    printf '%s\n' "$OWN_PLAN" | tee /tmp/plan/code-plan.md > /tmp/plan/test-plan.md
  else
  stage "PLAN: code-planner + test-planner (read-only)"
  run_agent code-planner /tmp/plan/code-plan.md "Plan the production code change for this task. The code is not written yet.
${TASK}" "${TOOLS_PLANNER[@]}"
  run_agent test-planner /tmp/plan/test-plan.md "Plan the tests for the behaviour this task asks for. The production code is NOT written yet:
plan tests for the target behaviour (they must fail on the current code and pass once the task is done), not for the current behaviour.
Only plan Vitest tests in backend/test/public or frontend/test/public (no e2e: there is no browser or DB here).
${TASK}" "${TOOLS_PLANNER[@]}"
  fi
  CODE_PLAN="$(cat /tmp/plan/code-plan.md)"
  TEST_PLAN="$(cat /tmp/plan/test-plan.md)"

  # ---------- 2. RED ----------
  if [[ -n "$BUG" ]]; then
  # Bug mode: no test-writer. The approved reproduction test must fail on the current code, for the same reasons as RED.
  stage "RED (bug mode): the approved reproduction test must fail on the current code"
  # Only the reproduction test (it may already be on the base branch, so new_test_files may not list it). Decided by
  # the adapter's word (red_gate block), never by an exit code, as in the RED gate of mode full
  red_require_failed "$(red_run /tmp/out/red.txt "$REPRO")" /tmp/out/red.txt \
    "reproduction test ${REPRO} already passes before any code change (it does not reproduce the bug)" \
    "RED gate could not run the reproduction test ${REPRO}"
  strip_colors < /tmp/out/red.txt | tail -n 60 | sed 's/^/    /'
  log "RED: scenario coverage of the bug (${BUG_SCENARIO})"
  scenario_gate
  git add -- "$REPRO"
  git diff --cached --quiet || git commit -q -m "test: reproduce bug ${BUG}"
  TEST_SHA="$(git rev-parse HEAD)"
  log "RED gate: PASSED (reproduction test committed as ${TEST_SHA:0:8})"
  else
  stage "RED: test-writer writes failing tests"
  # In the RED step the tests must fail -> stop-gate is off (it requires pnpm test to pass). The RED gate below is still checked by the script.
  export SKIP_STOP_GATE=1
  run_agent test-writer /tmp/out/test.txt "Write the tests for this task BEFORE the production code exists.
The new tests MUST FAIL on the current code (that is expected: the code-writer will implement the change afterwards).
Do not try to make them pass and do not touch production code. Make sure they fail because the behaviour is missing,
not because of a typo or a broken import of a test helper.

## Task
${TASK}

## Test plan
${TEST_PLAN}

## Rules
${RULES_TEST}" "${TOOLS_TEST_WRITER[@]}"
  unset SKIP_STOP_GATE
  if [[ "$TIER" == fast ]]; then
    take_plan test-writer /tmp/out/test.txt /tmp/plan/test-plan.md
    TEST_PLAN="$(cat /tmp/plan/test-plan.md)"
  fi
  assert_only "$BASE_SHA" "$TEST_RE" "test-writer"
  [[ -n "$(changed_since "$BASE_SHA")" ]] || fail "test-writer wrote no tests"
  log "RED gate: new tests must fail on the current code"
  # Decided by the adapter's word (red_gate block), not by an exit code: a runner that cannot start also exits non-zero
  mapfile -t RED_FILES < <(new_test_files "$BASE_SHA")
  (( ${#RED_FILES[@]} )) || fail "test-writer wrote no test files (stack.testFile ${TEST_FILE_RE} in ${TEST_RE})"
  red_require_failed "$(red_run /tmp/out/red.txt "${RED_FILES[@]}")" /tmp/out/red.txt \
    "new tests already pass before any code change (they do not test the new behaviour)" \
    "RED gate could not run the new tests"
  strip_colors < /tmp/out/red.txt | tail -n 60 | sed 's/^/    /'
  log "RED: spec scenario coverage (checked again at REVIEW, where it blocks approval)"
  scenario_gate
  TEST_SHA="$(commit_stage "test: ${PR_TITLE}")"
  log "RED gate: PASSED (tests committed as ${TEST_SHA:0:8})"
  fi

  # ---------- 3. GREEN ----------
  stage "GREEN: code-writer makes the tests pass"
  run_agent code-writer /tmp/out/code.txt "Implement this task. Tests for it were already written by another agent and currently fail
(see \`git show --stat HEAD\`). Make them pass by implementing the behaviour, not by targeting the tests.

## Task
${TASK}

## Code plan
${CODE_PLAN}

## Rules
${RULES_CODE}" "${TOOLS_CODE_WRITER[@]}"
  if [[ "$TIER" == fast && -z "$BUG" ]]; then
    take_plan code-writer /tmp/out/code.txt /tmp/plan/code-plan.md
    CODE_PLAN="$(cat /tmp/plan/code-plan.md)"
  fi
  [[ -n "$(changed_since "$TEST_SHA")" ]] || fail "code-writer made no changes"
  ci_gate "$TEST_SHA" /tmp/out/code.txt
  CODE_SHA="$(commit_stage "${PR_TITLE}")"

  # ---------- 4. REVIEW ----------
  round=0
  CRITIC_HISTORY=""; SEC_HISTORY=""
  while true; do
    stage "REVIEW round $((round + 1)): mutation + code-reviewer + test-critic + security-reviewer"
    # Each critic round is a new session: give it the previous round's review + the test-writer's answer, so the critic does not change its mind / ask for what cannot be done
    if (( round > 0 )); then
      CRITIC_HISTORY="## Previous round
This is review round $((round + 1)). Your previous review and the test-writer's answer are below.
Rules for this round:
- Return CHANGES only for (a) items of the previous review that are still not addressed and still valid, or
  (b) a NEW issue that would let a real bug in the task's behaviour go unnoticed.
- Do not reverse a request from the previous review (e.g. ask to delete a test it asked for, or the opposite)
  unless it was plainly wrong; if so, say why.
- Items the test-writer explained it cannot do (e.g. needs a new dependency or an HTTP-level test) go under
  'Accepted gaps' and do not block.

### Previous review
$(cat /tmp/out/test-review-prev.txt)

### Test-writer's answer
$(cat /tmp/out/test-fix.txt)
"
      # Same rules for the security-reviewer: it sees its previous review and both writers' answers
      SEC_HISTORY="## Previous round
This is review round $((round + 1)). Your previous security review and the writers' answers are below.
Rules for this round:
- Return CHANGES only for (a) findings of the previous review that are still not addressed and still valid, or
  (b) a NEW HIGH or MEDIUM finding in the diff.
- Do not reverse a request from the previous review unless it was plainly wrong; if so, say why.
- Items a writer explained it cannot do (e.g. needs a new dependency) go under 'Accepted gaps' and do not block.

### Previous security review
$(cat /tmp/out/security-review-prev.txt)

### Test-writer's answer
$(cat /tmp/out/test-fix.txt)

### Code-writer's answer
$(cat /tmp/out/code-fix.txt)
"
    fi
    mutation_gate
    MUT_STATE=low; MUT_TEXT=LOW   # dispatch.sh runs a fast task again with strong on "low"; that makes no stryker faster
    if [[ "$MUT_OK" == 1 ]]; then MUT_STATE=ok; MUT_TEXT=OK; elif [[ "$MUT_TIMEOUT" == 1 ]]; then MUT_STATE=none; MUT_TEXT="TIMED OUT"; fi
    scenario_gate
    run_agent code-reviewer /tmp/out/code-review.txt "Review the change on this branch: \`git diff ${BASE_SHA} HEAD\` (tests were written first by another agent, then the code).

## Task
${TASK}

## Code plan
${CODE_PLAN}

## Result of pnpm ci:local on this commit (run by the pipeline)
$(strip_colors < /tmp/ci.log | sed -n '/== Summary ==/,$p')

Also flag: code that special-cases test inputs or behaves differently under test, and anything outside the task scope.
End your answer with exactly one line: \`VERDICT: APPROVE\` (no blocking issue) or \`VERDICT: CHANGES\` (list the blocking issues above it, each with file:line)." "${TOOLS_REVIEWER[@]}"
    run_agent test-critic /tmp/out/test-review.txt "Review the tests added on this branch: \`git diff ${BASE_SHA} HEAD -- backend/test frontend/test\`.
Mutation testing was already run by the pipeline on the changed src files (do not run stryker yourself):
$(cat /tmp/out/mutation.txt)

Spec scenario coverage (checked by the pipeline: each scenario of the task needs a test named after its ID):
$(cat /tmp/out/scenarios.txt)

Output of the new tests BEFORE the code existed (they must have failed because the behaviour was missing):
$(strip_colors < /tmp/out/red.txt | tail -n 80)

## Task
${TASK}

## Test plan
${TEST_PLAN}

${CRITIC_HISTORY}
The test-writer cannot delete files itself; it asks the pipeline to delete test files added on this branch.
Put nice-to-have remarks under 'Optional': they do not block.
End your answer with exactly one line: \`VERDICT: APPROVE\` (tests would catch real bugs in this behaviour) or \`VERDICT: CHANGES\` (list what to fix above it)." "${TOOLS_REVIEWER[@]}"
    run_agent security-reviewer /tmp/out/security-review.txt "Security-review the change on this branch: \`git diff ${BASE_SHA} HEAD\`.
Use exactly this diff; do not look up the base branch yourself. Follow your agent file and the security-review skill.

## Task
${TASK}

${SEC_HISTORY}
End your answer with exactly one line: \`VERDICT: APPROVE\` (your verdict is PASS) or \`VERDICT: CHANGES\` (your verdict is CHANGES REQUIRED)." "${TOOLS_REVIEWER[@]}"
    CODE_V="$(verdict /tmp/out/code-review.txt)"; TEST_V="$(verdict /tmp/out/test-review.txt)"
    SEC_V="$(verdict /tmp/out/security-review.txt)"
    cp /tmp/out/test-review.txt /tmp/out/test-review-prev.txt
    cp /tmp/out/security-review.txt /tmp/out/security-review-prev.txt
    CODE_V="${CODE_V:-CHANGES}"; TEST_V="${TEST_V:-CHANGES}"; SEC_V="${SEC_V:-CHANGES}"   # no VERDICT counts as not approved
    {
      echo "### Round $((round + 1)): code-reviewer=${CODE_V}, test-critic=${TEST_V}, security=${SEC_V}, mutation=${MUT_TEXT}, scenarios=$([[ $SCN_OK == 1 ]] && echo OK || echo MISSING)"
    } >> /tmp/out/review.txt
    log "REVIEW: code-reviewer=${CODE_V} test-critic=${TEST_V} security=${SEC_V} mutation_ok=${MUT_OK} scenarios_ok=${SCN_OK}"
    if [[ "$CODE_V" == APPROVE && "$TEST_V" == APPROVE && "$SEC_V" == APPROVE && "$MUT_OK" == 1 && "$SCN_OK" == 1 ]]; then
      REVIEW_DONE=1; break
    fi
    # Permissions in the spec are wrong or missing: no writer can fix that, go back to the spec harness
    if [[ "$SEC_V" == CHANGES ]] && grep -Eq '^[[:space:]`*>-]*SPEC_PROBLEM:' /tmp/out/security-review.txt; then
      log "REVIEW: security-reviewer reported a SPEC_PROBLEM (permissions), stopping the review (draft PR)"
      echo "### Stopped: security review found a spec problem (permissions)" >> /tmp/out/review.txt
      SEC_SPEC_PROBLEM=1; REVIEW_DONE=0; break
    fi
    (( round < REVIEW_ROUNDS )) || break
    round=$((round + 1))
    echo "(the test-writer did not run in this round: only the code review asked for changes)" > /tmp/out/test-fix.txt
    # code-fix.txt keeps the code-writer's answer of this round for the next security review
    echo "(the code-writer did not run in this round)" > /tmp/out/code-fix.txt
    if [[ "$SEC_V" == CHANGES ]]; then
      SEC_FOR_TESTS="## Security review
$(cat /tmp/out/security-review.txt)
For each HIGH or MEDIUM finding above, write one test in test/public that proves the vulnerability (e.g. user A
requesting user B's resource must be denied). Such a test may fail: the code is not fixed yet."
    else
      SEC_FOR_TESTS=""
    fi

    if [[ "$TEST_V" == CHANGES || "$MUT_OK" == 0 || "$SCN_OK" == 0 || "$SEC_V" == CHANGES ]]; then
      stage "REVIEW round ${round}: test-writer addresses test review"
      # Here the test-writer may write failing tests on purpose (a security finding, code it thinks is wrong):
      # stop-gate must not push it to weaken them. The gates of run.sh after it (assert_only, ci_gate) still decide.
      export SKIP_STOP_GATE=1
      run_agent test-writer /tmp/out/test-fix.txt "Improve the tests on this branch based on the review below. The production code now exists.
Tests must check the behaviour asked for in the task; do not weaken them to match the code.
If you think the code is wrong, write a test that shows it (it may fail) and explain.

## Task
${TASK}

## Test review
$(cat /tmp/out/test-review.txt)

## Mutation testing
$(cat /tmp/out/mutation.txt)

## Spec scenario coverage
$(cat /tmp/out/scenarios.txt)
Each missing scenario needs a test whose name starts with its ID (see the task's Spec section).

${SEC_FOR_TESTS}

## Deleting a test file
You cannot delete files yourself. To delete a test file that was ADDED on this branch, put a line
\`DELETE: <path from the repo root>\` at the start of a line in your final answer (one line per file, no other text on it),
e.g. \`DELETE: backend/test/public/foo.test.ts\`. The pipeline deletes it after you exit.
Files that existed before this branch cannot be deleted.

## Your answer
End with a short 'Response to review' list: for each review item, say what you did, or why you did not do it.
The next reviewer reads this.

## Rules
${RULES_TEST}" "${TOOLS_TEST_WRITER[@]}"
      unset SKIP_STOP_GATE
      apply_test_deletions /tmp/out/test-fix.txt
      assert_only "$CODE_SHA" "$TEST_RE" "test-writer"
      if [[ -n "$(changed_since "$CODE_SHA")" ]]; then
        TEST_SHA="$(commit_stage "test: address review (round ${round})")"
      fi
    fi

    STAGE_SHA="$(git rev-parse HEAD)"
    if [[ "$CODE_V" == CHANGES || "$SEC_V" == CHANGES ]]; then
      stage "REVIEW round ${round}: code-writer addresses code review + security review"
      run_agent code-writer /tmp/out/code-fix.txt "Address the code review and the security review below for this task (fix every HIGH / MEDIUM
security finding at its source). Tests may have been updated by another agent, including tests that prove a security
finding; make them pass.

## Task
${TASK}

## Code review (verdict: ${CODE_V})
$(cat /tmp/out/code-review.txt)

## Security review (verdict: ${SEC_V})
$(cat /tmp/out/security-review.txt)

## Rules
${RULES_CODE}" "${TOOLS_CODE_WRITER[@]}"
    fi
    # new tests may make CI fail: code-writer fixes that in this gate
    ci_gate "$STAGE_SHA" "$([[ "$CODE_V" == CHANGES || "$SEC_V" == CHANGES ]] && echo /tmp/out/code-fix.txt || true)"
    if [[ -n "$(changed_since "$STAGE_SHA")" ]]; then
      CODE_SHA="$(commit_stage "fix: address review (round ${round})")"
    else
      CODE_SHA="$STAGE_SHA"
    fi
  done
fi

# ---------- 5. EXPORT (PR body; the host pushes and opens the PR) ----------
stage "EXPORT: PR body, then the branch is printed as an artifact (on exit)"
if [[ -n "$BUG" ]]; then
  log "bug: approval.py verify --bug ${BUG} (again, before the PR)"
  noenv python3 .specify/scripts/approval.py verify --bug "$BUG" || fail "reproduction test or bug record changed during the run"
fi
CI_SUMMARY="$(strip_colors < /tmp/ci.log | sed -n '/== Summary ==/,$p')"
git --no-pager log --oneline "${BASE_SHA}..HEAD"
git --no-pager diff --stat "${BASE_SHA}" HEAD

section() { echo "<details><summary>$1</summary>"; echo; echo '```'; head -c "${3:-6000}" "$2"; echo; echo '```'; echo "</details>"; echo; }
{
  echo "## Task"; echo "${TASK}"; echo
  echo "## Pipeline (mode: ${MODE}, tier: ${TIER}, model: ${MODEL}, used: ${USE_MODELS:-unknown})"
  echo '```'; git --no-pager log --reverse --format='%h %s' "${BASE_SHA}..HEAD"; echo '```'
  echo "CI fix rounds: ${FIX_ROUNDS}"; echo
  if [[ "$MODE" == full ]]; then
    cat /tmp/out/review.txt; echo
    if [[ -n "$BUG" ]]; then
      section "Code plan (approved root cause, bugs/${BUG}/investigation.md)" /tmp/plan/code-plan.md
    else
      section "Code plan ($([[ "$TIER" == fast ]] && echo code-writer || echo code-planner))" /tmp/plan/code-plan.md
      section "Test plan ($([[ "$TIER" == fast ]] && echo test-writer || echo test-planner))" /tmp/plan/test-plan.md
    fi
    strip_colors < /tmp/out/red.txt | tail -n 60 > /tmp/out/red-tail.txt
    section "RED: new tests failing before the code change" /tmp/out/red-tail.txt
    section "Mutation testing" /tmp/out/mutation.txt
    section "Spec scenario coverage" /tmp/out/scenarios.txt
    section "Code review (last round)" /tmp/out/code-review.txt
    section "Test review (last round)" /tmp/out/test-review.txt
    section "Security review (last round)" /tmp/out/security-review.txt
  fi
  if [[ -n "$CHANGE" ]]; then
    echo "## Spec"
    echo "Change \`${CHANGE}\`, tasks: ${SPEC_TASKS:-all}. Scenarios: ${SCENARIOS:-none}"; echo
    { grep -hE '^[[:space:]]*SPEC_PROBLEM:' /tmp/plan/*.md /tmp/out/*.txt 2>/dev/null || true; } | sort -u > /tmp/out/spec-problems.txt
    if [[ -s /tmp/out/spec-problems.txt ]]; then
      echo "**Spec problems reported by the agents** (go back to the spec harness, the spec was not changed):"
      echo '```'; cat /tmp/out/spec-problems.txt; echo '```'; echo
    fi
  fi
  if [[ -n "$BUG" ]]; then
    echo "## Bug"
    echo "- Bug: \`${BUG}\` (record: \`bugs/${BUG}/\`, committed first)"
    echo "- Violated scenario: ${BUG_SCENARIO}"
    echo "- Reproduction test: \`${REPRO}\` (approved with the root cause; failed before the fix, see RED)"
    echo "- Approved root cause: $(noenv node -e 'try { const a = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")); console.log(a["root-cause"].summary || "(no summary)") } catch (e) { console.log("(unreadable)") }' "bugs/${BUG}/approval.json")"
    echo
  fi
  echo "## Local CI (run in the agent pod before opening this PR)"
  echo '```'; echo "${CI_SUMMARY}"; echo '```'; echo
  echo "Made by headless Claude Code sessions in Kubernetes Job \`agent-${JOB_ID}\`, dispatched with \`k8s/agents/dispatch.sh\`."
  echo; echo "🤖 Generated with [Claude Code](https://claude.com/claude-code)"
} > /tmp/out/pr-body.md

# No push and no PR from the pod: on_exit prints the artifact, collect.sh on the host pushes and opens the PR
# (draft unless SUCCESS) and prints the final "RESULT: ... pr=<url>".
log "Done (branch ${BRANCH}; collect.sh on the host opens the PR)"
if [[ "$REVIEW_DONE" == 1 ]]; then
  RESULT="SUCCESS"
elif [[ "$SEC_SPEC_PROBLEM" == 1 ]]; then
  RESULT="FAILED reason=security review found a spec problem (permissions): back to the spec harness (draft PR for a human)"
else
  RESULT="FAILED reason=review not approved after ${REVIEW_ROUNDS} rounds (draft PR for a human)"
fi
