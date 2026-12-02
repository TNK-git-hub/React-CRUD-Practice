# Business rules: todos

## Rules

| ID | Rule | Source |
| --- | --- | --- |
| BR-TDO-01 | A title is trimmed of leading and trailing whitespace, then must have 1 to 200 characters; duplicate titles are allowed | docs/requirements/todo.md#5-business-rules (BR-01), #4 (REQ-01) |
| BR-TDO-02 | A new todo is never completed (`completed` is `false` when created) | docs/requirements/todo.md#5-business-rules (BR-02) |
| BR-TDO-03 | Todos are listed newest first (by `createdAt`, ties by creation order); completing or reopening never reorders them | docs/requirements/todo.md#5-business-rules (BR-03), #4 (REQ-02, REQ-03) |
| BR-TDO-04 | Ids are assigned by the server and never reused while the server runs | docs/requirements/todo.md#5-business-rules (BR-04) |

## Decision tables

### BR-TDO-01: title validation on create

| Length of the title after trimming | Result |
| --- | --- |
| 0 (empty or whitespace only) | Rejected: 400 `TITLE_REQUIRED`, message "Title is required"; nothing added, the input keeps what the user typed |
| 1 to 200 | Accepted: 201, the todo is stored with the trimmed title and `completed` false |
| more than 200 | Rejected: 400 `TITLE_TOO_LONG`, message "Title must be at most 200 characters"; nothing added, the input keeps what the user typed |

## Open questions

- [NEEDS CLARIFICATION: BR-TDO-01 — what is one "character" for the 1 to 200 limit: a UTF-16 code unit (JavaScript `length`), a Unicode code point, or a user-perceived character (grapheme cluster)? It changes the result for emoji and for Vietnamese text written with combining marks.]
- [NEEDS CLARIFICATION: BR-TDO-01 — which characters count as "whitespace" for trimming (spaces only, or also tabs, line breaks and other Unicode spaces)? Are line breaks allowed inside a title?]
- [NEEDS CLARIFICATION: `POST /api/todos` — what is answered when `title` is missing, is not a string (e.g. `null`, `123`), when the body is not valid JSON, or when the body has extra fields? The interface lists only `TITLE_REQUIRED` and `TITLE_TOO_LONG` for create; `INVALID_BODY` is listed only for `PATCH`.]
- [NEEDS CLARIFICATION: BR-TDO-03 — "ties by creation order": among todos with the same `createdAt`, does the later-created todo come first (consistent with newest first) or the earlier-created one?]
