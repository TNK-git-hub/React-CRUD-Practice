#!/usr/bin/env bash
# Rehearsal of the gateway's governance checks against a running gateway (see k8s/gateway/README.md).
#
# Usage: k8s/gateway/check.sh [--claude]
#   needs:  LITELLM_MASTER_KEY in the environment (never an argument; never printed)
#           a reachable gateway (GATEWAY_URL, default http://localhost:4000: the port-forward of the README)
#           kubectl access to namespace GATEWAY_NS (default gateway), to read spend-log rows with psql
#   --claude  also run Claude Code through the gateway with your Claude subscription (one short prompt)
#
# Steps (each prints PASS:/FAIL:/INFO:, the end prints RESULT: PASS|FAIL):
#   preflight  health endpoints; G-22 image digests of the running pods
#   aliases    strong / fast / judge answer (OpenAI format), fast answers in Anthropic format;
#              one spend-log row per call: key alias, model alias, model, tokens, cost (G-15)
#   fallback   fallback-probe (broken primary) is answered by its fallback
#   budget     a key with a tiny daily budget is refused once the budget is spent (G-01)
#   revoke     POST /key/block refuses the key; delay measured; /key/delete; next call refused (G-24)
#   --claude   subscription call recorded with used_client_oauth_token=true; no sk-ant-oat token stored
#
# Key handling: keys live only in shell variables. Every Authorization header is passed to curl as
# `--config <(printf ...)` (printf is a shell builtin), and every body that holds a key goes through stdin, so no
# key appears in a process's argv or in the output. The api_key hash column of the spend logs is never selected.
# Temporary keys (alias check-<timestamp>-<step>, duration 15m) are deleted by an EXIT trap.
set -uo pipefail
set +x

GATEWAY_URL="${GATEWAY_URL:-http://localhost:4000}"
NS="${GATEWAY_NS:-gateway}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_CLAUDE=0
for arg in "$@"; do
  case "$arg" in
    --claude) RUN_CLAUDE=1 ;;
    -h|--help) sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown argument: $arg (keys come from the environment, never from arguments)" >&2; exit 2 ;;
  esac
done

if [[ -z "${LITELLM_MASTER_KEY:-}" ]]; then
  echo "RESULT: FAIL reason=LITELLM_MASTER_KEY is not set (README: export it from the Secret, never echo it)" >&2
  exit 2
fi
for bin in curl kubectl python3; do
  command -v "$bin" >/dev/null 2>&1 || { echo "RESULT: FAIL reason=missing $bin" >&2; exit 2; }
done

TMP="$(mktemp -d)"
STAMP="$(date +%Y%m%d%H%M%S)"
FAILS=0
TEMP_KEYS=()
NEW_KEY=""

pass() { echo "PASS: $*"; }
fail() { echo "FAIL: $*"; FAILS=$((FAILS + 1)); }
info() { echo "INFO: $*"; }

# HTTP call. api METHOD PATH KEY [BODY] -> prints the status code (000 on connection error);
# response body in $TMP/body, headers in $TMP/headers. The body goes through stdin, the key through --config.
api() {
  local method="$1" path="$2" key="$3" body="${4:-}" code
  : >"$TMP/body"; : >"$TMP/headers"
  # shellcheck disable=SC2086  # ${body:+...} must split into the two words --data-binary @-
  code="$(printf '%s' "$body" | curl -sS -o "$TMP/body" -D "$TMP/headers" -w '%{http_code}' \
    --max-time 180 -X "$method" -H 'Content-Type: application/json' \
    --config <(printf 'header = "Authorization: Bearer %s"\n' "$key") \
    ${body:+--data-binary @-} "$GATEWAY_URL$path" 2>"$TMP/curl.err")" || true
  echo "${code:-000}"
}

# Unauthenticated GET (health endpoints).
get_noauth() {
  local code
  code="$(curl -sS -o "$TMP/body" -w '%{http_code}' --max-time 15 "$GATEWAY_URL$1" 2>"$TMP/curl.err")" || true
  echo "${code:-000}"
}

hdr() { grep -i "^$1:" "$TMP/headers" | tail -n 1 | cut -d' ' -f2- | tr -d '\r'; }

# json_field PATH: a field of $TMP/body, e.g. json_field key, json_field error.type ("" if absent).
json_field() {
  python3 - "$TMP/body" "$1" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(0)
for part in sys.argv[2].split("."):
    d = d.get(part) if isinstance(d, dict) else None
print("" if d is None else d)
PY
}

