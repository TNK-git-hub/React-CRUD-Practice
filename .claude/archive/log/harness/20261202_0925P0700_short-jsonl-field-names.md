# Short field names in event.jsonl and harness.jsonl
- Date: 2026-12-02 09:25 GMT+07:00
- Request: rename the fields of `change-summary/event.jsonl` (`timestamp`→`ts`, `session`→`ss`, `agent`→`ag`, `action`→`act`, `command`→`cmd`, `path` unchanged) and of `change-summary/harness.jsonl` (`timestamp`→`ts` only); note what the short names mean; leave existing lines in both files unchanged.
- Changed: `.claude/hooks/log-event.sh` (writes `ts`, `ss`, `ag`, `act`, `cmd`; comments), `.claude/template/change-summary/event.jsonl` (placeholder line with the new names), `.claude/template/change-summary/harness.jsonl` (`timestamp`→`ts`)
- Synced: `.claude/skills/harness-update/SKILL.md` (summary line format uses `ts`), `.claude/CLAUDE.md` (layout and "Context" formats, archive name = `ts` + `_` + `name`, meaning of the short names, action table columns `act`/`cmd`, rule filters by `ss`), `.claude/README.md` (VI and EN folder trees list the new field names with their meaning)
- Open: none
