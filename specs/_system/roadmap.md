# Change roadmap — Todo app

| Change | Goal (what the user sees) | Features | Source | Depends on | Status |
| --- | --- | --- | --- | --- | --- |
| 001-create-and-list-todos | The user adds a todo and sees it in the list, newest first; "No todos yet" when empty | todos/create, todos/list | REQ-01, REQ-02, BR-01, BR-02, BR-03 (newest first), BR-04 | — | planned |
| 002-complete-and-delete-todos | The user completes, reopens and deletes a todo from its row | todos/complete, todos/delete | REQ-03, REQ-04, BR-03 (no reorder on complete / reopen) | 001 | planned |

## Ordering notes

- 001 is the walking skeleton. The application skeleton (pnpm workspace, tooling, tests, type checking, CI, an empty
  backend and an empty frontend) already exists on the base branch and the stack is declared in section "App stack" of
  the root `CLAUDE.md` (docs/requirements/todo.md, intro: "no change needs to create it"). So 001 only adds the
  smallest end-to-end flow on that skeleton: create a todo and list it, from the UI to the in-memory backend.
- 001 bundles REQ-01 and REQ-02 because a created todo is only visible through the list; this is the first delivery
  step of docs/requirements/todo.md#9-priority-and-delivery-order.
- 002 bundles REQ-03 and REQ-04 (second delivery step of docs/requirements/todo.md#9-priority-and-delivery-order):
  both are actions on an existing row and share the same "Todo not found" + list refresh path. 002 needs the list of
  001 to show the rows it acts on.
- 002 is the first change that deletes data; the deletion policy is already recorded in `specs/_system/nfr.md`
  (hard delete, no retention, no restore), as constitution Principle III requires.

## Open questions

- [NEEDS CLARIFICATION: 001 / REQ-01 — after a valid title is added, is the input cleared?]
- [NEEDS CLARIFICATION: 002 / REQ-04 — "The todo disappears at once": is the row removed before the server answers (optimistic)? If so, what happens when the delete request fails for a reason other than 404 (e.g. a network error)?]
- [NEEDS CLARIFICATION: 002 / REQ-03, REQ-04 — where is the message "Todo not found" shown, and for how long (until the next action, a fixed time, until dismissed)?]
