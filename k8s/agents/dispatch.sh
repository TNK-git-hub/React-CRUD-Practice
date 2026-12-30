#!/usr/bin/env bash
# Hands ONE task to an agent running headless in a pod (kind cluster), waits for it to end, prints the result.
#
# Usage (from the repo root):
#   bash k8s/agents/dispatch.sh <job-id> <task-file|-> --title "<PR title>" [--mode full|code-only] [--base <branch>]
#                               [--change NNN-<feature> [--tasks T001,T002] | --bug <YYYYMMDD>-<slug>]
#                               [--tier fast|strong] [--no-wait] [--no-private] [--dry-run]
#
#        bash k8s/agents/dispatch.sh --hidden-only <PR number|url> [--base <branch>] [--bug <id>]
#
#   --hidden-only  only runs the hidden tests of this machine on a PR that is already open (opened by a second run of
#                collect.sh, or its hidden run was SKIPPED). No Job, no agent. Only an open PR of this repo, not a fork, on
#                an agent/* branch, whose files are all in the agent areas (--bug <id>: the record of that bug too).
#                Last line: "RESULT: HIDDEN-PASS pr=<url> commit=<sha>", or "RESULT: FAILED reason=..." when they failed OR
#                did not run; exit 0 only on HIDDEN-PASS. It says nothing about the review or the CI of the PR.
#   <job-id>     lower-case letters, digits, "-" (e.g. example-task). The branch will be agent/<job-id>-<timestamp>.
#   <task-file>  a markdown file describing the task (goal, files that may change, done criteria). See tasks/EXAMPLE.md.
#                "-" (only with --change or --bug): the task is generated from the spec / the bug record.
#   --change     follow a spec of the spec harness: specs/changes/NNN-<feature>/ (spec.md, plan.md, tasks.md, checklists/).
#                The whole specs/ folder of this machine is sent to the pod, so an uncommitted spec works too (it does not get into the PR).
#   --tasks      do only these tasks of tasks.md (default: every task). Their scenarios must have tests.
#   --bug        steps f-g of the bug flow (skill bug-fix-flow) for bugs/<id>/: needs a root-cause approval that still
#                matches (approval.py verify --bug <id>, which also covers the reproduction test). Mode full only, not
#                with --change / --tasks. The pod skips PLAN, checks that the reproduction test fails, then GREEN + REVIEW.
#   --mode      full (default): plan → test-writer (RED) → code-writer (GREEN) → mutation + review → PR.
#                code-only: only code-writer, then the PR (small jobs that need no new tests).
#   --base       the branch to clone and open the PR into (default: the "Base branch" line of CLAUDE.md). It must be pushed to origin.
#   --tier       the model label of a run without --change (default: strong). With --change the label is the approved one:
#                the highest `tier:` of the selected tasks of tasks.md; a task without one stops here.
#                harness/tiers.yaml turns the label into a model name.
#   --escalate "<reason>"  run with strong whatever the tier. dispatch.sh calls itself with it, once, when a `fast` run
#                had escalate_after red CI gates, a mutation score below the minimum, or failing hidden tests on a green PR.
#   --no-wait    create the Job and exit at once, without following the log.
#   --no-private do not run the hidden tests (test/private, only on this machine) on the PR's branch.
#   --dry-run    only check the input and print the manifests; create NOTHING in the cluster.
#
# To run in parallel: call several commands at once (one job-id per task).
# When there is a PR (SUCCESS, or FAILED with a draft PR): also prints "PRIVATE: PASS|FAIL|SKIPPED" (counts only, no test content, so nothing leaks to the agents).
# Every run it waited for adds a row to docs/harness/runs.csv (tier, model, red gates, result; no hidden-test content).
# The last line is always "RESULT: SUCCESS pr=<url>" or "RESULT: FAILED reason=<reason>"; exit 0 only on SUCCESS.
set -euo pipefail

usage() { sed -n '2,40p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
fail() { echo "RESULT: FAILED reason=$*"; exit 1; }

[[ $# -ge 2 ]] || usage
ORIG_ARGS=("$@")
HIDDEN_ONLY=""; JOB_ID=""; TASK_FILE=""
if [[ "$1" == --hidden-only ]]; then
  HIDDEN_ONLY="$2"; [[ -n "$HIDDEN_ONLY" ]] || usage
  for a in "${@:3}"; do [[ "$a" != --* || "$a" == --base || "$a" == --bug ]] || fail "$a cannot go with --hidden-only"; done
else
  JOB_ID="$1"; TASK_FILE="$2"
fi
shift 2
TITLE=""; BASE=""; MODE="full"; WAIT=1; DRY=0; PRIVATE=1; CHANGE=""; SPEC_TASKS=""; BUG=""; TIER=""; ESCALATE=""; HIDDEN=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --title) TITLE="${2:-}"; shift 2 ;;
    --base) BASE="${2:-}"; shift 2 ;;
    --mode) MODE="${2:-}"; shift 2 ;;
    --change) CHANGE="${2:-}"; shift 2 ;;
    --tasks) SPEC_TASKS="${2:-}"; shift 2 ;;
    --bug) BUG="${2:-}"; shift 2 ;;
    --tier) TIER="${2:-}"; [[ "$TIER" == fast || "$TIER" == strong ]] || fail "invalid --tier '$TIER' (fast|strong)"; shift 2 ;;
    --escalate) ESCALATE="${2:-}"; [[ -n "${ESCALATE// }" ]] || fail "--escalate needs a reason"; shift 2 ;;
    --no-private) PRIVATE=0; shift ;;
    --no-wait) WAIT=0; shift ;;
    --dry-run) DRY=1; shift ;;
    *) usage ;;
  esac
done

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DIR="$ROOT/k8s/agents"

# Default base branch: the line "- Base branch: `<name>`" in section Branches of CLAUDE.md (not hard-coded here).
# --base overrides it, but prints a WARNING when it differs from CLAUDE.md (the PR would go into another branch than the one the spec harness uses).
CLAUDE_BASE="$(sed -nE 's/^- Base branch: `([^`]+)`.*/\1/p' "$ROOT/CLAUDE.md" 2>/dev/null || true)"
[[ "$CLAUDE_BASE" != *$'\n'* ]] || fail "CLAUDE.md has more than one '- Base branch:' line"
if [[ -z "$BASE" ]]; then
  [[ -n "$CLAUDE_BASE" ]] || fail "no base branch: CLAUDE.md has no line '- Base branch: \`<name>\`' (or pass --base)"
  BASE="$CLAUDE_BASE"
elif [[ "$BASE" != "$CLAUDE_BASE" ]]; then
  echo "WARNING: --base '$BASE' differs from the Base branch in CLAUDE.md ('${CLAUDE_BASE:-<none>}'): the pod clones '$BASE' and the PR is opened into '$BASE'."
fi

