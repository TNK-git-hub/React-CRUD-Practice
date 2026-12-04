# Tech stack

## Languages
- TypeScript: backend `^6.0.3` (target ES2023, CommonJS, strict) and frontend `~5.9.3` (target ES2022, strict).
- Node.js 24 (the `node:24-alpine` Docker images).
- CSS with Tailwind CSS v4.

## Frameworks and libraries
- Backend (`backend/`):
  - NestJS 12 (`@nestjs/common`, `core`, `platform-express`, `config`, `mapped-types`), the HTTP API on Express.
  - TypeORM 1 with `@nestjs/typeorm` 12 and `pg` 8, the ORM for Postgres.
  - `class-validator` and `class-transformer`, which validate and transform the request DTOs (global `ValidationPipe` with `whitelist` and `transform`).
  - `@nestjs/swagger` 12, the API docs at `/docs`.
  - `multer` 2, image uploads to disk (`POST /uploads`).
  - `redis` 6 (node-redis), the cache client.
- Frontend (`frontend/`):
  - Next.js `16.4.6` (App Router, `output: 'standalone'`, React Compiler on). `frontend/AGENTS.md` warns that this version differs from older Next.js; read `node_modules/next/dist/docs/` before writing code.
  - React `^19.2.8`.
  - TanStack Query `^5.104.2` (with devtools), the server state cache, optimistic delete and undo.
  - Tailwind CSS `^4.3.3` through `@tailwindcss/postcss`, with design tokens in `src/styles/index.css` and light and dark themes.
- Why each was chosen: not recorded.

## Data storage
- PostgreSQL 16: tables `products`, `product_images`, `reviews`, `tags` and `product_tags`. The schema is created by TypeORM `synchronize: true`; there are no migrations.
- Redis 8: a cache-aside, fail-open cache for `GET /products` (30 s, list keys versioned on every write) and `GET /products/:id` (60 s). The `X-Cache: HIT|MISS` header shows which one served the request. The app keeps working when Redis is down.
- Local disk: uploaded images go to `backend/uploads/` and are served at `/uploads/*` (a Docker volume in production).

## Infrastructure and deployment
- Local development: Postgres and Redis run in Docker (`docker-compose.yml`, `pnpm db:up`), and the backend (port 3000) and frontend (port 5173) run with `pnpm dev`.
- Production: `docker-compose.prod.yml` (for an EC2 server) runs `postgres`, `redis`, `backend`, `frontend` (Next.js standalone) and `web` (nginx 1.29, the only public port, 80). nginx sends `/api/*` to the backend and everything else to the frontend.
- Configuration: environment variables in `backend/.env` (template `backend/.env.example`), a root `.env` on the server, and `NEXT_PUBLIC_API_URL` at frontend build time. When `NEXT_PUBLIC_API_URL` is not set, the frontend calls `https://dummyjson.com`.

## Tooling
- Package manager: pnpm 12.9.1 workspace (`frontend`, `backend`).
- Run everything in development: `pnpm dev` (or `pnpm dev:be`, `pnpm dev:fe`).
- Database: `pnpm db:up` / `pnpm db:down`; reset to the dummyjson data with `pnpm seed`.
- Build: `pnpm build` (`nest build` and `next build`).
- Lint: `pnpm lint` (ESLint 9 with `eslint-config-next` core-web-vitals and typescript, frontend only).
- Type check (frontend): `pnpm --filter frontend typecheck`.
- Tests: none.
- Formatting: no formatter is configured.

## Constraints
- Docker images are built from the repository root, because they need the workspace `pnpm-lock.yaml`.
- Price bounds (`minPrice`, `maxPrice`) are plain decimal strings with at most 2 decimals, up to 99999999.99, compared exactly with no floats. The same rules run on the backend (`price-bound.validator.ts`) and the frontend (`utils/priceRange.ts`).
- The backend response shape matches dummyjson (for example `meta`, `tags` as strings, `images` as URLs), so the frontend works with either source.
- Redis is a cache only: every cache failure falls back to Postgres.
- Uploads accept only PNG, JPG or WEBP, at most 2 MB each, and are saved under a random file name.
