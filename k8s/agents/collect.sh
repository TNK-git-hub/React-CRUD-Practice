#!/usr/bin/env bash
# Opens the PR for ONE agent Job, on the user's machine: the pod has no GitHub write token (see run.sh, step EXPORT).
#
# Usage (from the repo root):
#   bash k8s/agents/collect.sh <job-id> [--log <file>] [--base <branch>] [--dry-run]
#
#   <job-id>   as for dispatch.sh. Without --log: the log is read with `kubectl logs job/agent-<job-id>`.
#   --log      a saved log (dispatch.sh passes the file in logs/).
#   --base     the base branch dispatched to (default: the "Base branch" line of CLAUDE.md); meta.json must match one of the two.
#   --dry-run  does every step except push and gh pr create, and prints the commands it would run.
#
# The LAST marker of the job-id decides (markers of other jobs are ignored): a BEGIN..END block, or "ARTIFACT NONE" -> FAILED, no PR.
# base64 -d; tar holds only branch.bundle, meta.json, pr-body.md; checks meta; fetches the bundle; every changed file must be in the
# agent areas (AGENT_AREAS); git push origin <branch> (never forced); gh pr create (--draft).
# Can be run again when the push or gh failed: a branch already on origin at exactly the artifact's commit is not pushed
# again (another commit there -> FAILED), and an open PR for that branch, base and commit is returned as it is.
# The artifact content is made by the pod (an agent): used as data only. No eval, no file in it is run; branch, title,
# base are checked with strict regexes before they go into a command (always as separate arguments, never through a shell).
# Last line: "RESULT: SUCCESS pr=<url>" | "RESULT: FAILED reason=<reason>[ pr=<url>]" (the old format of dispatch.sh)
#            | "RESULT: DRY-RUN ..." with --dry-run.
set -euo pipefail

usage() { sed -n '2,21p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
fail() { echo "RESULT: FAILED reason=$*"; exit 1; }

[[ $# -ge 1 ]] || usage
JOB_ID="$1"; shift
LOG=""; BASE=""; DRY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --log) LOG="${2:-}"; shift 2 ;;
    --base) BASE="${2:-}"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    *) usage ;;
  esac
done
[[ "$JOB_ID" =~ ^[a-z0-9]([a-z0-9-]{0,40}[a-z0-9])?$ ]] || fail "invalid job-id '$JOB_ID'"
[[ -z "$BASE" || "$BASE" =~ ^[A-Za-z0-9._/-]+$ ]] || fail "invalid --base '$BASE'"

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
CLAUDE_BASE="$(sed -nE 's/^- Base branch: `([^`]+)`.*/\1/p' "$ROOT/CLAUDE.md" 2>/dev/null | head -n 1 || true)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT

# --- log ---
if [[ -z "$LOG" ]]; then
  LOG="$TMP/pod.log"
  kubectl logs "job/agent-$JOB_ID" > "$LOG" 2>/dev/null || fail "kubectl logs job/agent-$JOB_ID failed (job gone? pass --log)"
fi
[[ -f "$LOG" ]] || fail "log file '$LOG' not found"

# --- the LAST marker of this job id wins: a complete BEGIN..END block, or "ARTIFACT NONE" (markers of other ids are
# ignored). The pod prints its own marker on exit, after everything else, so an ARTIFACT block printed earlier by
# test output or agent code is never the last one.
marker="$(awk -v id="$JOB_ID" -v out="$TMP/artifact.b64" '
  $0 == "==> ARTIFACT BEGIN " id { inb = 1; buf = ""; next }
  $0 == "==> ARTIFACT END " id   { if (inb) { last = buf; state = "BLOCK" } inb = 0; next }
  $0 == "==> ARTIFACT NONE " id  { inb = 0; state = "NONE"; next }
  inb                            { buf = buf $0 "\n" }
  END                            { if (state == "BLOCK") printf "%s", last > out; print (state == "" ? "MISSING" : state) }
' "$LOG")"
case "$marker" in
  BLOCK) ;;
  NONE) fail "the pod reported ARTIFACT NONE for job $JOB_ID (no commit, or its export failed): no PR" ;;
  *) fail "no ARTIFACT marker for job $JOB_ID in the log (the log is cut, or the pod did not get to its exit)" ;;
