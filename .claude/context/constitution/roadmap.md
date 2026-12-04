# Roadmap

Status values: `planned`, `in progress`, `done`.
Update the status of an item as work moves forward. Do not delete finished items.

## Phases

| # | Phase | Goal | Status |
|---|-------|------|--------|
| 1 | Foundation | pnpm monorepo (`backend`, `frontend`), Postgres and Redis in Docker, environment config | done |
| 2 | Products API | NestJS CRUD for products (`GET /products`, `GET /products/:id`, `POST /products/add`, `PATCH`, `DELETE`) on Postgres, with tags, images, reviews, Swagger, and a seed from dummyjson | done |
| 3 | Product list and detail UI | List with paging, search and sort; detail page with gallery, specs, tags and reviews; light and dark theme | done |
| 4 | Create, edit and delete UI | Create and edit forms with validation, unsaved-changes guard, delete dialog, optimistic delete with a 5-second undo, toasts | done |
| 5 | Image uploads | `POST /uploads` (PNG, JPG or WEBP, at most 2 MB), up to 5 images per product, the first image is the thumbnail | done |
| 6 | Redis cache | Cache-aside, fail-open cache for list and detail reads, invalidated on writes | done |
| 7 | Price range filter | `minPrice` / `maxPrice` filter with the same validation on backend and frontend; the URL holds the list state | done |
| 8 | Next.js and production setup | Frontend on Next.js 16 (standalone); Dockerfiles, `docker-compose.prod.yml` and nginx for an EC2 server | done |
| 9 | Shopping cart | Let shoppers put products in a cart | planned |

## Notes
- 2026-12-04: Roadmap created by `/onboard` from the existing code. Phases 1–8 are already in the code. Phase 9 (shopping cart) is the next phase named by the user; its scope is not defined yet.
