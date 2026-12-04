#!/bin/sh
#deny reading any .env files except .env.example
# PreToolUse hook for Read: block every .env / .env.* file except .env.example.
# Input: the tool call as JSON on stdin. Needs jq.
file=$(jq -r '.tool_input.file_path // empty')
name=$(basename "$file")

case "$name" in
  .env.example) exit 0 ;;
  .env|.env.*)
    printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"Reading .env files is blocked (only .env.example is allowed)."}}'
    ;;
esac
exit 0
