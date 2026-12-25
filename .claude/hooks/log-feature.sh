#!/bin/sh
# PostToolUse hook (Write|Edit|Bash): append one line to .claude/change-summary/features.jsonl
# each time a feature in .claude/context/features/ reaches a new phase or status.
# Input: the hook event as JSON on stdin. Needs jq. Never blocks the agent: every path ends in exit 0.
# Line format and the action -> (phase, status) table: see .claude/rules/change-summary.md (features.jsonl).

# --- 1. Read the hook input once (stdin can only be read one time) ---
input=$(cat)

# --- 2. Where the log lives; create the file if it does not exist yet ---
project="${CLAUDE_PROJECT_DIR:-$(printf '%s' "$input" | jq -r '.cwd // empty')}"
[ -n "$project" ] || exit 0
log="$project/.claude/change-summary/features.jsonl"
mkdir -p "$(dirname "$log")" && touch "$log" || exit 0

# --- 3. Timestamp in the harness form YYYYMMDD_HHMMPGGMM ---
# Format defined in .claude/rules/naming.md; change this code when that rule changes.
ts=$(date +"%Y%m%d_%H%M%z" | sed -e 's/+\([0-9]\{4\}\)$/P\1/' -e 's/-\([0-9]\{4\}\)$/M\1/')

# --- 4. Helpers ---
# featureName from a feature folder name: drop the leading "<ts>_" (see rules/naming.md)
name_of() { printf '%s' "$1" | sed 's/^[0-9]\{8\}_[0-9]\{4\}[PM][0-9]\{4\}_//'; }

# Last status logged for a feature, a version (if given) and a phase (if given); empty if none.
# A line with no "ver" (written before versions existed) counts as version 1.0.
last_status() {
  jq -R -r --arg n "$1" --arg v "$2" --arg p "$3" \
    'fromjson? | select(.name == $n and ($v == "" or (.ver // "1.0") == $v) and ($p == "" or .phase == $p)) | .status' \
    "$log" 2>/dev/null | tail -n 1
}

# Version of the last line logged for a feature; empty if none
last_ver() {
  jq -R -r --arg n "$1" 'fromjson? | select(.name == $n) | (.ver // "1.0")' "$log" 2>/dev/null | tail -n 1
}

# Append {ts,name,ver,phase,status} unless it is already the last status of that feature, version and phase
add() {
  [ "$(last_status "$1" "$2" "$3")" = "$4" ] && return 0
  jq -c -n --arg ts "$ts" --arg n "$1" --arg v "$2" --arg p "$3" --arg s "$4" \
    '{ts: $ts, name: $n, ver: $v, phase: $p, status: $s}' >> "$log" 2>/dev/null
}

# Value of the "**Version:**" line of a feature's spec.md; 1.0 if it has none
ver_of() {
  v=$(grep -m 1 '^\*\*Version:\*\*' "$1" 2>/dev/null | sed -e 's/^\*\*Version:\*\*//' -e 's/^ *//' -e 's/ *$//')
  printf '%s' "${v:-1.0}"
}

# Value of the "**Status:**" line of a spec.md or plan.md
status_of() {
  grep -m 1 '^\*\*Status:\*\*' "$1" 2>/dev/null | sed -e 's/^\*\*Status:\*\*//' -e 's/^ *//' -e 's/ *$//'
}

# --- 5. Read the tool call ---
tool=$(printf '%s' "$input" | jq -r '.tool_name // empty' 2>/dev/null)
prefix=".claude/context/features/"

case "$tool" in
  Write|Edit)
    file=$(printf '%s' "$input" | jq -r '.tool_input.file_path // empty' 2>/dev/null)
    rel=${file#"$project"/}
    case "$rel" in "$prefix"*/*) ;; *) exit 0 ;; esac
    rest=${rel#"$prefix"}
    folder=${rest%%/*}
    base=${rest#*/}
    name=$(name_of "$folder")
    [ -n "$name" ] || exit 0
    # Files in versions/v<version>/ are snapshots: base has a "/" and matches no case below
    ver=$(ver_of "$project/$prefix$folder/spec.md")

    case "$base" in
      spec.md)
        # 5a. First line of a feature: it has been opened; first line of a new version: a change
        if [ -z "$(last_status "$name" "" "")" ]; then
          add "$name" "$ver" open done
        elif [ -z "$(last_status "$name" "$ver" "")" ]; then
          add "$name" "$ver" change in-progress
        elif [ "$(last_status "$name" "$ver" change)" = cancelled ] && [ "$(status_of "$project/$rel")" = Draft ]; then
          # A cancelled change opened again with the same version
          add "$name" "$ver" change in-progress
        fi
        case "$(status_of "$project/$rel")" in
          Draft)       add "$name" "$ver" spec in-progress ;;
          Approved)    add "$name" "$ver" spec done
                       [ "$(last_status "$name" "$ver" change)" = in-progress ] && add "$name" "$ver" change done ;;
          Implemented) add "$name" "$ver" implement done ;;
        esac ;;
      plan.md)
        case "$(status_of "$project/$rel")" in
          Draft)       add "$name" "$ver" plan in-progress ;;
          Approved)    add "$name" "$ver" plan done ;;
          Implemented) add "$name" "$ver" implement done ;;
        esac ;;
      verify.md)
        # 5b. First verify.md of a version: its implementation has started
        [ -z "$(last_status "$name" "$ver" implement)" ] && add "$name" "$ver" implement in-progress ;;
    esac ;;

  Bash)
    cmd=$(printf '%s' "$input" | jq -r '.tool_input.command // empty' 2>/dev/null)
    case "$cmd" in rm\ *) ;; *) exit 0 ;; esac
    # 5c. Each argument of rm that points into context/features/ and is gone now (no glob expansion)
    set -f
    for arg in $cmd; do
      case "$arg" in *"$prefix"*) ;; *) continue ;; esac
      rest=${arg#*"$prefix"}
      rest=${rest%/}
      folder=${rest%%/*}
      name=$(name_of "$folder")
      [ -n "$name" ] || continue
      if [ "$rest" = "$folder" ]; then
        [ -d "$project/$prefix$folder" ] || add "$name" "$(last_ver "$name")" spec cancelled
      elif [ "$rest" = "$folder/plan.md" ]; then
        [ -f "$project/$prefix$rest" ] || add "$name" "$(ver_of "$project/$prefix$folder/spec.md")" plan cancelled
      else
        # A snapshot folder versions/v<version>/ deleted on /feature-change Cancel: the change is cancelled
        case "$rest" in "$folder"/versions/v*)
          [ -d "$project/$prefix$rest" ] || add "$name" "$(last_ver "$name")" change cancelled ;;
        esac
      fi
    done ;;
esac

# --- 6. Always succeed, so logging can never block or break a tool call ---
exit 0
