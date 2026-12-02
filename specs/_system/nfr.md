# Non-functional requirements — Todo app

## Performance

| ID | Requirement | Number | Source | Verification |
| --- | --- | --- | --- | --- |
| NFR-001 | Every API operation (list, create, set state, delete) answers within the time limit for a list of up to 1000 todos | ≤ 200 ms per operation with 1000 todos, "on a development machine" [NEEDS CLARIFICATION: which machine / setup makes "a development machine" reproducible for verification?] | docs/requirements/todo.md#7 (NFR-01) | [to be set by the first change] |
| NFR-002 | The number of todos is not limited in this version | no limit [NEEDS CLARIFICATION: there is no pagination and NFR-001 is measured at 1000 todos; what behavior is expected above 1000 todos?] | docs/requirements/todo.md#7 (NFR-04) | [to be set by the first change] |

## Security and permissions

| ID | Requirement | Source | Verification |
| --- | --- | --- | --- |
| NFR-010 | Every permission check happens in the backend (constitution, Principle II) | constitution | N/A in this version: there is one role and no permission check (docs/requirements/todo.md#2-roles), so there is no denied case |
| NFR-011 | No personal data is collected or stored | docs/requirements/todo.md#7 (NFR-03) | [to be set by the first change] |

### Permission matrix

| Action \ Role | User |
| --- | --- |
| List todos | ✓ |
| Create a todo | ✓ |
| Complete / reopen a todo | ✓ |
| Delete a todo | ✓ |

## Data and deletion policy (mandatory)

| Data type | Soft / hard delete | Keep deleted data for | Who may restore | Source |
| --- | --- | --- | --- | --- |
| Todo | Hard delete: the todo is removed and cannot be recovered; no trash, no soft delete, no audit record | Not kept (no retention period) | Nobody (no restore, no export) | docs/requirements/todo.md#8-data-and-deletion-policy |

All todos live in the memory of the backend process only and are lost when the backend restarts; this is intended and
is not a defect (docs/requirements/todo.md#8-data-and-deletion-policy).

## Availability and operations

| ID | Requirement | Number | Source | Verification |
| --- | --- | --- | --- | --- |
| NFR-030 | Todos are kept in backend memory only; a backend restart empties the list (no persistence, no backup, no export) | 0 todos kept across a restart | docs/requirements/todo.md#8-data-and-deletion-policy | [to be set by the first change] |

## User environment

| ID | Requirement | Source | Verification |
| --- | --- | --- | --- |
| NFR-040 | The page is usable at a width of 360 px [NEEDS CLARIFICATION: what makes the page "usable" at 360 px, e.g. no horizontal scroll, every control visible?] | docs/requirements/todo.md#7 (NFR-02) | [to be set by the first change] |
| NFR-041 | Every action can be done with the keyboard only | docs/requirements/todo.md#7 (NFR-02) | [to be set by the first change] |

## Open questions

- [NEEDS CLARIFICATION: NFR-001 — "on a development machine" is not reproducible; which machine or setup is the reference for the 200 ms limit?]
- [NEEDS CLARIFICATION: NFR-002 — no limit on the number of todos, no pagination, and NFR-001 is only measured up to 1000 todos; what is expected above 1000 todos?]
- [NEEDS CLARIFICATION: NFR-040 — which measurable criteria define "usable at a width of 360 px"?]
