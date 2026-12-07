# Mark every user decision in the README flow as a HUMAN Gate

- Date: 2026-12-07 09:32 GMT+07:00
- Request: via `/harness-mod`: check `.claude/README.md` against the harness and mark every step the user must approve with a person icon and "HUMAN Gate" (after `/onboard`, after the spec and the plan of a feature, and the other approval points); `/onboard` itself stays as it is, so its gate shows only what it does now.
- Changed: `.claude/README.md` (VI and EN Mermaid flows: five rhombus nodes "👤 HUMAN Gate" with `classDef gate` — constitution (answer missing questions, review it yourself, no Approve step), spec and plan (Approve / Revise / Cancel, Revise loops back), implement (PASS: Accept / Stop, FAIL: Fix loops back / Stop), harness plan (Approve / Revise / Cancel, Revise loops back); approval words removed from the command nodes; `/feature-implement` node shows Retry / Stop on error; a legend line under each flow)
- Synced: `.claude/CLAUDE.md` (layout comment for `README.md`: the flow marks each user decision as a 👤 HUMAN Gate)
- Open: `/onboard` has no real Approve / Revise / Cancel step; adding one needs another `/harness-mod`.