# --- hidden tests: test/private exists only on this machine (gitignored); the agents in the pod never see it ---
# Run on the PR's branch in a temporary git worktree, one package at a time (a failing package does not make the other one skipped).
# Prints only counts: files that do not load / failing tests / passing tests / type errors. Never test names or content;
# the full log (git, rsync, test runner + typecheck) and the temporary worktree are in the hidden-test log folder
# ${XDG_STATE_HOME:-$HOME/.local/state}/ai-native-harness/hidden-test-logs/ (mode 0700), outside the repo: for the user
# only, never read by a Claude session (guard.mjs blocks it). How to run them: the stack profile of
# .claude/harness.json (stack.commands.install, private, privateTypecheck; the report read by stack_adapter.py).
# >>> private_package (self-contained: .specify/scripts/test_dispatch_private.py extracts this block and sources it)
# private_package <root with .claude/harness.json> <worktree> <package> <folder inside the package> <log>: runs the hidden
# tests of that folder in <worktree>/<package> with stack.commands.private, then stack.commands.privateTypecheck when it is
# set; appends their output to <log>; prints one line of counts, "files N, load errors N, tests N fail / N pass" (from
# stack_adapter.py summary) plus ", type errors N"; returns 1 when a test failed, a file did not load, the report is
# missing or the typecheck failed. "load error" (vitest) = a file with no test result at all (syntax error, import of a
# module that cannot be found, an error at the top level); pytest: every error of the JUnit report.
# It also counts the hidden test files of the folder (names matching stack.testFile, _stale/ left out) and passes the
# count to the summary: a report with fewer files fails ("files 0 of 3 expected, 3 NOT RUN"), so a runner config that
# never sees the folder is not a PASS; a report with every file but no test passed or failed ends ", NO TEST RAN" and
# fails too. A count that is not a plain integer fails the package before anything runs (fail closed).
private_package() {
  local root="$1" wt="$2" pkg="$3" sub="$4" plog="$5" runner ext report out sum ok=0 tlog nerr pattern a test_file_re expect
  local hc=(python3 "$root/.specify/scripts/harness_config.py") cmd=() tc=()
  runner="$("${hc[@]}" get stack.runner --root "$root")" || { echo "harness.json missing or invalid"; return 1; }
  ext=json; [[ "$runner" == pytest ]] && ext=xml
  report="$wt/private-$pkg.$ext"
  test_file_re="$("${hc[@]}" get testFile --regex --root "$root")" || { echo "harness.json missing or invalid"; return 1; }
  # hidden test files the runner must report: names matching stack.testFile (copy_private_tests left out _stale/ already)
  expect="$(find "$wt/$pkg/$sub" -path "$wt/$pkg/$sub/_stale" -prune -o -type f -print 2>/dev/null | sed 's#.*/##' \
    | grep -cE -- "$test_file_re" || true)"
  if [[ ! "$expect" =~ ^[0-9]+$ ]]; then
    echo "## $pkg: hidden test files could not be counted, nothing run" >> "$plog"
    echo "hidden test files could not be counted"; return 1
  fi
  out="$("${hc[@]}" argv private --set "dir=$sub" --set "report=$report" --root "$root")" \
    || { echo "harness.json missing or invalid"; return 1; }
  while IFS= read -r a; do cmd+=("$a"); done <<<"$out"
  echo "## $pkg: $runner" >> "$plog"
  (cd "$wt/$pkg" && "${cmd[@]}") >> "$plog" 2>&1 || true
  if [[ -s "$report" ]]; then
    sum="$(python3 "$root/.specify/scripts/stack_adapter.py" summary --report "$report" --expect-files "$expect" --root "$root" 2>>"$plog")" || ok=1
  else
    sum="no $runner report ($runner crashed)"; ok=1
  fi
  # Type errors: vitest does not typecheck, so an import with a wrong name or type only shows up here (exit 3: none set)
  if out="$("${hc[@]}" argv privateTypecheck --root "$root" 2>/dev/null)"; then
    while IFS= read -r a; do tc+=("$a"); done <<<"$out"
    pattern="$("${hc[@]}" get stack.commands.privateTypecheck.errorPattern --root "$root")"
    tlog="$wt/private-$pkg-tsc.log"
    echo "## $pkg: ${tc[*]}" >> "$plog"
    if (cd "$wt/$pkg" && "${tc[@]}") > "$tlog" 2>&1; then
      sum="$sum, type errors 0"
    else
      nerr="$(grep -cE "$pattern" "$tlog" || true)"
      if [[ "${nerr:-0}" -gt 0 ]]; then sum="$sum, type errors $nerr"; else sum="$sum, typecheck failed (no TS errors parsed)"; fi
      ok=1
    fi
    cat "$tlog" >> "$plog"
  fi
  echo "$sum"
  return "$ok"
}
# <<< private_package
# pr_commit_ok <ref> <commit>: 0 when <ref>, just fetched from origin, is still <commit> and every file it changes is in
# the agent areas of .claude/harness.json AT the commit where it left origin/$BASE: the check of collect.sh, again, for a
# PR that may have been pushed to since. Anything that cannot be read is a refusal. Prints the reason and returns 1.
pr_commit_ok() {
  local sha from cfg areas changed outside rc=0
  sha="$(git -C "$ROOT" rev-parse --verify -q "$1^{commit}")" || { echo "cannot read the fetched branch"; return 1; }
  [[ "$sha" == "$2" ]] || { echo "the branch is now at ${sha:0:12}, not at the PR's commit ${2:0:12}: run it again"; return 1; }
  git -C "$ROOT" fetch -q origin "+refs/heads/$BASE:refs/remotes/origin/$BASE" || { echo "cannot fetch $BASE"; return 1; }
  from="$(git -C "$ROOT" merge-base "refs/remotes/origin/$BASE" "$sha")" || { echo "the branch does not start from $BASE"; return 1; }
  cfg="$(git -C "$ROOT" show "$from:.claude/harness.json")" || { echo "no harness.json at the base commit"; return 1; }
  areas="$(python3 "$ROOT/.specify/scripts/harness_config.py" get pod.agentAreas --regex --config - <<<"$cfg")" \
    && [[ -n "$areas" ]] || { echo "harness.json at the base commit is invalid"; return 1; }
  [[ -z "$BUG" ]] || areas="${areas%)/}|bugs/$BUG)/"   # as in collect.sh: the record of this bug only
  changed="$(git -C "$ROOT" diff --no-renames --name-only "$from" "$sha")" || { echo "cannot list the changed files"; return 1; }
  [[ -n "$changed" ]] || { echo "the branch changes no file"; return 1; }
  outside="$(grep -Ev "$areas" <<<"$changed")" || rc=$?   # 1 = no line outside; 2 = grep itself failed
  [[ "$rc" == 1 ]] || { echo "files outside the agent areas: $(paste -sd' ' - <<<"$outside")"; return 1; }
}
# >>> copy_private_tests (self-contained: the harness check extracts this block and sources it)
# copy_private_tests <from root> <to root> <hidden test folder>...: copies each folder WITHOUT its _stale/ (tests
# quarantined by private_tests.py), so vitest and typecheck:private in the worktree never see them. Returns 1 as soon as
# one folder cannot be copied (a partial copy would count fewer hidden tests and could pass).
copy_private_tests() {
  local from="$1" to="$2" d; shift 2
  for d in "$@"; do
    [[ -d "$from/$d" ]] || continue
    mkdir -p "$to/$d" || return 1
    rsync -a --exclude '/_stale/' "$from/$d/" "$to/$d/" || return 1
  done
}
# <<< copy_private_tests
# hidden_log_dir: prints the folder of the hidden-test logs; status 1 without an absolute one.
# XDG Base Directory spec: a relative XDG_STATE_HOME is invalid and ignored; $HOME/.local/state only with an absolute
# HOME. No absolute folder: none (a relative one would be made under the folder dispatch.sh runs from, the repo)
hidden_log_dir() {
  if [[ "${XDG_STATE_HOME:-}" == /* ]]; then printf '%s' "$XDG_STATE_HOME/ai-native-harness/hidden-test-logs"
  elif [[ "${HOME:-}" == /* ]]; then printf '%s' "$HOME/.local/state/ai-native-harness/hidden-test-logs"
  else return 1
  fi
}
# run_private <PR url> [<commit>]: the hidden run; with <commit> (--hidden-only) only when pr_commit_ok accepts the fetched
# branch, checked on the very ref the worktree is made from, before anything of it is checked out. Sets HIDDEN to PASS, FAIL or SKIPPED. Every failure prints one
# "PRIVATE: SKIPPED (<reason>)" line and returns 0.
# The PR's branch is fetched into a ref of this run only, refs/hidden-run/<job-id>.<pid> (two dispatches of the same job
# id do not share it), and the worktree is made from that ref, never from FETCH_HEAD: dispatches run in parallel (one per
# task) share the repo's FETCH_HEAD, so another run's
# fetch between this fetch and the worktree add would make this run test the other branch. The hidden tests are copied
# only into that worktree (a failed fetch or worktree add copies nothing). Traps on EXIT, INT, TERM and HUP are set
# BEFORE mktemp makes the worktree folder; they remove every folder of this run (worktree.<job-id>.<pid>.*: the name is
# not known yet when the traps are set), prune git's worktree list and delete the ref. The caller's own traps are put
# back afterwards, and the EXIT trap of the caller runs from it in the meantime. INT / TERM / HUP end the script with
# 130 / 143 / 129 after the clean-up: no PRIVATE line, and dispatch.sh prints no RESULT line after it. A normal end keeps
# the caller's exit code.
run_private() {
  local pr_url="$1" want="${2:-}" why branch wt wt_prefix ref plog state pkg sub d private_dirs test_file_re install_argv a have=0 sum ok=1
  local joined clean old_exit old_int old_term old_hup exit_body="" parts=() install=() t=()
  # the PRIVATE line, and its first word in HIDDEN for the caller (no pipe or $(...): "Running ..." must show at once)
  private_line() { HIDDEN="${1%% *}"; echo "PRIVATE: $1"; }
  # hidden test folders (areas.testPrivate of .claude/harness.json), each "<package>/<folder in the package>"
  private_dirs="$(python3 "$ROOT/.specify/scripts/harness_config.py" get areas.testPrivate --list --root "$ROOT")" \
    || { private_line "SKIPPED (harness.json missing or invalid)"; return 0; }
  test_file_re="$(python3 "$ROOT/.specify/scripts/harness_config.py" get testFile --regex --root "$ROOT")" \
    || { private_line "SKIPPED (harness.json missing or invalid)"; return 0; }
  for d in $private_dirs; do   # a file whose name matches stack.testFile; quarantined tests (_stale/) do not count
    [[ -n "$(find "$ROOT/$d" -path "$ROOT/$d/_stale" -prune -o -type f -print 2>/dev/null | sed 's#.*/##' \
      | grep -E "$test_file_re" | head -n 1)" ]] && have=1
  done
  [[ "$have" == 1 ]] || { private_line "SKIPPED (no hidden tests on this machine)"; return 0; }
  branch="$(gh pr view "$pr_url" --json headRefName -q .headRefName)" || { private_line "SKIPPED (cannot read PR branch)"; return 0; }
  # the log and the worktree: outside the repo, in a folder only the user can open
  state="$(hidden_log_dir)" || { private_line "SKIPPED (no absolute state folder)"; return 0; }
  (umask 077 && mkdir -p "$state" && chmod 700 "$state") 2>/dev/null \
    || { private_line "SKIPPED (cannot create the hidden-test log folder $state)"; return 0; }
  plog="$state/$JOB_ID-private-$(date +%Y-%m-%dT%H-%M-%S).log"
  (umask 077 && : > "$plog") 2>/dev/null || { private_line "SKIPPED (cannot write $plog)"; return 0; }
  # this run's ref and worktree folders (the pid tells apart two dispatches of the same job id)
  ref="refs/hidden-run/$JOB_ID.$$"
  wt_prefix="$state/worktree.$JOB_ID.$$."
  # clean-up of this run, run by the traps and at the end; the caller's traps are restored at the end. Each step ends in
  # "|| true": a trap runs under the caller's set -e. rm -rf before prune: prune drops the worktrees whose folder is gone
  clean="rm -rf -- $(printf %q "$wt_prefix")* 2>/dev/null || true;"
  clean+=" git -C $(printf %q "$ROOT") worktree prune >/dev/null 2>&1 || true;"
  clean+=" git -C $(printf %q "$ROOT") update-ref -d $(printf %q "$ref") >/dev/null 2>&1 || true"
  old_exit="$(trap -p EXIT)"; old_int="$(trap -p INT)"; old_term="$(trap -p TERM)"; old_hup="$(trap -p HUP)"
  if [[ -n "$old_exit" ]]; then eval "t=($old_exit)"; exit_body="${t[2]}"; fi   # trap -- '<body>' EXIT
  # shellcheck disable=SC2064   # expand now: $clean is local to this function
  trap "$clean; ${exit_body:-:}" EXIT
  # shellcheck disable=SC2064
  trap "$clean; exit 130" INT
  # shellcheck disable=SC2064
  trap "$clean; exit 143" TERM
  # shellcheck disable=SC2064
  trap "$clean; exit 129" HUP
  echo "Running hidden tests on $branch -> $plog"
  # stack.commands.install (null: no install step); exit 3 of `argv` = not set
  if install_argv="$(python3 "$ROOT/.specify/scripts/harness_config.py" argv install --root "$ROOT" 2>/dev/null)"; then
    while IFS= read -r a; do install+=("$a"); done <<<"$install_argv"
  fi
  # every step's output goes to the log; stdout gets one PRIVATE line of counts
  if ! wt="$(mktemp -d "${wt_prefix}XXXXXX" 2>>"$plog")"; then
    private_line "SKIPPED (cannot create a temporary folder)"
  elif ! git -C "$ROOT" fetch -q origin "+refs/heads/$branch:$ref" >>"$plog" 2>&1; then
    private_line "SKIPPED (cannot fetch $branch)"
  elif [[ -n "$want" ]] && ! why="$(pr_commit_ok "$ref" "$want" 2>>"$plog")"; then
    private_line "SKIPPED ($why)"
  elif ! git -C "$ROOT" worktree add -q --detach "$wt" "$ref" >>"$plog" 2>&1; then
    private_line "SKIPPED (cannot create a worktree of $branch)"
  # shellcheck disable=SC2086
  elif ! copy_private_tests "$ROOT" "$wt" $private_dirs >>"$plog" 2>&1; then
    private_line "SKIPPED (cannot copy the hidden tests)"
  elif [[ ${#install[@]} -gt 0 ]] && ! (cd "$wt" && "${install[@]}") >>"$plog" 2>&1; then
    private_line "SKIPPED (${install[0]} ${install[1]:-} failed, see $plog)"
  else
    for d in $private_dirs; do
      pkg="${d%%/*}"; sub="${d#*/}"
      [[ -d "$wt/$d" ]] || continue
      sum="$(private_package "$ROOT" "$wt" "$pkg" "$sub" "$plog")" || ok=0
      parts+=("$pkg: $sum")
    done
    printf -v joined '%s; ' "${parts[@]}"; joined="${joined%; }"
    if [[ "$ok" == 1 ]]; then
      private_line "PASS (${joined})"
    else
      private_line "FAIL (${joined}) - full log is for the user only, do not pass it to an agent: $plog"
    fi
  fi
  eval "$clean"
  eval "${old_exit:-trap - EXIT}"; eval "${old_int:-trap - INT}"; eval "${old_term:-trap - TERM}"
  eval "${old_hup:-trap - HUP}"
}
# --- --hidden-only: the hidden tests alone, on a PR that is already open. No Job, no agent, no escalation. ---
# The PR's code runs on this machine, so before anything is installed or run: an open PR of this repo (not a fork) on an
# agent/* branch, whose commit is the one on origin, with every changed file in the agent areas (pr_commit_ok).
if [[ -n "$HIDDEN_ONLY" ]]; then
  [[ "$HIDDEN_ONLY" =~ ^([0-9]{1,9}|https://[A-Za-z0-9._/-]+/pull/[0-9]{1,9})$ ]] || fail "invalid PR '$HIDDEN_ONLY' (its number or its URL)"
  [[ "$BASE" =~ ^[A-Za-z0-9._/-]+$ ]] || fail "invalid base branch '$BASE'"
  [[ -z "$BUG" || "$BUG" =~ ^[0-9]{8}-[a-z0-9]+(-[a-z0-9]+)*$ ]] || fail "invalid --bug '$BUG' (<YYYYMMDD>-<slug>)"
  # always looked up by number, in this repo: a URL of another repo then differs from the url gh gives back
  pr_json="$(cd "$ROOT" && gh pr view "${HIDDEN_ONLY##*/}" --json state,isCrossRepository,headRefName,headRefOid,baseRefName,url)" \
    || fail "cannot read PR $HIDDEN_ONLY (gh pr view)"
  pr=()
  while IFS= read -r -d '' f; do pr+=("$f"); done < <(python3 -c '
import json, sys
m = json.load(sys.stdin)
own = {False: "own", True: "fork"}[m["isCrossRepository"]]
for v in (m["state"], own, m["headRefName"], m["headRefOid"], m["baseRefName"], m["url"]):
    if not isinstance(v, str) or "\0" in v:
        sys.exit(1)
    sys.stdout.write(v + "\0")
' <<<"$pr_json" 2>/dev/null) || true
  [[ ${#pr[@]} -eq 6 ]] || fail "gh pr view gave an unexpected answer for PR $HIDDEN_ONLY"
  PR_BRANCH="${pr[2]}"; PR_SHA="${pr[3]}"; PR_URL="${pr[5]}"
  [[ "$PR_URL" =~ ^https://[A-Za-z0-9._/-]+/pull/${HIDDEN_ONLY##*/}$ ]] || fail "gh pr view gave an unexpected answer for PR $HIDDEN_ONLY"
  [[ "$HIDDEN_ONLY" != https://* || "$HIDDEN_ONLY" == "$PR_URL" ]] || fail "$HIDDEN_ONLY is not a PR of this repo"
  [[ "${pr[0]}" == OPEN ]] || fail "PR $PR_URL is not open: hidden tests not run"
  [[ "${pr[1]}" == own ]] || fail "PR $PR_URL comes from a fork: hidden tests not run"
  [[ "$PR_BRANCH" =~ ^agent/([a-z0-9]([a-z0-9-]{0,40}[a-z0-9])?)-[0-9]+$ ]] || fail "PR $PR_URL is not on an agent/<job-id>-<number> branch: hidden tests not run"
  JOB_ID="${BASH_REMATCH[1]}"
  [[ "$PR_SHA" =~ ^[0-9a-f]{40}$ ]] || fail "gh pr view gave no commit for PR $HIDDEN_ONLY"
  [[ "${pr[4]}" == "$BASE" ]] || fail "PR $PR_URL goes into another branch than '$BASE': hidden tests not run (--base <branch>)"
  echo "PR $PR_URL: branch $PR_BRANCH, commit $PR_SHA"
  run_private "$PR_URL" "$PR_SHA" || { HIDDEN=SKIPPED; echo "PRIVATE: SKIPPED (error while running hidden tests)"; }
  # a row of its own: runtime=hidden-only, no tier, no model, no result, so it never counts as a pod run
  python3 "$ROOT/.specify/scripts/runs_csv.py" append --root "$ROOT" job="$JOB_ID" change="$BUG" runtime=hidden-only \
    hidden="$HIDDEN" seconds="$SECONDS" reason="commit $PR_SHA" pr="$PR_URL" >&2 \
    || echo "WARN: this run is not in docs/harness/runs.csv (see above)"
  case "$HIDDEN" in
    PASS) echo "RESULT: HIDDEN-PASS pr=$PR_URL commit=$PR_SHA"; exit 0 ;;
    FAIL) fail "hidden tests failed on commit $PR_SHA pr=$PR_URL" ;;
    *) fail "hidden tests did NOT run on commit $PR_SHA (not a pass) pr=$PR_URL" ;;
  esac
fi

# --- check the input ---
[[ "$JOB_ID" =~ ^[a-z0-9]([a-z0-9-]{0,40}[a-z0-9])?$ ]] || fail "invalid job-id '$JOB_ID' (a-z, 0-9, '-', max 42 chars)"
[[ "$BASE" =~ ^[A-Za-z0-9._/-]+$ ]] || fail "invalid base branch '$BASE'"
[[ -n "${TITLE// }" ]] || fail "missing --title"
case "$MODE" in full) DEADLINE=5400 ;; code-only) DEADLINE=2400 ;; *) fail "invalid --mode '$MODE' (full|code-only)" ;; esac

# --- spec (optional) ---
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
SPEC_ARGS=(); SPEC_LITERALS=()
if [[ -n "$CHANGE" ]]; then
  [[ "$CHANGE" =~ ^[0-9]{3}-[a-z0-9]+(-[a-z0-9]+)*$ ]] || fail "invalid --change '$CHANGE' (NNN-<feature>)"
  [[ -z "$SPEC_TASKS" || "$SPEC_TASKS" =~ ^T[0-9]+(,T[0-9]+)*$ ]] || fail "invalid --tasks '$SPEC_TASKS' (T001,T002)"
  CDIR="$ROOT/specs/changes/$CHANGE"
  [[ -f "$CDIR/spec.md" && -f "$CDIR/tasks.md" ]] || fail "specs/changes/$CHANGE/spec.md or tasks.md not found"
  # plan + tasks must be approved by the user themselves (approval.py approve in their terminal) and unchanged since the approval
  python3 "$ROOT/.specify/scripts/approval.py" verify --change "$CHANGE" --gate plan --root "$ROOT" >&2 \
    || fail "plan not approved or changed since approval: run approval.py verify --change $CHANGE"
  # The task lines and their scenario IDs, read here from the approved tasks.md by spec_parse.py (the rule spec_check.py
  # checks: a hidden or malformed task line, an unknown task or a look-alike scenario ID stops here). The pod gets them as
  # plain values (task-lines.txt, scenarios.txt) and parses no markdown.
  TASK_LINES="$(python3 "$ROOT/.specify/scripts/spec_parse.py" task-lines "$CDIR/tasks.md" --tasks "$SPEC_TASKS")" \
    || fail "specs/changes/$CHANGE/tasks.md: see spec_parse.py above (python3 .specify/scripts/spec_check.py --change $CHANGE)"
  SCENARIOS="$(python3 "$ROOT/.specify/scripts/spec_parse.py" scenarios "$CDIR/tasks.md" --tasks "$SPEC_TASKS")" \
    || fail "specs/changes/$CHANGE/tasks.md: see spec_parse.py above (python3 .specify/scripts/spec_check.py --change $CHANGE)"
  [[ -n "${TASK_LINES// }" ]] || fail "no tasks found in specs/changes/$CHANGE/tasks.md"
  # The tier is part of the plan the user approved (tasks.md is in the hash of gate plan): never overridden from here
  [[ -z "$TIER" ]] || fail "--tier cannot go with --change: the tier is in the approved tasks.md"
  TIER="$(python3 "$ROOT/.specify/scripts/spec_parse.py" tier "$CDIR/tasks.md" --tasks "$SPEC_TASKS")" \
    || fail "specs/changes/$CHANGE/tasks.md: a selected task has no valid tier (see spec_parse.py above)"
  # specs/archive is not needed by the agents; leave out macOS junk files
  COPYFILE_DISABLE=1 tar -C "$ROOT" --exclude '.DS_Store' --exclude 'specs/archive' -czf "$TMP/spec.tgz" specs
  [[ "$(wc -c < "$TMP/spec.tgz")" -lt 900000 ]] || fail "specs/ is too big for a ConfigMap (max ~1 MiB)"
  # scenarios.txt "-" = the selected tasks list no scenario (a ConfigMap value is never empty here)
  SPEC_LITERALS=(--from-literal=change.txt="$CHANGE" --from-literal=tasks.txt="$SPEC_TASKS"
    --from-literal=task-lines.txt="$TASK_LINES" --from-literal=scenarios.txt="${SCENARIOS:--}")
  SPEC_ARGS=(--from-file=spec.tgz="$TMP/spec.tgz" "${SPEC_LITERALS[@]}")
elif [[ -n "$SPEC_TASKS" ]]; then
  fail "--tasks needs --change"
fi

# >>> repro_path (self-contained: .specify/scripts/test_repro_path.py extracts this block and sources it)
# repro_path_ok <path> <test areas regex> <testFile regex>: the reproduction test is a test file (stack.testFile) under
# a public test area, without "..". testFile is joined as a group: a top-level "|" in it (\.test\.ts$|\.spec\.ts$)
# must not escape the area prefix. ERE has no (?:...): a plain group, no caller reads BASH_REMATCH.
repro_path_ok() { [[ "$1" =~ ${2}[A-Za-z0-9._/-]+(${3}) && "$1" != *..* ]]; }
# <<< repro_path
# --- bug (optional): steps f-g of the bug flow, after the user approved the root cause in their terminal ---
BUG_ARGS=()
if [[ -n "$BUG" ]]; then
  [[ "$BUG" =~ ^[0-9]{8}-[a-z0-9]+(-[a-z0-9]+)*$ ]] || fail "invalid --bug '$BUG' (<YYYYMMDD>-<slug>)"
  [[ -z "$CHANGE" && -z "$SPEC_TASKS" ]] || fail "--bug cannot go with --change or --tasks"
  [[ "$MODE" == full ]] || fail "--bug needs --mode full (the reproduction test must fail before the fix)"
  BDIR="$ROOT/bugs/$BUG"
  [[ -f "$BDIR/report.md" && -f "$BDIR/investigation.md" ]] || fail "bugs/$BUG/report.md or investigation.md not found"
  # root cause + report + reproduction test approved by the user (approval.py approve) and unchanged since
  python3 "$ROOT/.specify/scripts/approval.py" verify --bug "$BUG" --root "$ROOT" >&2 \
    || fail "root cause not approved or changed since approval: run approval.py verify --bug $BUG"
  # report.md, read by spec_parse.py: the one "- **Violated scenario:**" line, and in the one "## Reproduction test"
  # section the one "- Path: `<file>`" and "- Name: `<scenario ID> ...`" lines (a second line, a hidden or indented one,
  # or a look-alike scenario ID stops here). The path must also be the one the root-cause gate hashed
  # (approval.py repro-path): the pod runs exactly the reproduction test the user approved.
  # On a failure the reason is what spec_parse.py printed on stderr (kept in $TMP/spec_parse.err), put into the RESULT line.
  bug_field() { python3 "$ROOT/.specify/scripts/spec_parse.py" bug-report "$BDIR/report.md" --field "$1" 2>"$TMP/spec_parse.err"; }
  bug_fail() {
    local why; why="$(paste -sd ';' - < "$TMP/spec_parse.err" 2>/dev/null || true)"
    fail "bugs/$BUG/report.md: cannot read the $1 field: ${why:-spec_parse.py failed without a message}"
  }
  REPRO="$(bug_field repro_path)" || bug_fail repro_path
  REPRO_NAME="$(bug_field repro_name)" || bug_fail repro_name
  SCENARIO="$(bug_field violated_scenario)" || bug_fail violated_scenario
  HASHED="$(python3 "$ROOT/.specify/scripts/approval.py" repro-path --bug "$BUG" --root "$ROOT")" \
    || fail "bugs/$BUG/report.md: approval.py cannot name the reproduction test it hashes (see above)"
  [[ "$REPRO" == "$HASHED" ]] \
    || fail "bugs/$BUG/report.md: Path '$REPRO' is not the reproduction test the root-cause gate hashed ('$HASHED')"
  # public test areas and the test-file pattern: .claude/harness.json
  TEST_RE="$(python3 "$ROOT/.specify/scripts/harness_config.py" get pod.testWritable --regex --root "$ROOT")" \
    || fail "harness.json missing or invalid (see harness_config.py above)"
  TEST_FILE_RE="$(python3 "$ROOT/.specify/scripts/harness_config.py" get testFile --regex --root "$ROOT")" \
    || fail "harness.json missing or invalid (see harness_config.py above)"
  repro_path_ok "$REPRO" "$TEST_RE" "$TEST_FILE_RE" \
    || fail "bugs/$BUG/report.md: reproduction test '$REPRO' is not a test file (${TEST_FILE_RE}) under ${TEST_RE}"
  [[ -f "$ROOT/$REPRO" ]] || fail "reproduction test $REPRO not found"
  [[ -n "$SCENARIO" ]] || fail "bugs/$BUG/report.md: no scenario ID on the 'Violated scenario' line"
  [[ "$REPRO_NAME" =~ ^${SCENARIO}([^0-9]|$) ]] \
    || fail "bugs/$BUG/report.md: reproduction test Name '$REPRO_NAME' must start with the violated scenario $SCENARIO"
  COPYFILE_DISABLE=1 tar -C "$ROOT" --exclude '.DS_Store' -czf "$TMP/bug.tgz" "bugs/$BUG" "$REPRO"
  [[ "$(wc -c < "$TMP/bug.tgz")" -lt 900000 ]] || fail "bugs/$BUG/ is too big for a ConfigMap (max ~1 MiB)"
  BUG_ARGS=(--from-file=bug.tgz="$TMP/bug.tgz" --from-literal=bug.txt="$BUG" --from-literal=repro.txt="$REPRO"
    --from-literal=scenario.txt="$SCENARIO")
fi

if [[ "$TASK_FILE" == "-" && -n "$BUG" ]]; then
  TASK_FILE="$TMP/task.md"
  cat > "$TASK_FILE" <<EOF
## Goal
Fix bug \`${BUG}\` at the approved root cause (see the Bug section below), so that the reproduction test
\`${REPRO}\` (\`${REPRO_NAME}\`) passes.

## Files you may change
- Code: \`backend/src\`, \`frontend/src\`, \`frontend/public\` (where the approved root cause is)
- New tests: \`backend/test/public/\`, \`frontend/test/public/\` (test-writer only, when the review asks)

## Out of scope
- Any file under \`specs/\` and \`bugs/\`.
- The reproduction test \`${REPRO}\`: never change, skip or delete it.
- Anything but the approved fix (no patch in each caller, no wrapper, no new dependency).

## Done when
- The reproduction test \`${REPRO}\` passes.
- \`pnpm ci:local\`, run by the pipeline after each agent, prints CI PASSED. Agents run only the tests of their task.
EOF
elif [[ "$TASK_FILE" == "-" ]]; then
  [[ -n "$CHANGE" ]] || fail "task file '-' needs --change or --bug"
  TASK_FILE="$TMP/task.md"
  cat > "$TASK_FILE" <<EOF
## Goal
Implement ${SPEC_TASKS:+tasks ${SPEC_TASKS} of }change \`${CHANGE}\` exactly as its spec says (see the Spec section below).

## Files you may change
- The paths named in the task lines and in plan.md, inside \`backend/src\`, \`frontend/src\`, \`frontend/public\`
- Tests: \`backend/test/public/\`, \`frontend/test/public/\` (test-writer only, --mode full)

## Out of scope
- Tasks of tasks.md not listed below, and any behaviour the spec does not ask for.
- Any file under \`specs/\`.

## Done when
- Every scenario listed below has a passing test whose name starts with its ID.
- \`pnpm ci:local\`, run by the pipeline after each agent, prints CI PASSED. Agents run only the tests of their task.
EOF
fi
[[ -s "$TASK_FILE" ]] || fail "task file '$TASK_FILE' not found or empty"

# --- model: the label (tier) becomes a model name in harness/tiers.yaml; the pod gets plain values ---
[[ -z "$ESCALATE" ]] || TIER=strong
TIER="${TIER:-strong}"
tiers() { python3 "$ROOT/.specify/scripts/tiers.py" --root "$ROOT" "$@"; }
BACKEND="$(tiers backend)" || fail "harness/tiers.yaml missing or invalid (see tiers.py above)"
[[ "$BACKEND" == subscription ]] \
  || fail "backend '$BACKEND' of harness/tiers.yaml: the agent pod is not connected to the gateway yet (control G-13)"
MODEL="$(tiers model "$TIER")" || fail "harness/tiers.yaml missing or invalid (see tiers.py above)"
ESCALATE_AFTER="$(tiers escalate-after)" || fail "harness/tiers.yaml missing or invalid (see tiers.py above)"
# The ceilings of one agent session; no Job without them
MAX_TURNS="$(tiers max-turns "$TIER")" || fail "harness/tiers.yaml missing or invalid (see tiers.py above)"
MAX_USD="$(tiers max-usd "$TIER")" || fail "harness/tiers.yaml missing or invalid (see tiers.py above)"
# A fast run stops at its escalate_after-th red CI gate; a strong run keeps its two fix rounds
MAX_FIX=2; [[ "$TIER" == strong ]] || MAX_FIX=$((ESCALATE_AFTER - 1))

# The values of the closed network (G-12) come from egress.sh check, just before the Job; a dry run needs no cluster
EGRESS_PROXY="(from egress.sh check)"; EGRESS_CLOSED="$EGRESS_PROXY"; EGRESS_LIST_SHA="$EGRESS_PROXY"; EGRESS_STATE=""
render() {
  sed -e "s|__JOB_ID__|$JOB_ID|g" -e "s|__BASE_BRANCH__|$BASE|g" -e "s|__MODE__|$MODE|g" -e "s|__DEADLINE__|$DEADLINE|g" \
    -e "s|__TIER__|$TIER|g" -e "s|__MODEL__|$MODEL|g" -e "s|__MAX_FIX__|$MAX_FIX|g" \
    -e "s|__MAX_TURNS__|$MAX_TURNS|g" -e "s|__MAX_USD__|$MAX_USD|g" \
    -e "s|__EGRESS_PROXY__|$EGRESS_PROXY|g" -e "s|__EGRESS_CLOSED__|$EGRESS_CLOSED|g" -e "s|__EGRESS_LIST_SHA__|$EGRESS_LIST_SHA|g" \
    "$DIR/job-template.yaml"
}
if [[ "$DRY" == 1 ]]; then
  # spec.tgz (binary) is not printed: only its content is listed
  kubectl create configmap "task-$JOB_ID" --from-file=task.md="$TASK_FILE" --from-literal=title.txt="$TITLE" \
    ${SPEC_LITERALS[@]+"${SPEC_LITERALS[@]}"} \
    ${BUG:+--from-literal=bug.txt="$BUG" --from-literal=repro.txt="$REPRO" --from-literal=scenario.txt="$SCENARIO"} \
    --dry-run=client -o yaml
  if [[ -n "$CHANGE" ]]; then echo "# spec.tgz ($(wc -c < "$TMP/spec.tgz" | tr -d ' ') bytes):"; tar -tzf "$TMP/spec.tgz" | sed 's/^/#   /'; fi
  if [[ -n "$BUG" ]]; then echo "# bug.tgz ($(wc -c < "$TMP/bug.tgz" | tr -d ' ') bytes):"; tar -tzf "$TMP/bug.tgz" | sed 's/^/#   /'; fi
  echo "---"
  render
  echo "RESULT: DRY-RUN job=agent-$JOB_ID base=$BASE mode=$MODE tier=$TIER model=$MODEL${CHANGE:+ change=$CHANGE tasks=${SPEC_TASKS:-all}}${BUG:+ bug=$BUG}"
  exit 0
fi

kubectl cluster-info >/dev/null 2>&1 || fail "kubernetes cluster not reachable (start kind: see k8s/agents/README.md)"
git -C "$ROOT" ls-remote --exit-code --heads origin "$BASE" >/dev/null 2>&1 || fail "branch '$BASE' does not exist on origin (push it first)"
if git -C "$ROOT" rev-parse --verify -q "$BASE" >/dev/null && git -C "$ROOT" rev-parse --verify -q "origin/$BASE" >/dev/null; then
  ahead="$(git -C "$ROOT" rev-list --count "origin/$BASE..$BASE")"
  [[ "$ahead" == 0 ]] || echo "WARN: local '$BASE' is $ahead commit(s) ahead of origin; the pod clones origin/$BASE"
fi

# --- the pod's network (G-12): no proxy, no NetworkPolicy, or not those of this repo -> no Job ---
EGRESS="$ROOT/k8s/egress/egress.sh"
egress_out="$(bash "$EGRESS" check)" || fail "network: the agent pod would not be closed off (see the egress: line above, k8s/egress/README.md)"
egress_value() {
  local v; v="$(sed -n "s/^$1=//p" <<<"$egress_out")"
  [[ "$v" =~ ^$2$ ]] || fail "network: egress.sh check gave no valid $1"
  printf '%s' "$v"
}
EGRESS_PROXY="$(egress_value EGRESS_PROXY 'http://[0-9.]+:[0-9]+')" || { echo "$EGRESS_PROXY"; exit 1; }
EGRESS_CLOSED="$(egress_value EGRESS_CLOSED '[0-9.]+:[0-9]+( [0-9.]+:[0-9]+)*')" || { echo "$EGRESS_CLOSED"; exit 1; }
EGRESS_LIST_SHA="$(egress_value EGRESS_LIST_SHA '[0-9a-f]{64}')" || { echo "$EGRESS_LIST_SHA"; exit 1; }
EGRESS_STATE="$(egress_value EGRESS_STATE '[0-9a-f-]+:[0-9]+(,[0-9a-f-]+:[0-9]+)*')" || { echo "$EGRESS_STATE"; exit 1; }

# --- create / update the script + task ConfigMaps, then the Job ---
kubectl create configmap agent-script --from-file=run.sh="$DIR/run.sh" --from-file=preflight.mjs="$ROOT/k8s/egress/preflight.mjs" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl delete job "agent-$JOB_ID" --ignore-not-found --wait=true >/dev/null
kubectl delete configmap "task-$JOB_ID" --ignore-not-found >/dev/null
kubectl create configmap "task-$JOB_ID" --from-file=task.md="$TASK_FILE" --from-literal=title.txt="$TITLE" \
  ${SPEC_ARGS[@]+"${SPEC_ARGS[@]}"} ${BUG_ARGS[@]+"${BUG_ARGS[@]}"} >/dev/null
render | kubectl apply -f - >/dev/null
echo "Dispatched job agent-$JOB_ID (base: $BASE, mode: $MODE, tier: $TIER, model: $MODEL${CHANGE:+, change: $CHANGE, tasks: ${SPEC_TASKS:-all}}${BUG:+, bug: $BUG})"

# --- old logs (G-16): job logs and hidden-test logs of this machine; what goes and what never does: clean-logs.py ---
LOG_KEEP_DAYS=30
old_logs=(job "$DIR/logs")
hidden_dir="$(hidden_log_dir)" && old_logs+=(hidden "$hidden_dir")
python3 "$DIR/clean-logs.py" "$LOG_KEEP_DAYS" "${old_logs[@]}" || echo "WARN: old logs not deleted (see above)"

if [[ "$WAIT" != 1 ]]; then
  echo "The pod has no GitHub write token: when the job is done, open its PR from this machine with"
  echo "  bash k8s/agents/collect.sh $JOB_ID --base $BASE"
  echo "First check that kindnet did not restart meanwhile (the network of the pod is open while it does). This must print $EGRESS_STATE :"
  echo "  bash k8s/egress/egress.sh state"
  echo "RESULT: DISPATCHED job=agent-$JOB_ID"
  exit 0
fi

# --- follow the log ---
mkdir -p "$DIR/logs"
LOG="$DIR/logs/$JOB_ID-$(date +%Y-%m-%dT%H-%M-%S).log"
pod=""; phase=""
for _ in $(seq 1 300); do   # wait at most 10 minutes for the pod to run (image pull)
  pod="$(kubectl get pods -l job-name="agent-$JOB_ID" -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
  phase="$(kubectl get pod "$pod" -o jsonpath='{.status.phase}' 2>/dev/null || true)"
  [[ "$phase" == Running || "$phase" == Succeeded || "$phase" == Failed ]] && break
  sleep 2
done
[[ -n "$pod" ]] || fail "pod for agent-$JOB_ID never started"
echo "Following pod $pod -> ${LOG#$ROOT/}"
{ echo "# job=agent-$JOB_ID pod=$pod base=$BASE"; kubectl logs -f "pod/$pod" 2>&1 || true; } > "$LOG"

line="$({ grep -E '^==> RESULT: ' "$LOG" || true; } | tail -n 1 | sed 's/^==> //')"
if [[ -z "$line" ]]; then
  status="$(kubectl get job "agent-$JOB_ID" -o jsonpath='{.status.conditions[*].reason}' 2>/dev/null || true)"
  line="RESULT: FAILED reason=pod ended without a result line (job status: ${status:-unknown}); see ${LOG#$ROOT/}"
fi
# --- numbers of the run and the escalation fast -> strong ---
# The last METRICS line is the one run.sh prints on exit; every value is matched whole, anything else reads as unknown
metrics="$(grep -E '^==> METRICS ' "$LOG" | tail -n 1 || true)"
GATE_RED=""; MUTATION=""; LIMIT_HITS=""; TOKENS_IN=""; TOKENS_OUT=""; COST=""; MODEL_USED=""; MODEL_MATCH=""
[[ "$metrics" =~ \ gate_red=([0-9]{1,3})(\ |$) ]] && GATE_RED="${BASH_REMATCH[1]}"
[[ "$metrics" =~ \ mutation=(ok|low|none)(\ |$) ]] && MUTATION="${BASH_REMATCH[1]}"
[[ "$metrics" =~ \ limit_hits=([0-9]{1,3})(\ |$) ]] && LIMIT_HITS="${BASH_REMATCH[1]}"
[[ "$metrics" =~ \ tokens_in=([0-9]{1,12})(\ |$) ]] && TOKENS_IN="${BASH_REMATCH[1]}"
[[ "$metrics" =~ \ tokens_out=([0-9]{1,12})(\ |$) ]] && TOKENS_OUT="${BASH_REMATCH[1]}"
[[ "$metrics" =~ \ cost_usd=([0-9]{1,6}\.[0-9]{4})(\ |$) ]] && COST="${BASH_REMATCH[1]}"
[[ "$metrics" =~ \ model_used=([A-Za-z0-9._:+-]{1,200})(\ |$) ]] && MODEL_USED="${BASH_REMATCH[1]}"
[[ "$metrics" =~ \ model_match=(yes|no|unknown)(\ |$) ]] && MODEL_MATCH="${BASH_REMATCH[1]}"
[[ "$MODEL_MATCH" != no ]] || echo "WARN: a session did not run on the model asked for: $MODEL asked, ${MODEL_USED:-unknown} used (see the WARN lines of the log)"
# Never a reason to run again with strong by itself: a session that runs in circles would do it again, with higher ceilings
[[ "${LIMIT_HITS:-0}" == 0 ]] || echo "WARN: $LIMIT_HITS agent session(s) stopped at a ceiling of harness/tiers.yaml ($MAX_TURNS turns, $MAX_USD USD); see the WARN lines of the log"
# The pod's own result, before collect.sh: a PR that could not be opened is not a failure of the pod (columns pod_result, pr_result)
POD_RESULT=FAILED; [[ "$line" != "RESULT: SUCCESS"* ]] || POD_RESULT=SUCCESS
PR_RESULT=none
# --- the pod's network during the job (G-12) ---
# kindnet enforces the NetworkPolicies and lets everything through while it restarts, between two checks of the pod too.
# Another uid or restart count than before the job, or none to read: the job does not count, whatever the pod says. The
# branch stays in the log (no PR), and the reason never matches the escalation below: a stronger model does not help.
ip="$(kubectl get pod "$pod" -o jsonpath='{.status.podIP}' 2>/dev/null || true)"
if [[ "$ip" =~ ^[0-9]+(\.[0-9]+){3}$ ]] && denied="$(bash "$EGRESS" denied "$((SECONDS + 5))s" "$ip")"; then
  echo "Refused by the egress proxy (times, host, reason):"; sed 's/^/  /' <<<"$denied"
else
  echo "WARN: cannot tell what the egress proxy refused to this pod"
fi
state_now="$(bash "$EGRESS" state)" || state_now=""
net=""
if [[ "$state_now" != "$EGRESS_STATE" ]]; then
  net="network: kindnet restarted during the job or cannot be read, so the pod's network may have been open"
elif [[ "$line" == "RESULT: FAILED reason=network:"* ]]; then
  net="$(sed -E 's/^RESULT: FAILED reason=//; s/ artifact=ready$//' <<<"$line")"
fi
if [[ -n "$net" ]]; then
  echo "Pod: $line"
  [[ "$line" != *" artifact=ready"* ]] || echo "No PR for this run. To look at its branch anyway: bash k8s/agents/collect.sh $JOB_ID --log ${LOG#$ROOT/} --base $BASE"
  line="RESULT: FAILED reason=$net"
fi
# record_run <hidden: PASS|FAIL|SKIPPED|""> <escalated> <reason>: one row of docs/harness/runs.csv; a failure only warns
record_run() {
  local result="${line#RESULT: }"
  [[ "$line" != *" pr="* ]] || PR_RESULT=opened
  python3 "$ROOT/.specify/scripts/runs_csv.py" append --root "$ROOT" job="$JOB_ID" change="${CHANGE:-$BUG}" \
    task="${SPEC_TASKS:-${CHANGE:+all}}" runtime=claude tier="$TIER" model="$MODEL" gate_red="$GATE_RED" \
    mutation="$MUTATION" hidden="$1" seconds="$SECONDS" result="${result%% *}" escalated="$2" reason="$3" \
    pr="$(sed -nE 's/.*[[:space:]]pr=([^[:space:]]+).*/\1/p' <<<"$line")" \
    tokens_in="$TOKENS_IN" tokens_out="$TOKENS_OUT" cost_usd="$COST" pod_result="$POD_RESULT" pr_result="$PR_RESULT" \
    model_used="$MODEL_USED" >&2 \
    || echo "WARN: this run is not in docs/harness/runs.csv (see above)"
}
# escalate <hidden> <reason>: records the fast run, then runs the same dispatch once more with strong; its RESULT is the last line
escalate() {
  record_run "$1" "to strong" "$2"
  echo "ESCALATE: $JOB_ID runs again with strong: $2"
  rc=0; bash "$DIR/dispatch.sh" "${ORIG_ARGS[@]}" --escalate "$2" || rc=$?
  exit "$rc"
}
if [[ "$TIER" == fast && -z "$ESCALATE" && "$line" == "RESULT: FAILED"* ]]; then
  # No PR for the fast branch in these two cases: the strong run starts again from the base branch
  if [[ "$line" == *"local CI still failing"* && "${GATE_RED:-0}" -ge "$ESCALATE_AFTER" ]]; then
    escalate "" "CI gate red $GATE_RED times"
  elif [[ "$line" == *"review not approved"* && "$MUTATION" == low ]]; then
    escalate "" "mutation score below the minimum"
  fi
fi
# --- PR: the pod has no GitHub write token; it printed the branch as an artifact, collect.sh pushes and opens the PR ---
# The final RESULT line is collect.sh's ("... pr=<url>"), so the hidden tests below run on that PR as before.
if [[ "$line" == *" artifact=ready"* ]]; then
  echo "Pod: $line"
  echo "Collecting the artifact: bash k8s/agents/collect.sh $JOB_ID --log ${LOG#$ROOT/} --base $BASE"
  PR_RESULT=failed   # until a line with pr= says otherwise (record_run)
  cout="$(HIDDEN_RUN_FOLLOWS="$PRIVATE" bash "$DIR/collect.sh" "$JOB_ID" --log "$LOG" --base "$BASE" 2>&1)" || true
  echo "$cout" | grep -vE '^RESULT: ' || true
  cline="$({ grep -E '^RESULT: ' <<<"$cout" || true; } | tail -n 1)"
  line="${cline:-RESULT: FAILED reason=collect.sh printed no result (pod: ${line#RESULT: })}"
fi
# --- hidden tests on that PR (run_private, above) ---
# Runs whenever there is a PR, a draft PR too (FAILED because the review did not pass): the user needs to know whether the code is right to decide
PR_IN_LINE="$(sed -nE 's/.*[[:space:]]pr=([^[:space:]]+).*/\1/p' <<<"$line")"
if [[ -n "$PR_IN_LINE" && "$PRIVATE" == 1 ]]; then
  # in this shell (no pipe, no $(...)): it sets HIDDEN, and its own traps and exits keep working
  run_private "$PR_IN_LINE" || { HIDDEN=SKIPPED; echo "PRIVATE: SKIPPED (error while running hidden tests)"; }
fi
if [[ "$TIER" == fast && -z "$ESCALATE" && "$HIDDEN" == FAIL && "$line" == "RESULT: SUCCESS"* ]]; then
  echo "Close $PR_IN_LINE: the strong run opens its own PR"
  escalate "$HIDDEN" "hidden tests failed while the public tests passed"
fi
reason=""; [[ "$line" != *" reason="* ]] || reason="$(sed -E 's/.* reason=//; s/ pr=[^ ]+$//' <<<"$line")"
record_run "$HIDDEN" "${ESCALATE:+from fast}" "${ESCALATE:+$ESCALATE${reason:+; }}$reason"

echo "$line"
[[ "$line" == "RESULT: SUCCESS"* ]]
