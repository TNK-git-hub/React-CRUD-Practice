# Mission

## Kind of project (greenfield/brownfield)
- Brownfield: an existing repository with project code (a pnpm monorepo with `backend/` in NestJS and `frontend/` in Next.js), imported from `full-s-t-c-2@e73c81b5`.

## Problem
- A practice project for learning full-stack CRUD web development on a product catalog. There is no real customer.
- The catalog is seeded from dummyjson (`https://dummyjson.com/products`) into the project's own Postgres database (`pnpm seed`), and the app works on that data.

## Users
- Shoppers / browsers: list products with paging, search by title or description, filter by a price range, sort by title, price, rating or stock, and open a product's detail page (images, price and discount, stock, specs, tags, reviews).
- Catalog managers: create, edit and delete products, upload up to 5 product images (PNG, JPG or WEBP, at most 2 MB each), and undo a delete from the list within 5 seconds.

## Goals
- Full CRUD works end to end against the real backend: products can be listed, searched, filtered by price, sorted, created, edited and deleted.

## Out of scope
- Authentication, user accounts and roles: every endpoint is public.
- Internationalisation: the UI stays in Vietnamese only.
- Writing reviews: reviews come only from the seed data.

## Sources
- Root `README.md`.
- The existing repository: `package.json`, `pnpm-workspace.yaml`, `docker-compose.yml`, `docker-compose.prod.yml`, `backend/` (all of `src/`, `package.json`, `Dockerfile`, `.env.example`, `nest-cli.json`, `tsconfig.json`) and `frontend/` (all of `src/`, `package.json`, `Dockerfile`, `nginx.conf`, `next.config.ts`, `eslint.config.js`, `postcss.config.mjs`, `tsconfig.json`, `AGENTS.md`).
- `docs/requirements/` holds no requirement files yet (only its `README.md`).
- The user's answers during `/onboard` (2026-12-04): problem, users, goals, out of scope.