esac
[[ -s "$TMP/artifact.b64" ]] || fail "the ARTIFACT block of job $JOB_ID is empty"
(( $(wc -c < "$TMP/artifact.b64") <= 6 * 1024 * 1024 )) || fail "ARTIFACT block too large"
grep -qvE '^[A-Za-z0-9+/=]*$' "$TMP/artifact.b64" && fail "artifact is not valid base64 (unexpected characters)"
base64 --decode < "$TMP/artifact.b64" > "$TMP/artifact.tgz" 2>/dev/null || fail "artifact is not valid base64"

# --- tar: exactly three regular files, no paths ---
listing="$(tar -tvzf "$TMP/artifact.tgz" 2>/dev/null)" || fail "artifact is not a valid tar.gz"
names="$(tar -tzf "$TMP/artifact.tgz" | sort | paste -sd' ' -)"
[[ "$names" == "branch.bundle meta.json pr-body.md" ]] || fail "artifact must hold exactly branch.bundle, meta.json, pr-body.md (got: $names)"
grep -qv '^-' <<<"$listing" && fail "artifact holds something other than regular files"
mkdir -p "$TMP/a"
tar -xzf "$TMP/artifact.tgz" -C "$TMP/a" branch.bundle meta.json pr-body.md
(( $(wc -c < "$TMP/a/pr-body.md") <= 65536 )) || fail "pr-body.md is larger than 64 KiB"

