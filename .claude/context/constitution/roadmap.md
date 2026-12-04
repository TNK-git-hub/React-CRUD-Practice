# Roadmap

Status values: `planned`, `in progress`, `done`.
Update the status of an item as work moves forward. Do not delete finished items.

## Phases

| # | Phase | Goal | Status |
|---|-------|------|--------|
| 1 | Foundation | pnpm monorepo (frontend + backend), local Postgres and Redis with Docker Compose, seed from dummyjson | done |
| 2 | Product CRUD | Create, view, edit and delete products (API and pages), with tags and delete with undo | done |
| 3 | Product list | Search by title or description, sort, paging and price range filter, state kept in the URL | done |
| 4 | Image upload | Upload product images (PNG, JPG, WEBP, max 2 MB, up to 5 per product) | done |
| 5 | Redis cache | Cache product detail and list reads in Redis, fail-open when Redis is down | done |
| 6 | Next.js and EC2 deploy | Frontend on Next.js; whole app on EC2 with Docker Compose behind nginx | done |
| 7 | Write reviews | Users can write a review for a product | planned |
| 8 | Cart | Users can add products to a cart | planned |

## Notes
- 2026-12-04: Constitution created by `/onboard` from the existing code. Phases 1-6 are recorded as done from what the code already contains. Phases 7-8 come from the user.
