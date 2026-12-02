# Glossary — Todo app

| Term | Definition | In code | Do not use | Source |
| --- | --- | --- | --- | --- |
| Todo | One entry of the todo list: an id, a title, a completed flag and a creation timestamp | `todo` | task, item, entry | docs/requirements/todo.md#3-entity |
| Todo list | All todos, shown on the single page, newest first | `todos` | task list | docs/requirements/todo.md#4-functional-requirements (REQ-02) |
| Title | The text of a todo, trimmed of leading and trailing whitespace; 1 to 200 characters after trimming; duplicates allowed | `title` | name, text, label | docs/requirements/todo.md#5-business-rules (BR-01) |
| Completed | Boolean state of a todo: `true` once the user marks it completed, `false` when created or reopened | `completed` | done, finished, checked | docs/requirements/todo.md#3-entity |
| Complete | Mark a todo as completed (`completed` = `true`) | `complete` | finish, check off | docs/requirements/todo.md#4-functional-requirements (REQ-03) |
| Reopen | Mark a completed todo as not completed again (`completed` = `false`) | `reopen` | uncomplete, undo | docs/requirements/todo.md#4-functional-requirements (REQ-03) |
| Delete | Remove a todo for good (hard delete, no confirmation, no restore) | `delete` | archive, trash, remove | docs/requirements/todo.md#8-data-and-deletion-policy |
| Created at | ISO 8601 timestamp assigned by the server when the todo is created; orders the list | `createdAt` | date, timestamp | docs/requirements/todo.md#3-entity |
| Id | String assigned by the server, unique, never reused while the server runs | `id` | key, number | docs/requirements/todo.md#5-business-rules (BR-04) |
| Error response | JSON body `{"error": {"code": "<CODE>", "message": "<text>"}}` returned by every failing API call | `error` | fault | docs/requirements/todo.md#6-interface-fixed-for-this-app |

## Roles

| Role | Description | In code |
| --- | --- | --- |
| User | Anyone who opens the page; anonymous, no account. Can do every action; there is no other role and no permission check | `user` |

## Open questions

- [NEEDS CLARIFICATION: The documents say "One anonymous user" (intro) and "more than one user" is out of scope (§1), but also "User: anyone who opens the page" (§2). In practice every browser and tab shares one global todo list. Is a list shared by everyone who opens the page the intended behavior?]
