#!/bin/sh
# PostToolUse + SessionStart + InstructionsLoaded hook: append one line per agent action
# (and per instruction file loaded: CLAUDE.md, rules, @ imports) to
# .claude/change-summary/event.jsonl. Input: the hook event as JSON on stdin. Needs jq.
# Never blocks the agent: every path ends in exit 0.

# --- 1. Read the hook input once (stdin can only be read one time) ---
input=$(cat)

# --- 2. Where the log lives; create the file if it does not exist yet ---
project="${CLAUDE_PROJECT_DIR:-$(printf '%s' "$input" | jq -r '.cwd // empty')}"
[ -n "$project" ] || exit 0
log="$project/.claude/change-summary/event.jsonl"
mkdir -p "$(dirname "$log")" && touch "$log" || exit 0

# --- 3. Timestamp in the harness form YYYYMMDD_HHMMPGGMM (e.g. +0700 -> P0700, -0500 -> M0500) ---
ts=$(date +"%Y%m%d_%H%M%z" | sed -e 's/+\([0-9]\{4\}\)$/P\1/' -e 's/-\([0-9]\{4\}\)$/M\1/')

# --- 4. Build the line with jq ---
line=$(printf '%s' "$input" | jq -c --arg ts "$ts" --arg root "$project" --arg home "${HOME:-}" '
  # 4a. Shorten a path: inside the project -> relative ("." = the project folder itself),
  #     under the home folder -> "~/...", anything else stays absolute
  def rel: if . == null or . == "" or . == $root then "."
           elif startswith($root + "/") then .[($root | length) + 1:]
           elif $home != "" and . == $home then "~"
           elif $home != "" and startswith($home + "/") then "~" + .[($home | length):]
           else . end;

  # 4b. First word of a shell command, used to spot rm (delete) and mv (move)
  def firstword: (split(" ") | map(select(. != "")) | .[0] // "");

  # 4c. Values every line needs
  (.tool_name // "") as $tool
  | (.tool_input // {}) as $in
  | (.cwd | rel) as $cwd
  | ((.session_id // "") | .[0:8]) as $session
  # agent_type is set by Claude Code inside a subagent; the main session is the orchestrator
  | (.agent_type // "orchestrator") as $agent

  # 4d. Map the event or tool to action, path and (only for some actions) command
  | (if .hook_event_name == "SessionStart" then
       {action: "session-start", path: ".", command: (.source // "")}
     elif .hook_event_name == "InstructionsLoaded" then
       {action: "load", path: (.file_path | rel), command: (.load_reason // "")}
     elif $tool == "Read"  then {action: "read",  path: ($in.file_path | rel)}
     elif $tool == "Write" then {action: "write", path: ($in.file_path | rel)}
     elif $tool == "Edit"  then {action: "edit",  path: ($in.file_path | rel)}
     elif $tool == "Grep" or $tool == "Glob" then
       {action: "search", path: (($in.path // .cwd) | rel)}
     elif $tool == "Bash" then
       ($in.command // "") as $cmd
       | ($cmd | firstword) as $w
       | {action: (if $w == "rm" then "delete" elif $w == "mv" then "move" else "bash" end),
          path: $cwd, command: $cmd}
     elif $tool == "Agent" then
       {action: "spawn", path: $cwd, command: ($in.description // "")}
     elif $tool == "Skill" then
       {action: "skill", path: (".claude/skills/" + ($in.skill // ""))}
     elif ($tool | startswith("mcp__")) then
       {action: "mcp", path: $tool}
     else
       {action: ($tool | ascii_downcase), path: $cwd}
     end) as $a

  # 4e. Final line, fields in a fixed order
  | {timestamp: $ts, session: $session, agent: $agent} + $a
  ' 2>/dev/null) || exit 0

# --- 5. Append the line (one JSON object per line, old lines never touched) ---
[ -n "$line" ] && printf '%s\n' "$line" >> "$log"

# --- 6. Always succeed, so logging can never block or break a tool call ---
exit 0