# A short readable reason from an error body (no key in it: LiteLLM masks keys in messages).
err_summary() {
  python3 - "$TMP/body" <<'PY'
import json, sys
try:
    e = json.load(open(sys.argv[1])).get("error", {})
    print(("%s: %s" % (e.get("type"), str(e.get("message", ""))))[:160])
except Exception:
    print(open(sys.argv[1]).read()[:160].replace("\n", " "))
PY
}

# new_key STEP MODELS_JSON [EXTRA_JSON_FIELDS] -> sets NEW_KEY, remembers it for the EXIT trap.
new_key() {
  local alias="check-$STAMP-$1" code
  code="$(api POST /key/generate "$LITELLM_MASTER_KEY" \
    "$(printf '{"key_alias":"%s","models":%s,"duration":"15m"%s}' "$alias" "$2" "${3:-}")")"
  NEW_KEY="$(json_field key)"
  if [[ "$code" != 200 || -z "$NEW_KEY" ]]; then
    fail "$1: could not create temporary key $alias (HTTP $code: $(err_summary))"
    NEW_KEY=""
    return 1
  fi
  TEMP_KEYS+=("$NEW_KEY")
  info "$1: temporary key $alias created (models $2${3:+, $3})"
}

delete_keys() {
  local k body
  for k in "$@"; do
    body="$(printf '{"keys":["%s"]}' "$k")"
    api POST /key/delete "$LITELLM_MASTER_KEY" "$body" >/dev/null
  done
}

