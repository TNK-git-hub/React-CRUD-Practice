# Traceability — Todo app

| Requirement item | Summary | Type | Owning change | Requirement ID |
| --- | --- | --- | --- | --- |
| REQ-01 (docs/requirements/todo.md#4) | Create a todo: trim, validate 1–200 characters, `completed` false, "Title is required" / "Title must be at most 200 characters", input kept on error | functional | 001-create-and-list-todos | |
| REQ-02 (docs/requirements/todo.md#4) | View the list newest first, title and completed state per row, "No todos yet", same list after reload | functional | 001-create-and-list-todos | |
| REQ-03 (docs/requirements/todo.md#4) | Complete and reopen; struck through, checkbox for assistive technology, position unchanged, "Todo not found" + refresh | functional | 002-complete-and-delete-todos | |
| REQ-04 (docs/requirements/todo.md#4) | Delete with the row's "Delete" button, at once, no confirmation, no restore, "Todo not found" + refresh | functional | 002-complete-and-delete-todos | |
| §6 List (`GET /api/todos`) | 200, array of todos newest first | functional | 001-create-and-list-todos | |
| §6 Create (`POST /api/todos`) | 201 created todo; 400 `TITLE_REQUIRED`, 400 `TITLE_TOO_LONG` | functional | 001-create-and-list-todos | |
| §6 Set state (`PATCH /api/todos/:id`) | 200 updated todo; 404 `NOT_FOUND`, 400 `INVALID_BODY` | functional | 002-complete-and-delete-todos | |
| §6 Delete (`DELETE /api/todos/:id`) | 204 no body; 404 `NOT_FOUND` | functional | 002-complete-and-delete-todos | |
| §6 Error shape | `{"error": {"code", "message"}}` for every error response | functional | 001-create-and-list-todos | |
| BR-01 | Title trimmed, then 1 to 200 characters | business rule | 001-create-and-list-todos | |
| BR-02 | A new todo is never completed | business rule | 001-create-and-list-todos | |
| BR-03 (order) | Todos are listed newest first | business rule | 001-create-and-list-todos | |
| BR-03 (no reorder) | Completing or reopening never reorders todos | business rule | 002-complete-and-delete-todos | |
| BR-04 | Ids assigned by the server, never reused while the server runs | business rule | 001-create-and-list-todos | |
| NFR-01 (list, create) → NFR-001 | ≤ 200 ms with 1000 todos for `GET` and `POST /api/todos` | NFR | 001-create-and-list-todos | |
| NFR-01 (set state, delete) → NFR-001 | ≤ 200 ms with 1000 todos for `PATCH` and `DELETE /api/todos/:id` | NFR | 002-complete-and-delete-todos | |
| NFR-02 (create, list) → NFR-040, NFR-041 | Usable at 360 px and keyboard only, for adding and viewing | NFR | 001-create-and-list-todos | |
| NFR-02 (complete, delete) → NFR-040, NFR-041 | Usable at 360 px and keyboard only, for completing, reopening and deleting | NFR | 002-complete-and-delete-todos | |
| NFR-03 → NFR-011 | No personal data collected or stored | NFR | 001-create-and-list-todos | |
| NFR-04 → NFR-002 | No limit on the number of todos | NFR | 001-create-and-list-todos | |
| §8 storage → NFR-030 | Todos in backend memory only, lost on restart | NFR | 001-create-and-list-todos | |
| §8 deletion policy | Hard delete, no retention, no restore, no export | NFR | 002-complete-and-delete-todos | |
| §1 accounts and login | Accounts and login | out of scope | out of scope | — |
| §1 edit title | Editing a todo's title | out of scope | out of scope | — |
| §1 filter / search | Filtering or searching | out of scope | out of scope | — |
| §1 due dates | Due dates | out of scope | out of scope | — |
| §1 priorities | Priorities | out of scope | out of scope | — |
| §1 categories | Categories | out of scope | out of scope | — |
| §1 drag and drop | Drag and drop ordering | out of scope | out of scope | — |
| §1 persistence | Saving data across a restart | out of scope | out of scope | — |
| §1 multiple users | More than one user | out of scope | out of scope | — |

## Unassigned

- _(none)_
