# Todo app: requirements

A small single-page todo list. One anonymous user, no accounts. The application skeleton (workspace, tooling, an empty
backend and an empty frontend) already exists on this branch: no change needs to create it.

## 1. Scope

In scope: create, list, complete / reopen and delete todos.

Out of scope in this version: accounts and login, editing a todo's title, filtering or searching, due dates,
priorities, categories, drag and drop ordering, saving data across a restart, more than one user.

## 2. Roles

- **User**: anyone who opens the page. Can do everything below. There is no other role and no permission check.

## 3. Entity

**Todo**: `id` (string, assigned by the server, unique), `title` (string), `completed` (boolean), `createdAt`
(ISO 8601 timestamp, assigned by the server).

## 4. Functional requirements

**REQ-01 Create a todo.** The user types a title and submits it (button "Add" or the Enter key). The todo is added with
`completed` false and appears in the list. The title is trimmed of leading and trailing whitespace before it is
checked and stored. A title is valid when, after trimming, it has 1 to 200 characters. Duplicate titles are allowed.
An invalid title is rejected: nothing is added, the input keeps what the user typed, and the message
"Title is required" (empty after trimming) or "Title must be at most 200 characters" is shown.

**REQ-02 View the list.** The page shows all todos, newest first (by `createdAt`, ties by creation order). Each row
shows the title and whether the todo is completed. When there are no todos, the page shows the text "No todos yet".
The list shown after a page reload is the same as before the reload (data lives on the server while it runs).

**REQ-03 Complete and reopen.** The user can mark a todo as completed and mark a completed todo as not completed again.
A completed todo is shown struck through, and its state is exposed to assistive technology (a checkbox that is
checked or not). Completing a todo does not change its position in the list. Changing a todo that no longer exists
shows the message "Todo not found" and the list is refreshed.

**REQ-04 Delete.** The user can delete any todo with a "Delete" button on its row. The todo disappears at once,
without a confirmation step, and cannot be restored. Deleting a todo that no longer exists shows "Todo not found"
and the list is refreshed.

## 5. Business rules

- BR-01 A title is trimmed, then must have 1 to 200 characters.
- BR-02 A new todo is never completed.
- BR-03 Todos are listed newest first; completing or reopening never reorders them.
- BR-04 Ids are assigned by the server and never reused while the server runs.

## 6. Interface (fixed for this app)

All routes are under `/api` and use JSON. An error response has the shape `{"error": {"code": "<CODE>", "message": "<text>"}}`.
A todo is returned as `{"id", "title", "completed", "createdAt"}`.

| Operation | Request | Success | Errors |
| --- | --- | --- | --- |
| List | `GET /api/todos` | 200, array of todos, newest first | none |
| Create | `POST /api/todos` body `{"title": string}` | 201, the created todo | 400 `TITLE_REQUIRED` ("Title is required"), 400 `TITLE_TOO_LONG` ("Title must be at most 200 characters") |
| Set state | `PATCH /api/todos/:id` body `{"completed": boolean}` | 200, the updated todo | 404 `NOT_FOUND` ("Todo not found"), 400 `INVALID_BODY` when `completed` is not a boolean |
| Delete | `DELETE /api/todos/:id` | 204, no body | 404 `NOT_FOUND` ("Todo not found") |

## 7. Non-functional requirements

| ID | Requirement |
| --- | --- |
| NFR-01 | Every API operation answers within 200 ms for a list of up to 1000 todos on a development machine. |
| NFR-02 | The page is usable at a width of 360 px and every action can be done with the keyboard only. |
| NFR-03 | No personal data is collected or stored. |
| NFR-04 | There is no limit on the number of todos in this version. |

## 8. Data and deletion policy

- Todos are stored in the memory of the backend process only. They are lost when the backend restarts. This is
  intended and is not a defect.
- Deleting a todo is a hard delete: the todo is removed and cannot be recovered. There is no trash, no soft delete and
  no audit record.
- There is no retention period and no export.

## 9. Priority and delivery order

1. REQ-01 and REQ-02 (add and see todos) first: the smallest end-to-end flow.
2. REQ-03 and REQ-04 (complete, reopen, delete) second.
