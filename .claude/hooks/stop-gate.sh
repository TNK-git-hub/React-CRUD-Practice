#!/usr/bin/env bash
input=$(cat)

# RED step in the pod (k8s/agents/run.sh): new tests must fail by design; the script checks its own gate
if [ "${SKIP_STOP_GATE:-}" = "1" ]; then
  exit 0
fi

# Already blocked once: let it stop, to avoid an endless loop
if echo "$input" | grep -q '"stop_hook_active": *true'; then
  exit 0
fi

cd "$CLAUDE_PROJECT_DIR" || exit 0

# The stack profile of .claude/harness.json says what "the app exists" means (stack.appMarker) and how to run the
# tests (stack.commands.test). Read with harness_config.py; python3 missing or harness.json invalid -> block
# (fail-closed), the second stop goes through (stop_hook_active above).
PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then
  echo "[stop-gate] python3 not found: cannot read the stack profile of .claude/harness.json (install Python 3)." >&2
  exit 2
fi
hc() { "$PY" .specify/scripts/harness_config.py "$@"; }
if ! marker="$(hc get stack.appMarker 2>&1)" || ! test_argv="$(hc argv test 2>&1)"; then
  echo "[stop-gate] .claude/harness.json missing or invalid, cannot run the tests: ${marker:-} ${test_argv:-}" >&2
  exit 2
fi
TEST_CMD=()
while IFS= read -r a; do TEST_CMD+=("$a"); done <<<"$test_argv"
TEST_LABEL="${TEST_CMD[*]}"

# Agent pod (k8s/agents/run.sh): ci_gate runs the full `ci:local` right after this session, so the tests are not run
# here as well. Both conditions must hold: run.sh puts HARNESS_CI_GATE=run.sh on the `claude` command only (an agent
# cannot change the environment of the claude process that runs this hook), and /task/task.md is the read-only task
# mount of the pod (an agent on a developer machine cannot create it). Checked after the config (fail-closed above).
POD_TASK_FILE=/task/task.md
if [ "${HARNESS_CI_GATE:-}" = "run.sh" ] && [ -f "$POD_TASK_FILE" ]; then
  echo "[stop-gate] run.sh runs the full gate (ci:local) after this session: skipping $TEST_LABEL here." >&2
  exit 0
fi

# Harness skeleton without an app yet (no stack.appMarker, e.g. package.json): nothing to test
[ -f "$marker" ] || exit 0

# No file changed: no need to run the tests
if git diff --quiet && git diff --cached --quiet && [ -z "$(git ls-files --others --exclude-standard)" ]; then
  exit 0
fi

# Bug flow (skill bug-fix-flow): while a bug record with uncommitted changes is complete but its root-cause gate is
# missing or changed, the session is waiting for the user (the reproduction test is red by design), so do not push
# it to "fix" the test. "Waiting" is derived from approval.py only (no marker file). Only folders named like a bug id
# count (<YYYYMMDD>-<slug>), so another folder under bugs/ cannot switch the gate off; bugs/.gitkeep is ignored.
# What `approval.py verify --bug <id>` returns decides, fail-closed:
#   0 (approved) or 2 (incomplete record: missing file / heading, broken approval.json, error approval.py caught)
#     -> run the tests.
#   1 -> pending (skip the tests) ONLY when the first line of its stdout is exactly the pending line of THIS bug id
#     (fixed-string equality, no pattern built from the id). Python also exits 1 when approval.py crashes before
#     main() (syntax error, failed import), so exit 1 alone never switches the gate off.
#   1 with any other first line, or any other code -> approval.py crashed: block and say so.
if [ -f .specify/scripts/approval.py ]; then
  bug_ids=$(git status --porcelain --untracked-files=all -- bugs/ \
    | sed -E 's/^.{3}//; s/.* -> //; s/^"//' \
    | sed -nE 's#^bugs/([0-9]{8}-[a-z0-9]+(-[a-z0-9]+)*)/.*#\1#p' | sort -u)
  for id in $bug_ids; do
    if ! err_file=$(mktemp "${TMPDIR:-/tmp}/stop-gate.XXXXXX"); then
      echo "[stop-gate] cannot create a temporary file to run approval.py verify --bug $id: cannot tell whether the bug waits for the root-cause approval." >&2
      exit 2
    fi
    # Removed even when the hook is killed (the rm below covers the normal path and the next id of the loop). The
    # trap runs no exit of its own, so the hook still exits with the 0 / 2 given to `exit`.
    trap 'rm -f "$err_file"' EXIT
    out=$("$PY" .specify/scripts/approval.py verify --bug "$id" --root "$CLAUDE_PROJECT_DIR" 2>"$err_file")
    rc=$?
    err=$(tail -n 20 "$err_file")
    rm -f "$err_file"
    first=${out%%$'\n'*}
    if [ "$rc" -eq 0 ] || [ "$rc" -eq 2 ]; then
      continue
    fi
    if [ "$rc" -eq 1 ]; then
      if [ "$first" = "FAIL bugs/$id: gate root-cause is not approved" ] \
        || [ "$first" = "FAIL bugs/$id: gate root-cause changed since approval" ]; then
        echo "[stop-gate] bug $id is waiting for the user to approve the root cause (the record is complete, approval.py verify --bug $id does not match yet): skipping $TEST_LABEL." >&2
        exit 0
      fi
    fi
    printf '%s\n' "[stop-gate] approval.py verify --bug $id crashed (exit $rc, its first line is not the pending line of this bug): cannot tell whether the bug waits for the root-cause approval, so the stop is blocked. Report this to the user; do NOT edit, weaken, skip or delete tests. First line: ${first:-(none)}. Stderr (last 20 lines):" >&2
    [ -n "$err" ] && printf '%s\n' "$err" >&2
    exit 2
  done
fi

if ! output=$("${TEST_CMD[@]}" 2>&1); then
  echo "$TEST_LABEL is failing. If you are waiting for the user to decide (e.g. after 3 failed fix attempts), say so and stop. Do NOT edit, weaken, skip or delete tests to make them pass. Output:" >&2
  echo "$output" | tail -40 >&2
  exit 2
fi
exit 0