cleanup() {
  if ((${#TEMP_KEYS[@]})); then
    delete_keys "${TEMP_KEYS[@]}"
    echo "INFO: cleanup: ${#TEMP_KEYS[@]} temporary key(s) deleted"
  fi
  rm -rf "$TMP"
}
trap cleanup EXIT

chat_body() { printf '{"model":"%s","max_tokens":%s,"messages":[{"role":"user","content":"Reply with the single word OK."}]}' "$1" "${2:-16}"; }

psql_q() { kubectl -n "$NS" exec -i statefulset/postgres -c postgres -- psql -U litellm -d litellm -At -F ' | ' "$@"; }

# Spend-log rows of one request (by LiteLLM call id or response id). Never selects the api_key column.
spend_rows() {
  psql_q -v call_id="$1" -v resp_id="$2" <<'SQL'
SELECT "request_id",
       COALESCE("metadata"->>'user_api_key_alias', '-') AS key_alias,
       COALESCE("model_group", '-') AS model_alias,
       COALESCE("model", '-') AS model,
       "prompt_tokens", "completion_tokens", "total_tokens",
       "spend",
       COALESCE("metadata"->>'status', '-') AS status
FROM "LiteLLM_SpendLogs"
WHERE "request_id" IN (:'call_id', :'resp_id')
ORDER BY "startTime";
SQL
}

# Spend logs are written in batches: poll for the row(s) of a request, up to ~60 s.
wait_rows() {
  local i out=""
  for i in $(seq 1 20); do
    out="$(spend_rows "$1" "$2" 2>"$TMP/psql.err")"
    [[ -n "$out" ]] && { printf '%s\n' "$out"; return 0; }
    sleep 3
  done
  return 1
}

echo "== gateway check $STAMP against $GATEWAY_URL (namespace $NS) =="
echo "INFO: spend-log columns: request_id | key_alias | model_alias | model | prompt_tokens | completion_tokens | total_tokens | spend_usd | status"

# ---------------------------------------------------------------- preflight
code="$(get_noauth /health/liveliness)"
if [[ "$code" == 200 ]]; then pass "preflight: /health/liveliness 200"
else
  fail "preflight: /health/liveliness HTTP $code ($(head -c 200 "$TMP/curl.err")): is the port-forward running?"
  echo "RESULT: FAIL reason=gateway not reachable"
  exit 1
fi
code="$(get_noauth /health/readiness)"
[[ "$code" == 200 ]] && pass "preflight: /health/readiness 200 (database reachable)" \
  || fail "preflight: /health/readiness HTTP $code: $(head -c 200 "$TMP/body")"

# G-22: the running pods use exactly the image pinned in the YAML.
# The kubelet's status imageID is not used: `kind load image-archive` adds an import-<date>@sha256:<archive digest>
# name to each image, and the kubelet reports that name instead of the registry digest from the YAML. Instead, on the
# node: the pod's image reference (the digest reference from the YAML) must resolve with `crictl inspecti` to the same
# image ID (config digest) as the running container (`crictl ps`). Only the two short IDs are printed.
check_digest() {
  local selector="$1" ref node cid want got
  ref="$(kubectl -n "$NS" get pods -l "$selector" -o jsonpath='{.items[0].spec.containers[0].image}' 2>/dev/null)"
  node="$(kubectl -n "$NS" get pods -l "$selector" -o jsonpath='{.items[0].spec.nodeName}' 2>/dev/null)"
  cid="$(kubectl -n "$NS" get pods -l "$selector" -o jsonpath='{.items[0].status.containerStatuses[0].containerID}' 2>/dev/null)"
  cid="${cid#*://}"
  if [[ -z "$ref" || -z "$node" || -z "$cid" ]]; then
    fail "G-22 pinned version: $selector: no running pod found"; return
  fi
  if ! command -v docker >/dev/null 2>&1; then
    fail "G-22 pinned version: $selector: docker is needed to run crictl on the kind node $node"; return
  fi
  want="$(docker exec "$node" crictl inspecti -o json "$ref" 2>/dev/null \
    | python3 -c 'import sys, json; print(json.load(sys.stdin)["status"]["id"])' 2>/dev/null)"
  got="$(docker exec "$node" crictl ps -o json --id "$cid" 2>/dev/null \
    | python3 -c 'import sys, json; c = json.load(sys.stdin)["containers"]; print(c[0]["imageRef"] if c else "")' 2>/dev/null)"
  if [[ -z "$want" ]]; then
    fail "G-22 pinned version: $selector: the YAML reference $ref does not resolve on node $node"
  elif [[ -z "$got" ]]; then
    fail "G-22 pinned version: $selector: running container not found on node $node"
  elif [[ "$want" == "$got" ]]; then
    pass "G-22 pinned version: $selector: YAML reference resolves to image ID ${want:7:12} = running container ${got:7:12}"
  else
    fail "G-22 pinned version: $selector: YAML reference resolves to image ID ${want:7:12}, running container has ${got:7:12}"
  fi
}
check_digest app.kubernetes.io/name=litellm
check_digest app.kubernetes.io/name=postgres

# ---------------------------------------------------------------- aliases (G-15)
if new_key aliases '["strong","fast","judge"]'; then
  K="$NEW_KEY"
  for alias in strong fast judge; do
    code="$(api POST /v1/chat/completions "$K" "$(chat_body "$alias")")"
    call_id="$(hdr x-litellm-call-id)"; resp_id="$(json_field id)"
    if [[ "$code" != 200 ]]; then fail "alias $alias: HTTP $code ($(err_summary))"; continue; fi
    pass "alias $alias: HTTP 200, answered by model '$(json_field model)', call id ${call_id:-?}"
    if rows="$(wait_rows "${call_id:-none}" "${resp_id:-none}")"; then
      printf '      spend-log: %s\n' "$rows"
      if grep -q " | $alias | " <<<"$rows"; then pass "G-15 log every call: spend-log row for $alias (key alias, alias, model, tokens, cost)"
      else fail "G-15 log every call: spend-log row found but model alias is not '$alias'"; fi
    else
      fail "G-15 log every call: no spend-log row for $alias after 60 s ($(head -c 200 "$TMP/psql.err"))"
    fi
  done
  # Anthropic format against a non-Anthropic backend.
  code="$(api POST /v1/messages "$K" "$(chat_body fast)")"
  if [[ "$code" == 200 && "$(json_field type)" == message ]]; then pass "alias fast via /v1/messages (Anthropic format): HTTP 200, type=message"
  else fail "alias fast via /v1/messages: HTTP $code ($(err_summary))"; fi
fi

# ---------------------------------------------------------------- fallback
# The key must also list the fallback target: at v1.108.22 the proxy skips a fallback the caller's key cannot call
# (general_settings.enforce_fallback_model_access, default true).
if new_key fallback '["fallback-probe","fast-fallback"]'; then
  code="$(api POST /v1/chat/completions "$NEW_KEY" "$(chat_body fallback-probe)")"
  if [[ "$code" == 200 ]]; then
    attempted="$(hdr x-litellm-attempted-fallbacks)"
    answered="$(json_field model)"
    call_id="$(hdr x-litellm-call-id)"; resp_id="$(json_field id)"
    rows=""
    if rows="$(wait_rows "${call_id:-none}" "${resp_id:-none}")"; then printf '      spend-log: %s\n' "$rows"; else rows=""; fi
    evidence=""
    if [[ "$attempted" =~ ^[0-9]+$ ]] && (( attempted >= 1 )); then
      evidence="response header x-litellm-attempted-fallbacks=$attempted"
    elif grep -q ' | ollama_chat/llama3.2:1b | ' <<<"$rows"; then
      evidence="spend-log model ollama_chat/llama3.2:1b"
    fi
    if [[ -n "$evidence" ]]; then
      pass "fallback: fallback-probe (primary on a closed port) answered HTTP 200 by fast-fallback; evidence: $evidence (response model '$answered')"
    else
      fail "fallback: HTTP 200 but no evidence that fast-fallback answered (x-litellm-attempted-fallbacks='${attempted:-absent}', no spend-log row with model ollama_chat/llama3.2:1b; response model '$answered')"
    fi
  else
    fail "fallback: fallback-probe HTTP $code ($(err_summary))"
  fi
fi

# ---------------------------------------------------------------- budget (G-01)
if new_key budget '["budget-probe"]' ',"max_budget":0.000001,"budget_duration":"1d"'; then
  K="$NEW_KEY"
  code="$(api POST /v1/chat/completions "$K" "$(chat_body budget-probe)")"
  info "budget: first call HTTP $code (spends more than the 0.000001 USD budget at the fake budget-probe price)"
  refused=""
  for i in $(seq 1 12); do
    sleep 5
    code="$(api POST /v1/chat/completions "$K" "$(chat_body budget-probe 1)")"
    if [[ "$code" != 200 ]]; then refused="$code"; break; fi
  done
  etype="$(json_field error.type)"
  if [[ -n "$refused" && "$etype" == budget_exceeded ]]; then
    pass "G-01 daily budget per virtual key: refused with HTTP $refused, $(err_summary)"
  elif [[ -n "$refused" ]]; then
    fail "G-01 daily budget per virtual key: refused with HTTP $refused but not budget_exceeded ($(err_summary))"
  else
    fail "G-01 daily budget per virtual key: still answering after 60 s"
  fi
fi

# ---------------------------------------------------------------- revoke (G-24)
if new_key revoke '["fast"]'; then
  K="$NEW_KEY"
  code="$(api POST /v1/chat/completions "$K" "$(chat_body fast 1)")"
  [[ "$code" == 200 ]] && pass "revoke: key works before revocation (HTTP 200)" || fail "revoke: key does not work before revocation (HTTP $code)"
  start="$(date +%s)"
  code="$(api POST /key/block "$LITELLM_MASTER_KEY" "$(printf '{"key":"%s"}' "$K")")"
  if [[ "$code" == 200 && "$(json_field blocked)" == True ]]; then
    info "revoke: POST /key/block HTTP 200, blocked=true"
    refused=""
    while (( $(date +%s) - start < 180 )); do
      code="$(api POST /v1/chat/completions "$K" "$(chat_body fast 1)")"
      if [[ "$code" != 2* ]]; then refused="$code"; break; fi
      sleep 1
    done
    delay=$(( $(date +%s) - start ))
    if [[ -n "$refused" ]]; then pass "G-24 one command revokes the key: refused (HTTP $refused) ${delay}s after POST /key/block ($(err_summary))"
    else fail "G-24 one command revokes the key: still answering ${delay}s after POST /key/block"; fi
  else
    fail "G-24 one command revokes the key: POST /key/block HTTP $code ($(err_summary))"
  fi
  code="$(api POST /key/delete "$LITELLM_MASTER_KEY" "$(printf '{"keys":["%s"]}' "$K")")"
  [[ "$code" == 200 ]] && info "revoke: POST /key/delete HTTP 200" || fail "revoke: POST /key/delete HTTP $code ($(err_summary))"
  code="$(api POST /v1/chat/completions "$K" "$(chat_body fast 1)")"
  [[ "$code" != 2* ]] && pass "revoke: deleted key refused (HTTP $code)" || fail "revoke: deleted key still answers (HTTP $code)"
fi

# ---------------------------------------------------------------- --claude (subscription OAuth forwarding)
if (( RUN_CLAUDE )); then
  if ! command -v claude >/dev/null 2>&1; then
    fail "claude: the claude CLI is not on PATH"
  elif new_key claude '["anthropic/*","claude-*"]'; then
    K="$NEW_KEY"
    alias="check-$STAMP-claude"
    # Exports are shell builtins: the key is in claude's environment, never in an argv.
    ( unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_MODEL
      # claude runs tools and reads its environment: keep the gateway admin key out of it.
      unset LITELLM_MASTER_KEY
      export ANTHROPIC_BASE_URL="$GATEWAY_URL"
      export ANTHROPIC_CUSTOM_HEADERS="x-litellm-api-key: Bearer $K"
      claude -p "Reply with the single word OK." >"$TMP/claude.out" 2>"$TMP/claude.err" )
    rc=$?
    if (( rc == 0 )); then pass "claude: claude -p through the gateway exited 0 (answer: $(head -c 80 "$TMP/claude.out" | tr '\n' ' '))"
    else fail "claude: claude -p exited $rc ($(head -c 300 "$TMP/claude.err" | tr '\n' ' '))"; fi
    rows=""
    for i in $(seq 1 20); do
      rows="$(psql_q -v alias="$alias" <<'SQL'
SELECT COALESCE("model_group", '-'), COALESCE("model", '-'), "total_tokens", "spend",
       COALESCE("metadata"->>'used_client_oauth_token', '-')
FROM "LiteLLM_SpendLogs" WHERE "metadata"->>'user_api_key_alias' = :'alias' ORDER BY "startTime";
SQL
)"
      [[ -n "$rows" ]] && break
      sleep 3
    done
    if [[ -n "$rows" ]]; then
      printf '      spend-log (model_alias | model | total_tokens | spend_usd at API list price | used_client_oauth_token): %s\n' "$rows"
      if grep -q '| true$' <<<"$rows"; then pass "claude: spend log records used_client_oauth_token=true (subscription token forwarded)"
      else fail "claude: no spend-log row with used_client_oauth_token=true"; fi
    else
      fail "claude: no spend-log row for $alias after 60 s"
    fi
    # The subscription token must never be stored: count only, never print a matching row.
    for table in LiteLLM_SpendLogs LiteLLM_ErrorLogs; do
      hits="$(psql_q -v tbl="$table" 2>"$TMP/psql.err" <<'SQL'
SELECT count(*) FROM :"tbl" t WHERE row_to_json(t)::text LIKE '%sk-ant-oat%';
SQL
)"
      if [[ "$hits" == 0 ]]; then pass "claude: sk-ant-oat grep: 0 rows in $table"
      elif [[ -z "$hits" && "$table" == LiteLLM_ErrorLogs ]]; then info "claude: $table not queried ($(head -c 120 "$TMP/psql.err"))"
      else fail "claude: sk-ant-oat grep: '${hits:-query failed}' rows of $table hold an OAuth token (rows not printed)"; fi
    done
    if kubectl -n "$NS" logs deploy/litellm -c litellm --since=30m >"$TMP/gw.log" 2>/dev/null; then
      loghits="$(grep -c 'sk-ant-oat' "$TMP/gw.log")"
      [[ "$loghits" == 0 ]] && pass "claude: sk-ant-oat grep: 0 lines in the gateway pod log (last 30 min)" \
        || fail "claude: sk-ant-oat grep: $loghits gateway log line(s) hold an OAuth token (lines not printed)"
    else
      fail "claude: could not read the gateway pod log for the sk-ant-oat grep"
    fi
    rm -f "$TMP/gw.log"
  fi
fi

# ---------------------------------------------------------------- governance summary
echo "== governance =="
echo "INFO: G-01 budget per virtual key per day     -> budget step above"
echo "INFO: G-13 pod holds only a virtual key       -> NOT MET: agent pods still hold CLAUDE_CODE_OAUTH_TOKEN (Secret agent-secrets in namespace default)"
echo "INFO: G-15 log every call                     -> alias step above + spend-log rows"
echo "INFO: G-22 pinned versions                    -> preflight digest check; cosign + crictl in README"
echo "INFO: G-24 one command revokes the key        -> revoke step above (measured delay)"
echo "INFO: G-12 (partial) network isolation        -> networkpolicy.yaml (postgres only); enforcement proof in README"

if (( FAILS == 0 )); then echo "RESULT: PASS"; else echo "RESULT: FAIL failures=$FAILS"; exit 1; fi
