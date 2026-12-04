# Drift fixes after adding /feature-implement
- Date: 2026-12-04 16:15 GMT+07:00
- Request: apply the two `/drift` fixes the user approved: the tasks template must say who sets a task to Done; `/feature-plan` must handle a spec that is already Implemented.
- Changed: `.claude/template/context/features/YYYYMMDD_HHMMPGGMM_featureName/tasks.md` (Status hint: only /feature-implement sets Done, the agents never change it), `.claude/commands/feature-plan.md` (step 1.3: an Implemented spec → says it is already implemented, with the path of verify.md, and stops)
- Synced: none (CLAUDE.md and README already describe /feature-plan as for an Approved spec and /feature-implement as the one that sets Done)
- Open: how to change a feature that is already Implemented, together with what happens to an Approved plan when its spec changes
