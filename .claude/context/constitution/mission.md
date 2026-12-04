# Mission

## Kind of project (greenfield/brownfield)
- Brownfield: an existing repository with project code (a pnpm monorepo with a NestJS backend in `backend/` and a Next.js frontend in `frontend/`).

## Problem
- Shop staff need one place to manage the product catalog: find products (search by title or description, filter by price range, sort, page through the list), see a product's full details and reviews, and create, edit, or delete products, including their images.

## Users
- Shop staff (catalog admins): browse and search the catalog, open a product's details, add new products with images, edit existing products, and delete products (with a 5-second undo from the list).
- Shoppers (anonymous visitors, no login): browse products and keep a shopping cart in their browser (added 2026-12-04 at the user's request, for the shopping cart feature).

## Goals
- New features are delivered through Spec-Driven Development: spec → plan → tests → code, with every requirement traceable to its tests and tasks.

## Out of scope
- User accounts, login, roles, and permissions.
- Database migrations: the schema stays managed by TypeORM `synchronize: true`.

## Sources
- The existing repository, read with the `codebase-scan` skill: `package.json`, `pnpm-workspace.yaml`, `docker-compose.yml`, `docker-compose.prod.yml`, `backend/` (manifest, Dockerfile, `.env.example`, `src/**`), `frontend/` (manifest, Dockerfile, `nginx.conf`, configs, `src/**`).
- `README.md` at the repository root.
- `docs/requirements/` holds no requirement files (only its `README.md`).
- Answers from the user during `/onboard` (2026-12-04): purpose (admin catalog tool), goals, out of scope.
