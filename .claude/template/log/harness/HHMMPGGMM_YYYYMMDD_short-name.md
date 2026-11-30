# One-line summary of the change.
- Date: YYYY-MM-DD HH:MM GMT±HH:MM (24-hour local time and its offset from GMT, e.g. 2026-11-30 17:25 GMT+07:00).
- Request: What the user asked for.
- Changed: Main files added, changed, moved, or deleted.
- Synced: Other files updated to keep the harness in sync, each with a short reason.
- Open: Anything left for the user to decide, or "none".

<!--
Example of a filled-in log (remove this comment in the real log):

# Add /harness-mod and the harness log
- Date: 2026-11-30 11:40 GMT+07:00
- Request: add a `/harness-mod <changes>` command that stops when the argument is empty, always confirms with AskUserQuestion, and uses the `harness-update` skill; make `harness-update` write one log file per harness change.
- Changed: `.claude/commands/harness-mod.md` (new), `.claude/skills/harness-update/SKILL.md` (new step 4: write the harness log; report names the log)
- Synced: `.claude/CLAUDE.md` (layout lists `harness-mod.md`; `log/harness/` described as decided), `.claude/commands/drift.md` and `harness-update` (skip logs when searching for old forms, since logs keep old names)
- Open: `docs/BaseHarness.drawio` has no `/harness-mod` cell (diagram left as is by the user); `context/log/event/` format still undecided; `/drift` applies fixes without writing a harness log
-->
