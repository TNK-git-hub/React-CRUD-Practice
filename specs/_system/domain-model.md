# Domain model — Todo app

## Overview

```mermaid
erDiagram
    TODO {
        string id
        string title
        boolean completed
        string createdAt
    }
```

One entity (Todo) in one domain (`todos`, code `TDO`). There are no relationships: there are no accounts, no lists of
lists and no categories (docs/requirements/todo.md#1-scope).

## Features — domain todos

| Feature | Scope |
| --- | --- |
| create | Add a todo from a typed title (button "Add" or Enter): trim, validate 1 to 200 characters, store with `completed` false; reject an invalid title with its message and keep the input (REQ-01) |
| list | Show all todos newest first, each row with its title and completed state, "No todos yet" when empty; the same list after a page reload (REQ-02) |
| complete | Mark a todo completed or reopen it; struck-through title and a checkbox exposed to assistive technology; position in the list unchanged; "Todo not found" and a list refresh when the todo no longer exists (REQ-03) |
| delete | Delete a todo with the "Delete" button of its row, at once, without confirmation, without restore; "Todo not found" and a list refresh when the todo no longer exists (REQ-04) |

## Todo — domain todos

One entry of the todo list of the single anonymous user.

| Attribute | Meaning | Required | Constraints |
| --- | --- | --- | --- |
| id | Identifier of the todo | yes | String, assigned by the server, unique, never reused while the server runs (BR-04); [NEEDS CLARIFICATION: must ids also stay unique across a backend restart?] |
| title | Text of the todo | yes | Trimmed of leading and trailing whitespace, then 1 to 200 characters (BR-01); duplicates allowed; [NEEDS CLARIFICATION: unit of "character" and set of "whitespace", see rules.md] |
| completed | Whether the todo is completed | yes | Boolean; `false` when created (BR-02) |
| createdAt | When the todo was created | yes | ISO 8601 timestamp assigned by the server; orders the list newest first (BR-03); [NEEDS CLARIFICATION: order of todos with the same createdAt, see rules.md] |

- **Relationships:** none.
- **Lifecycle:** see `capabilities/todos/states.md`
- **Owned by:** nobody (no accounts); stored in the memory of the backend process only, lost on restart
  (docs/requirements/todo.md#8-data-and-deletion-policy).

## Open questions

- [NEEDS CLARIFICATION: Ids are only guaranteed unique "while the server runs" (BR-04). After a backend restart, a page still open could complete, reopen or delete a different todo that received a reused id. Must ids be unique across restarts?]
- [NEEDS CLARIFICATION: Is one todo list shared by everyone who opens the page intended (see glossary.md, Open questions)?]
