# States: Todo (todos)

## States

| State | Meaning |
| --- | --- |
| (does not exist) | No todo has this id (never created on this server run) |
| active | The todo exists and `completed` is `false` (every new todo starts here, BR-TDO-02) |
| completed | The todo exists and `completed` is `true`; shown struck through, checkbox checked |
| deleted | The todo was hard-deleted: removed, cannot be recovered, its id is never reused while the server runs (BR-TDO-04) |

## Events

| Event | Triggered by |
| --- | --- |
| create | User submits a valid title ("Add" button or Enter) → `POST /api/todos` |
| complete | User marks the todo completed (checkbox) → `PATCH /api/todos/:id` with `{"completed": true}` |
| reopen | User marks a completed todo as not completed (checkbox) → `PATCH /api/todos/:id` with `{"completed": false}` |
| delete | User clicks the row's "Delete" button → `DELETE /api/todos/:id` |

## Transition table

| State \ Event | create | complete | reopen | delete |
| --- | --- | --- | --- | --- |
| (does not exist) | → active | ✗ does not exist: 404 `NOT_FOUND`, "Todo not found", list refreshed | ✗ does not exist: 404 `NOT_FOUND`, "Todo not found", list refreshed | ✗ does not exist: 404 `NOT_FOUND`, "Todo not found", list refreshed |
| active | ✗ unreachable: create never targets an existing todo (it makes a new todo with a new id) | → completed (position in the list unchanged, BR-TDO-03) | [NEEDS CLARIFICATION: reopen of a todo that is not completed — 200 with the unchanged todo (no-op) or an error?] | → deleted |
| completed | ✗ unreachable: create never targets an existing todo (it makes a new todo with a new id) | [NEEDS CLARIFICATION: complete of a todo that is already completed — 200 with the unchanged todo (no-op) or an error?] | → active (position in the list unchanged, BR-TDO-03) | → deleted |
| deleted | ✗ unreachable: create never targets an existing todo (it makes a new todo with a new id) | ✗ does not exist: 404 `NOT_FOUND`, "Todo not found", list refreshed | ✗ does not exist: 404 `NOT_FOUND`, "Todo not found", list refreshed | ✗ does not exist: 404 `NOT_FOUND`, "Todo not found", list refreshed |

## Open questions

- [NEEDS CLARIFICATION: Setting `completed` to the value it already has (complete a completed todo, reopen an active todo) — 200 with the unchanged todo (no-op) or an error?]
- [NEEDS CLARIFICATION: `PATCH /api/todos/:id` with extra fields besides `completed` (e.g. `title`, `id`, `createdAt`) — ignored or rejected with 400 `INVALID_BODY`?]
- [NEEDS CLARIFICATION: `PATCH /api/todos/:id` with an unknown id AND an invalid body — which error wins, 404 `NOT_FOUND` or 400 `INVALID_BODY`?]
- [NEEDS CLARIFICATION: After a backend restart all todos are gone and BR-TDO-04 only guarantees unique ids "while the server runs". A page still open can send complete / reopen / delete for an old id that now names a different todo. Must ids be unique across restarts, so that such a request answers 404 instead of changing another todo?]
