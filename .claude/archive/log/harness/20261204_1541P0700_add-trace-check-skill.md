# Add the trace-check skill and use it in plan-reviewer
- Date: 2026-12-04 15:41 GMT+07:00
- Request: add the `trace-check` skill agreed in chat: reads one feature's spec.md, plan.md, tasks.md and checks US/FR/NFR/AC ↔ Traceability and Test strategy ↔ T-n ↔ test file, plus test file ↔ `test-writer` task Files; modes before-code (plan-reviewer) and after-code (planned verifier: test files exist, tasks Done); returns mode, OK link count and a GAPS list; runs no command; plan-reviewer preloads it (`skills: trace-check`) for its traceability check, while "every NFR has a measure" stays in plan-reviewer.
- Changed: `.claude/skills/trace-check/SKILL.md` (new), `.claude/agents/plan-reviewer.md` (preloads trace-check; check 2 uses it in before-code mode; NFR measurement is its own check)
- Synced: `.claude/CLAUDE.md` (layout lists `trace-check`; plan-reviewer line; skill rule: no skill planned any more), `.claude/README.md` (VI and EN: skills table, plan-reviewer row, skills sentence, folder trees)
- Open: convention for naming AC IDs inside test files, to decide with the test-writer agent
