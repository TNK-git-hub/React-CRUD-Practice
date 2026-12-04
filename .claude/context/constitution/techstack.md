# Tech stack

## Languages
- TypeScript: backend `^6.0.3` (`backend/package.json`), frontend `~5.9.3` (`frontend/package.json`).
- Node.js 24 (`node:24-alpine` in `backend/Dockerfile` and `frontend/Dockerfile`).

## Frameworks and libraries
- pnpm `12.9.1` workspace with two packages, `frontend` and `backend` (root `package.json`, `pnpm-workspace.yaml`).
- Backend: NestJS `^12.1.2` (`@nestjs/common`, `core`, `platform-express`, `config`), `@nestjs/typeorm` `^12.0.2` with TypeORM `^1.1.1` and `pg` `^8.23.1`, `@nestjs/swagger` `^12.0.2` (API docs at `/docs`), `class-validator` `^0.15.1` and `class-transformer` `^0.5.1` (request validation), `multer` `^2.5.0` (image upload), `redis` `^6.3.0` (cache client).
- Frontend: Next.js `16.4.6` (App Router, `output: 'standalone'`, React Compiler via `babel-plugin-react-compiler` `^1.0.0`), React `^19.2.8`, `@tanstack/react-query` `^5.104.2` (server state and cache), Tailwind CSS `^4.3.3` (via `@tailwindcss/postcss`).

## Data storage
- PostgreSQL 16 (`postgres:16` in the compose files): tables `products`, `product_images`, `reviews`, `tags`, `product_tags`; schema created by TypeORM `synchronize: true` (`backend/src/app.module.ts`).
- Redis 8 (`redis:8-alpine`): cache only, fail-open (when Redis is down the app reads Postgres); product detail cached 60 s, list pages 30 s with a version key (`backend/src/products/products.service.ts`). Not persisted in production.
- Uploaded images: files on disk in `backend/uploads/` (PNG, JPG, WEBP, at most 2 MB), served at `/uploads`; a Docker volume `uploads` in production.
- Seed data: `pnpm seed` resets the database from `https://dummyjson.com/products?limit=0` (`backend/src/seed.ts`).

## Infrastructure and deployment
- Local: `docker-compose.yml` runs Postgres and Redis on `127.0.0.1`; backend (port 3000) and frontend (port 5173) run with `pnpm dev`. Settings in `backend/.env` (from `backend/.env.example`).
- Production: `docker-compose.prod.yml` on an EC2 server (see `docs/deploy-ec2.md`): services `postgres`, `redis`, `backend`, `frontend` (Next.js standalone) and `web` (nginx `1.29-alpine`, the only public port, 80). nginx sends `/api/*` to the backend (prefix removed) and everything else to the frontend (`frontend/nginx.conf`). The frontend's API base URL is `NEXT_PUBLIC_API_URL`, set at build time.

## Tooling
- Package manager and scripts: pnpm (root `package.json`).
- Build: `pnpm build` (runs `nest build` in `backend` and `next build` in `frontend`).
- Lint (check-only): `pnpm lint` (runs `eslint .` in `frontend`; the backend has no lint script).
- Type check: `pnpm --filter frontend typecheck` (`next typegen && tsc --noEmit`).
- Test: Vitest in both packages (chosen 2026-12-04; not installed yet; the first feature plan adds it as a setup task, with a `test` script in each package). Planned commands: `pnpm -r test` (each package script runs `vitest run`).
- Test one file (planned): `pnpm --filter <frontend|backend> exec vitest run <path/to/file>`.
- Format (check-only): Not set; the project has no formatter.
- Run locally: `pnpm db:up` (Postgres + Redis), `pnpm dev` (both apps), `pnpm seed` (reset data).

## Constraints
- Keep the current stack: NestJS + TypeORM + PostgreSQL + Redis on the backend, Next.js + TanStack Query + Tailwind CSS on the frontend; no framework swaps.
- User-facing text in the UI stays in Vietnamese.