# --- meta.json: read as data (NUL-separated fields), then strict checks ---
fields=()
while IFS= read -r -d '' f; do fields+=("$f"); done < <(python3 -c '
import json, sys
m = json.load(open(sys.argv[1], encoding="utf-8"))
if not isinstance(m, dict):
    sys.exit(1)
keys = ("job_id", "branch", "base_branch", "base_sha", "title", "draft", "result_reason", "bug")
for k in keys:
    v = m.get(k)
    if k == "draft":
        if not isinstance(v, bool):
            sys.exit(1)
        v = "true" if v else "false"
    elif not isinstance(v, str) or "\0" in v:
        sys.exit(1)
    sys.stdout.write(v + "\0")
' "$TMP/a/meta.json" 2>/dev/null) || true
[[ ${#fields[@]} -eq 8 ]] || fail "meta.json is not valid (needs job_id, branch, base_branch, base_sha, title, draft, result_reason, bug)"
M_JOB="${fields[0]}"; M_BRANCH="${fields[1]}"; M_BASE="${fields[2]}"; M_SHA="${fields[3]}"
M_TITLE="${fields[4]}"; M_DRAFT="${fields[5]}"; M_REASON="${fields[6]}"; M_BUG="${fields[7]}"
[[ -z "$M_BUG" || "$M_BUG" =~ ^[0-9]{8}-[a-z0-9]+(-[a-z0-9]+)*$ ]] || fail "meta.json bug '$M_BUG' is not a bug id"
[[ "$M_JOB" == "$JOB_ID" ]] || fail "meta.json job_id '$M_JOB' is not $JOB_ID"
[[ "$M_BRANCH" =~ ^agent/${JOB_ID}-[0-9]+$ ]] || fail "meta.json branch '$M_BRANCH' does not match agent/${JOB_ID}-<number>"
[[ "$M_BASE" =~ ^[A-Za-z0-9._/-]+$ && ( "$M_BASE" == "$CLAUDE_BASE" || ( -n "$BASE" && "$M_BASE" == "$BASE" ) ) ]] \
  || fail "meta.json base_branch '$M_BASE' is neither the Base branch of CLAUDE.md ('$CLAUDE_BASE') nor --base ('$BASE')"
[[ "$M_SHA" =~ ^[0-9a-f]{40}$ ]] || fail "meta.json base_sha is not a commit id"
[[ "$M_TITLE" =~ ^[A-Za-z0-9][A-Za-z0-9\ ._,:\;\(\)/#+\'\"\&-]{0,199}$ ]] || fail "meta.json title has characters outside the allowed set or is too long"
M_REASON="$(printf '%s' "$M_REASON" | tr -d '\000-\037' | cut -c1-500)"

# --- bundle into the local repo ---
git -C "$ROOT" fetch -q origin "$M_BASE" || fail "git fetch origin $M_BASE failed"
git -C "$ROOT" cat-file -e "${M_SHA}^{commit}" 2>/dev/null || fail "base_sha ${M_SHA:0:12} is not in origin/$M_BASE (fetch it first)"
# The agent areas the POD used: .claude/harness.json at base_sha (what it cloned), not this working tree, which may
# have other (uncommitted or newer) areas. Not readable or invalid there -> FAILED, nothing is pushed.
cfg_at_base="$(git -C "$ROOT" show "${M_SHA}:.claude/harness.json" 2>/dev/null)" \
  || fail "cannot read .claude/harness.json at base_sha ${M_SHA:0:12}: the agent areas the pod used are unknown"
AGENT_AREAS="$(python3 "$ROOT/.specify/scripts/harness_config.py" get pod.agentAreas --regex --config - <<<"$cfg_at_base")" \
  || fail ".claude/harness.json at base_sha ${M_SHA:0:12} is invalid (see harness_config.py above)"
git -C "$ROOT" bundle verify "$TMP/a/branch.bundle" >/dev/null 2>&1 || fail "branch.bundle does not verify against the local repo"
# Every check below runs on a scratch ref of this process, removed on exit: a branch that fails one is never kept
REF="refs/collect/$M_BRANCH.$$"
trap 'git -C "$ROOT" update-ref -d "$REF" >/dev/null 2>&1 || true; rm -rf "$TMP"' EXIT
git -C "$ROOT" fetch -q "$TMP/a/branch.bundle" "HEAD:$REF" || fail "git fetch from branch.bundle failed"
HEAD_SHA="$(git -C "$ROOT" rev-parse "$REF")"
git -C "$ROOT" merge-base --is-ancestor "$M_SHA" "$REF" || fail "the bundle's branch does not start from base_sha"
commits="$(git -C "$ROOT" rev-list --count "${M_SHA}..${REF}")"

# --- re-check on the host: every changed path (deleted and renamed ones too: --no-renames lists both sides) must be in
# an area the pod lets its agents write: pod.agentAreas of .claude/harness.json AT base_sha (read above; the same areas
# as the gates of run.sh in the pod)
[[ -n "$M_BUG" ]] && AGENT_AREAS="${AGENT_AREAS%)/}|bugs/${M_BUG})/"   # bug mode: the record of THIS bug only
outside="$(git -C "$ROOT" diff --no-renames --name-only "${M_SHA}...${REF}" | grep -Ev "$AGENT_AREAS" || true)"
[[ -z "$outside" ]] || fail "branch touches files outside the agent areas: $(paste -sd' ' - <<<"$outside")"

# --- an earlier run may have stopped after the push (or before it): go on only when the branch is EXACTLY this commit ---
remote="$(git -C "$ROOT" ls-remote origin "refs/heads/$M_BRANCH")" || fail "cannot read the branches of origin"
REMOTE_SHA="$(awk -v ref="refs/heads/$M_BRANCH" '$2 == ref { print $1 }' <<<"$remote")"
[[ -z "$REMOTE_SHA" || "$REMOTE_SHA" == "$HEAD_SHA" ]] \
  || fail "branch $M_BRANCH already exists on origin at another commit (${REMOTE_SHA:0:12}, the artifact is ${HEAD_SHA:0:12}): not forcing; delete it or dispatch again"
LOCAL_SHA="$(git -C "$ROOT" rev-parse --verify -q "refs/heads/$M_BRANCH" || true)"
[[ -z "$LOCAL_SHA" || "$LOCAL_SHA" == "$HEAD_SHA" ]] \
  || fail "local branch $M_BRANCH already exists at another commit (${LOCAL_SHA:0:12}, the artifact is ${HEAD_SHA:0:12})"
echo "Branch $M_BRANCH: $commits commit(s) on $M_BASE @ ${M_SHA:0:8}, draft=$M_DRAFT"
git -C "$ROOT" --no-pager log --oneline "${M_SHA}..${REF}"

DRAFT=(); [[ "$M_DRAFT" == true ]] && DRAFT=(--draft)
if [[ "$DRY" == 1 ]]; then
  if [[ -n "$REMOTE_SHA" ]]; then
    echo "DRY-RUN: no push: $M_BRANCH is already on origin at this commit; an open PR for it would be used as it is"
  else
    echo "DRY-RUN: git push origin refs/heads/$M_BRANCH:refs/heads/$M_BRANCH   (after fetching the bundle into refs/heads/$M_BRANCH)"
  fi
  echo "DRY-RUN: gh pr create --base $M_BASE --head $M_BRANCH ${DRAFT[*]:-} --title \"$M_TITLE\" --body-file <pr-body.md>"
  echo "RESULT: DRY-RUN job=$JOB_ID branch=$M_BRANCH commits=$commits draft=$M_DRAFT"
  exit 0
fi

# how to finish the job later: from a saved log, because the Job and its log are deleted 10 minutes after it ends
rerun_hint() {
  local log="$LOG"
  if [[ "$log" == "$TMP"/* ]]; then   # read with kubectl: this copy is deleted on exit
    log="$ROOT/k8s/agents/logs/$JOB_ID-collect-$(date +%Y-%m-%dT%H-%M-%S).log"
    mkdir -p "$ROOT/k8s/agents/logs" && cp "$LOG" "$log" || { echo "WARN: the log could not be saved to $log"; return 0; }
  elif [[ "$log" != /* ]]; then
    log="$PWD/$log"
  fi
  echo "To open the PR later, run this again; it repeats every check and does not push a second time:"
  printf '  bash k8s/agents/collect.sh %s --log %q --base %s\n' "$JOB_ID" "$log" "$M_BASE"
  echo "The hidden tests have NOT run on this branch, and collect.sh does not run them: once the PR is open it prints the command that does."
}

[[ -n "$LOCAL_SHA" ]] || git -C "$ROOT" update-ref "refs/heads/$M_BRANCH" "$HEAD_SHA" "" || fail "cannot create the local branch $M_BRANCH"
PR_URL=""
if [[ -n "$REMOTE_SHA" ]]; then
  echo "Branch $M_BRANCH is already on origin at this commit: no push"
  # open PRs of this repo (not of a fork) for this branch, this base and this commit
  prs="$(cd "$ROOT" && gh pr list --head "$M_BRANCH" --base "$M_BASE" --state open --json url,headRefOid,isCrossRepository)" \
    || { rerun_hint; fail "gh pr list failed (branch $M_BRANCH is pushed)"; }
  PR_URL="$(python3 -c '
import json, re, sys
for pr in json.load(sys.stdin):
    if pr["headRefOid"] == sys.argv[1] and pr["isCrossRepository"] is False and re.fullmatch(r"https://[^\s]+/pull/[0-9]+", pr["url"]):
        print(pr["url"])
        break
' "$HEAD_SHA" <<<"$prs")" || { rerun_hint; fail "gh pr list gave an unexpected answer (branch $M_BRANCH is pushed)"; }
  [[ -z "$PR_URL" ]] || echo "An open PR already exists for it: $PR_URL"
else
  git -C "$ROOT" push origin "refs/heads/$M_BRANCH:refs/heads/$M_BRANCH" || { rerun_hint; fail "git push origin $M_BRANCH failed"; }
fi
if [[ -z "$PR_URL" ]]; then
  PR_URL="$(cd "$ROOT" && gh pr create --base "$M_BASE" --head "$M_BRANCH" ${DRAFT[@]+"${DRAFT[@]}"} \
    --title "$M_TITLE" --body-file "$TMP/a/pr-body.md")" || { rerun_hint; fail "gh pr create failed (branch $M_BRANCH is pushed)"; }
  PR_URL="$(tail -n 1 <<<"$PR_URL")"
fi
# dispatch.sh sets HIDDEN_RUN_FOLLOWS=1 when it runs the hidden tests on this PR next
if [[ "${HIDDEN_RUN_FOLLOWS:-0}" != 1 ]]; then
  echo "NOTE: the hidden tests have NOT run on $PR_URL: do not read the result below as passing them. To run them:"
  only="bash k8s/agents/dispatch.sh --hidden-only $PR_URL"
  [[ "$M_BASE" == "$CLAUDE_BASE" ]] || only+=" --base $M_BASE"
  echo "  $only${M_BUG:+ --bug $M_BUG}"
fi
if [[ "$M_DRAFT" == true ]]; then
  echo "RESULT: FAILED reason=${M_REASON:-pipeline failed} pr=${PR_URL}"
  exit 1
fi
echo "RESULT: SUCCESS pr=${PR_URL}"
