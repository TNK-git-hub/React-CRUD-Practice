# Feature Verification: Shopping cart

**Plan:** `.claude/context/features/20261204_1645P0700_shopping-cart/plan.md`
**Date:** 2026-12-04 17:26
**Result:** PASS

## 1. Baseline
```
?? .claude/context/constitution/mission.md
?? .claude/context/constitution/roadmap.md
?? .claude/context/constitution/techstack.md
?? .claude/context/features/20261204_1645P0700_shopping-cart/
```

## 2. Checks

| Check | Command | Result | Details |
|-------|---------|--------|---------|
| test | `pnpm -r test` | PASS | passed: 110, failed: 0 (12 test files, frontend only); changed files: none |
| lint | `pnpm lint` | PASS | errors: 0; 7 warnings (`@next/next/no-img-element`: 1 new at `frontend/src/comopnents/Cart/CartLine.tsx:88`, the rest in existing files incl. 1 `import/no-anonymous-default-export`); changed files: none |
| build | `pnpm build` | PASS | errors: 0; backend `nest build` done; `next build` passed type check and built route `/cart` (static); changed files: none |

Also run for Definition of Done item 2: `pnpm --filter frontend typecheck` exited 0, changed files: none.

## 3. Traceability
```
mode: after-code
feature: .claude/context/features/20261204_1645P0700_shopping-cart
OK: 321 links
GAPS: none
```

## 4. Definition of Done

| Item | Met | Evidence |
|------|-----|----------|
| Every AC test in section 4 passes: `pnpm -r test` exits 0, with each test name starting with its AC ID | yes | test check PASS (110 passed); all 12 test files opened, every `it`/`it.each` name starts with `AC-n:` |
| `pnpm build`, `pnpm lint` and `pnpm --filter frontend typecheck` exit 0 | yes | build PASS, lint PASS (0 errors), typecheck exit 0 |
| NFR-6 (and the browser part of NFR-2) checked manually by the user before Accept, and recorded in `verify.md` | yes | The user confirmed at Accept (2026-12-04): on the local setup `/cart` with 20 lines showed all prices within 2 s, and the cart was the same after a reload and after closing and reopening the tab. Skeleton part automated in `frontend/src/views/Cart.test.tsx` (AC-31) |
| No file outside the tasks' Files changed since the Baseline; nothing under `backend/` changed | yes | `git status --porcelain -uall`: every changed file outside `.claude/` is in the Files of T-1 to T-7; nothing under `backend/` |
| Every task in `tasks.md` has Status `Done` | yes | T-1 to T-7 are `Done` |
| The user is told that `roadmap.md` phase 8 can be updated | yes | Told at Accept (2026-12-04); `roadmap.md` left unchanged until the user asks |

## 5. Files outside tasks
None.

## 6. Findings
1. **Resolved at Accept:** NFR-6 manual check and the browser part of NFR-2 passed (user, 2026-12-04). Was open: (plan sections 4 and 8): before Accept, the user puts 20 product ids in `localStorage` `cart`, opens `/cart` with DevTools Network and confirms all 20 lines show prices within 2 s, then reloads and closes/reopens the tab and confirms the cart is the same; the result is recorded here.
2. **Resolved at Accept:** roadmap note given. Was open: (plan section 6): at Accept, tell the user that `roadmap.md` phase 8 (Cart) can move to `done`; the constitution changes only if the user asks.
3. **Some test names cite a different AC than what they test** (`frontend/src/cart/cartStore.test.ts`): `canAdd`/`validateQuantity` tests named `AC-1:`, several `setQuantity`/`removeLine` tests `AC-22:`. Meets the naming rule; suggested fix (minor): rename to the AC they test.
4. **New lint warning** (`frontend/src/comopnents/Cart/CartLine.tsx:88`, `@next/next/no-img-element`): warning only; existing components use `<img>` the same way. Optional: `next/image`.

Earlier run (2026-12-04 17:23, FAIL): the build type error at `frontend/src/cart/cartFlow.test.tsx:126` and the missing typecheck run are fixed (T-6 rerun).
