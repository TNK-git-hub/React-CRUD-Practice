# Feature Plan: Shopping cart

**Status:** Implemented
**Owner:** khanh
**Created:** 2026-12-04
**Spec:** `.claude/context/features/20261204_1645P0700_shopping-cart/spec.md`

## 1. Technical approach
- **Frontend only.** The cart lives in the browser (spec FR-1, NFR-1); the backend and database are not touched. Product data comes from the existing `GET /products/:id` (through `getProductById` in `frontend/src/api/productsQuerParam.ts`) and the list data the cards already have.
- **Cart store + `useSyncExternalStore`.** A plain TypeScript module `frontend/src/cart/cartStore.ts` holds the pure cart rules (parse, add, set quantity, remove, count) and a store created by `createCartStore(storage, events)` that reads and writes `localStorage` key `cart` and listens to the window `storage` event for changes made in other tabs (FR-1, AC-32). React components read it with React's `useSyncExternalStore` through a `useCart` hook. No new runtime library. The rules can be unit-tested without React. Tests set or reset the app-wide store with a test-only function `resetCartStoreForTests` (section 3.1).
  - Rejected: React Context with `useState` in `providers.tsx` (cross-tab sync and storage logic would live inside a component and be harder to test); Zustand (adds a library; `techstack.md` → Constraints says keep the current stack).
- **Money in cents.** `frontend/src/cart/money.ts` converts prices to integer cents (`Math.round(price * 100)`), multiplies by the quantity, sums in integers, and formats with `toLocaleString('en-US')` and a `$` prefix (FR-7).
- **Texts in one module.** `frontend/src/cart/cartTexts.ts` holds every FR-13 text (T-1 to T-15) as a constant or a function, so components and tests use the same strings (NFR-3).
- **Toasts reuse the existing toast.** `ToastData` in `frontend/src/comopnents/Toast.tsx` gets a new kind `info` with a `message`; the existing `useToast()` and the 4 s auto-hide in `providers.tsx` are reused unchanged.
- **Cart page.** `/cart` (`frontend/src/app/cart/page.tsx` → `frontend/src/views/Cart.tsx`) loads all line products in parallel with TanStack Query `useQueries` (`staleTime: 0`, so the current price is fetched on every open, AC-17). Each line renders `CartLine`.
- **Same pages as staff.** The quick-add button is added to `ProductCard` outside its `<Link>` (like `CardMenu`), the add form to `ProductDetail`, and the badge to `Header`.
- **Tests.** Vitest with `@testing-library/react`, `@testing-library/user-event`, `@testing-library/jest-dom` and `jsdom` in `frontend` only. `fetch` is mocked with `vi.spyOn`; `localStorage` is jsdom's. Each test file imports `describe`, `it`, `expect`, `vi` from `vitest` (no globals).
- **Deviation from the constitution (named):** `techstack.md` → Tooling plans Vitest "in both packages". This feature adds it to `frontend` only (user's choice, 2026-12-04); the backend gets Vitest with its first backend feature. The root `test` script `pnpm -r test` runs only packages that have a `test` script, so it works with frontend only.

## 2. Scope of change
From the `codebase-scan` result (scope: cart, localStorage, toast, header, product card, product detail, price, stock, minimumOrderQuantity). No cart or `localStorage` code and no tests exist today.

Create:
- `frontend/vitest.config.ts` — Vitest config: `environment: 'jsdom'`, `@vitejs/plugin-react`, `setupFiles: ['./vitest.setup.ts']`, `passWithNoTests: true`.
- `frontend/vitest.setup.ts` — imports `@testing-library/jest-dom/vitest`; after each test: `cleanup()`, `localStorage.clear()`, `vi.restoreAllMocks()`, and (added by T-3, which creates the function) `resetCartStoreForTests()`.
- `frontend/src/cart/cartStore.ts` — cart types, pure rules, `createCartStore`, the app-wide `cartStore`, `resetCartStoreForTests`.
- `frontend/src/cart/money.ts` — cents and `$` formatting.
- `frontend/src/cart/cartTexts.ts` — FR-13 texts.
- `frontend/src/hooks/useCart.ts` — React hook over `cartStore`.
- `frontend/src/comopnents/Cart/CartBadge.tsx` — header cart icon + bubble.
- `frontend/src/comopnents/Cart/AddToCart.tsx` — quantity input + button on the detail page.
- `frontend/src/comopnents/Cart/QuickAddButton.tsx` — quick add on a list card.
- `frontend/src/comopnents/Cart/CartLine.tsx` — one line of `/cart`.
- `frontend/src/views/Cart.tsx` — the cart page view.
- `frontend/src/app/cart/page.tsx` — route `/cart`.
- Tests: `frontend/src/cart/cartStore.test.ts`, `frontend/src/cart/money.test.ts`, `frontend/src/cart/cartTexts.test.ts`, `frontend/src/comopnents/Toast.test.tsx`, `frontend/src/comopnents/Cart/CartBadge.test.tsx`, `frontend/src/comopnents/Cart/AddToCart.test.tsx`, `frontend/src/comopnents/Cart/QuickAddButton.test.tsx`, `frontend/src/comopnents/Header.test.tsx`, `frontend/src/comopnents/ProductListPageCom/ProductCard.test.tsx`, `frontend/src/views/ProductDetail.test.tsx`, `frontend/src/views/Cart.test.tsx`, `frontend/src/cart/cartFlow.test.tsx`.

Change:
- `package.json` (root) — add script `"test": "pnpm -r test"`.
- `frontend/package.json` — add script `"test": "vitest run"` and devDependencies `vitest`, `@vitejs/plugin-react`, `jsdom`, `@testing-library/react`, `@testing-library/user-event`, `@testing-library/jest-dom`.
- `frontend/tsconfig.json` — add `"vitest.setup.ts"` to `include`, so the jest-dom matcher types reach the test files under `src/` for `tsc --noEmit` and `next build`.
- `pnpm-lock.yaml` — updated by `pnpm install` for the new devDependencies.
- `frontend/src/comopnents/Toast.tsx` — new `ToastData` kind `info`.
- `frontend/src/comopnents/Header.tsx` — renders `CartBadge`.
- `frontend/src/comopnents/ProductListPageCom/ProductCard.tsx` — renders `QuickAddButton` outside the card `<Link>`.
- `frontend/src/views/ProductDetail.tsx` — renders `AddToCart` below `StockStatus`.

Not changed: everything under `backend/`, `docker-compose*.yml`, `frontend/src/app/providers.tsx`, `frontend/src/api/*`, `frontend/src/hooks/useToast.ts`, `frontend/src/types/product.ts`.

## 3. Interfaces and contracts

### 3.1 `frontend/src/cart/cartStore.ts`
```ts
export const CART_KEY = 'cart';            // localStorage key
export const MAX_LINES = 50;

export interface CartLine { productId: number; quantity: number }   // both integers >= 1
export interface StockInfo { stock: number; minimumOrderQuantity: number }

// FR-12: null / not JSON / not an array -> []; drops a line that is not an object or whose
// productId or quantity is not a positive integer; merges duplicate productIds at the place of
// the first (quantities summed); keeps only the first MAX_LINES lines (assumption A-3).
export function parseCart(raw: string | null): CartLine[];

// FR-2: stock >= minimumOrderQuantity && stock > 0
export function canAdd(p: StockInfo): boolean;

// FR-2/FR-3/FR-8: input trimmed; returns the integer when it is digits only and
// minimumOrderQuantity <= n <= stock, else null ("", "2.5", "abc", "-1", out of range -> null)
export function validateQuantity(input: string, p: StockInfo): number | null;

// FR-5. Never mutates `lines`; returns a new array when it changes, the same array when not.
export type AddResult =
  | { kind: 'added'; lines: CartLine[] }                       // toast T-1
  | { kind: 'capped'; lines: CartLine[]; stock: number }       // toast T-2, line set to stock
  | { kind: 'at-stock'; lines: CartLine[]; stock: number }     // toast T-3, lines unchanged
  | { kind: 'full'; lines: CartLine[] };                       // toast T-9, lines unchanged
// Throws RangeError when canAdd(p) is false or n is not an integer >= 1 (callers disable the
// button in those cases). Product not in the cart: 'full' if lines.length >= MAX_LINES; else a
// new line at the end with min(n, stock) -> 'added' when n <= stock, 'capped' when n > stock.
// Product in the cart: as in spec FR-5.
export function addToCart(lines: CartLine[], productId: number, n: number, p: StockInfo): AddResult;

// Unknown productId -> the same array, unchanged. quantity not an integer >= 1 -> RangeError.
// Range against stock/minimum is NOT checked here (the caller uses validateQuantity first).
export function setQuantity(lines: CartLine[], productId: number, quantity: number): CartLine[];
export function removeLine(lines: CartLine[], productId: number): CartLine[];  // unknown id -> same array
export function cartCount(lines: CartLine[]): number;          // sum of quantities

type Storage_ = Pick<Storage, 'getItem' | 'setItem'>;
type Events_ = Pick<Window, 'addEventListener' | 'removeEventListener'>;
export interface CartStore {
  getSnapshot(): CartLine[];          // same array reference until the cart changes
  getServerSnapshot(): CartLine[];    // always the same empty array
  subscribe(listener: () => void): () => void;
  add(productId: number, n: number, p: StockInfo): AddResult;   // addToCart on the current lines
  setQuantity(productId: number, quantity: number): void;       // setQuantity rules above
  remove(productId: number): void;
  clear(): void;                      // lines = [], writes "[]", notifies listeners
}
// Reads storage.getItem(CART_KEY) once on creation (parseCart). After every change (when the
// lines array changes) writes JSON.stringify(lines) with setItem(CART_KEY, ...) and notifies
// every listener. A throwing getItem/setItem is caught: the cart keeps working in memory, no
// message (assumption A-1). On a window `storage` event with key === CART_KEY (or key === null)
// it re-parses event.newValue and notifies listeners (FR-1 cross-tab, AC-32).
export function createCartStore(storage: Storage_ | null, events: Events_ | null): CartStore;

// App-wide instance: (window.localStorage, window) in the browser; (null, null) on the server.
export const cartStore: CartStore;

// Test only (called by tests and by vitest.setup.ts after each test). raw === undefined:
// re-reads window.localStorage; raw === null: removes the key; a string: writes it to
// localStorage first. Then reloads the app-wide store's lines with parseCart and notifies
// its listeners. Not called by app code.
export function resetCartStoreForTests(raw?: string | null): void;
```

### 3.2 `frontend/src/cart/money.ts`
```ts
export function toCents(price: number): number;                     // Math.round(price * 100)
export function lineTotalCents(price: number, quantity: number): number; // toCents(price) * quantity
export function formatCents(cents: number): string;                 // 4028 -> "$40.28", 123450 -> "$1,234.50"
```

### 3.3 `frontend/src/cart/cartTexts.ts` (spec FR-13)
```ts
export const T = {
  added: (n: number, title: string) => `Đã thêm ${n} × ${title} vào giỏ`,      // T-1
  capped: (stock: number) => `Đã giới hạn theo tồn kho: còn ${stock} sản phẩm`, // T-2
  atStock: (stock: number) => `Giỏ đã có tối đa ${stock} sản phẩm`,          // T-3
  outOfStock: 'Hết hàng',                                                    // T-4
  quantityError: (min: number, stock: number) => `Số lượng phải là số nguyên từ ${min} đến ${stock}`, // T-5
  stockWarning: (stock: number) => `Chỉ còn ${stock} sản phẩm`,              // T-6
  minWarning: (min: number) => `Tối thiểu ${min} sản phẩm`,                  // T-7
  empty: 'Giỏ hàng trống', continueShopping: 'Tiếp tục mua sắm',             // T-8
  full: 'Giỏ hàng đã đủ 50 sản phẩm',                                        // T-9 (assumption A-2)
  unavailable: 'Sản phẩm không còn tồn tại',                                 // T-10
  cartTitle: 'Giỏ hàng',                                                     // T-11
  grandTotal: 'Tổng cộng',                                                   // T-12
  quantityLabel: 'Số lượng',                                                 // T-13
  loadError: 'Không tải được sản phẩm',                                      // T-14
  retry: 'Thử lại',                                                          // T-15
  addButton: 'Thêm vào giỏ', removeButton: 'Xoá', clearButton: 'Xoá giỏ hàng', // buttons
} as const;
```

### 3.4 `frontend/src/hooks/useCart.ts`
```ts
export function useCart(): {
  lines: CartLine[]; count: number;                       // count = cartCount(lines)
  add(productId: number, n: number, p: StockInfo): AddResult;
  setQuantity(productId: number, quantity: number): void;
  remove(productId: number): void;
  clear(): void;
};  // useSyncExternalStore(cartStore.subscribe, cartStore.getSnapshot, cartStore.getServerSnapshot)
```
Toast from an `AddResult` (shared by `AddToCart` and `QuickAddButton`): `added` → `T.added(n, title)`, `capped` → `T.capped(stock)`, `at-stock` → `T.atStock(stock)`, `full` → `T.full`, shown with `showToast({ kind: 'info', message })`, where `showToast = useToast()`.

### 3.5 Toast (existing modules)
- `frontend/src/hooks/useToast.ts` (unchanged): `export const ToastContext: React.Context<(toast: ToastData) => void>`; `export function useToast(): (toast: ToastData) => void`. Tests provide it with `<ToastContext value={showToast}>` where `showToast = vi.fn()`.
- `frontend/src/comopnents/Toast.tsx`: `export type ToastData = … | { kind: 'info'; message: string }`; default export `Toast({ toast, onClose }: { toast: ToastData; onClose: () => void })`. The `info` kind renders `role="status"`, the existing surface box and check icon, and the message text only. The `created`, `deleted` and `error` kinds stay as they are.

### 3.6 Components
| Component | Props | Renders / behaviour |
|-----------|-------|---------------------|
| `CartBadge` (default export) | none | `<Link href="/cart" aria-label={T.cartTitle}>` with a cart icon; when `count > 0` a `<span data-testid="cart-badge-count">{count}</span>`; nothing else when the cart is empty (FR-6). |
| `AddToCart` (default export) | `{ product: Product }` | When `canAdd(product)` is false: disabled button `T.addButton` and text `T.outOfStock`. Else: `<input id="cart-quantity" aria-label={T.quantityLabel} inputMode="numeric">` (default `String(product.minimumOrderQuantity)`), error `T.quantityError(min, stock)` under it while `validateQuantity` returns null, button `T.addButton` disabled while invalid; click → `useCart().add(product.id, n, product)` + toast (3.4). |
| `QuickAddButton` (default export) | `{ product: ProductSummary }` | `<button>` `T.addButton`, disabled when `canAdd(product)` is false; click → `useCart().add(product.id, product.minimumOrderQuantity, product)` + toast (3.4). |
| `CartLine` (default export) | `{ line: CartLine; query: { status: 'pending' \| 'error' \| 'success'; data?: Product; error: Error \| null; refetch: () => void } }` | Calls `useCart()` itself for `setQuantity` and `remove` (tests read the store; no callback props). pending → `<div data-testid="cart-line-skeleton">`; error that is an `ApiError` with `status === 404` → `T.unavailable` + button `T.removeButton`; any other error → `T.loadError`, button `T.retry` (calls `query.refetch`), button `T.removeButton`; success → `<img src={thumbnail}>`, `<Link href={'/products/' + id}>{title}</Link>`, unit price `formatCents(toCents(price))`, `<input aria-label={T.quantityLabel}>` (on blur or Enter: `validateQuantity` → `setQuantity(id, n)`, else shows `T.quantityError(min, stock)` and keeps the stored quantity), line total `formatCents(lineTotalCents(price, quantity))`, `T.stockWarning(stock)` when quantity > stock, `T.minWarning(min)` when quantity < min, button `T.removeButton`. |
| `Cart` view (default export, `'use client'`) | none | Heading `T.cartTitle`. Empty cart → `T.empty` + `<Link href="/">{T.continueShopping}</Link>`. Else `useQueries({ queries: lines.map(l => ({ queryKey: productKeys.detail(l.productId), queryFn: () => getProductById(l.productId), staleTime: 0 })) })`, a `CartLine` per line in cart order, `T.grandTotal` + `<span data-testid="cart-grand-total">` = `formatCents` of the sum of the line totals of the lines with status `success`, and button `T.clearButton` (no confirmation, assumption A-4). |
| `app/cart/page.tsx` | — | `export default function Page() { return <Cart /> }`. |

### 3.7 Existing types and modules used (unchanged)
- `frontend/src/types/product.ts`: `Product` and `ProductSummary` both have `id: number`, `title: string`, `price: number`, `thumbnail: string | null`, `stock: number`, `minimumOrderQuantity: number` (the fields this feature uses); `Product` also has `images: string[]`, `tags: string[]`, `reviews: Review[]`, `meta: { barcode, qrCode, createdAt, updatedAt }`.
- `frontend/src/api/client.ts`: `class ApiError extends Error { status: number; path: string; errors?: Record<string, string> }`; `apiFetch` throws it for every non-2xx response. A 404 is `error instanceof ApiError && error.status === 404`. `BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'https://dummyjson.com'`.
- `frontend/src/api/productsQuerParam.ts`: `getProductById(id)` fetches `${BASE_URL}/products/${id}` with no options (method GET); `getProducts(query)` fetches `${BASE_URL}/products?${params}`.
- `frontend/src/api/queryKeys.ts`: `productKeys.detail(id) = ['products', 'detail', String(id)]`.
- **AC-29 request check:** for every call of the mocked `fetch`, the method is GET (no `method`, or `'GET'`), and the URL's path after `BASE_URL` matches `^/products(\?.*)?$` or `^/products/\d+$`. No call sets `credentials` or a `Cookie`/`Authorization` header.

### 3.8 Test helpers (in each test file, no shared helper file)
- Render wrapper: `QueryClientProvider` with a new `QueryClient({ defaultOptions: { queries: { retry: false } } })` and `<ToastContext value={showToast}>` with `showToast = vi.fn()`.
- Seeding the cart: `resetCartStoreForTests(JSON.stringify([...lines]))` before rendering; `vitest.setup.ts` resets it after each test.
- `next/navigation` mocked with `vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }), useParams: () => ({ id: '7' }), usePathname: () => '/' }))` where a component calls them.
- `fetch` mocked with `vi.spyOn(globalThis, 'fetch')`, returning `new Response(JSON.stringify(product), { status: 200 })`, `new Response('{}', { status: 404 })` or `new Response('{}', { status: 500 })`.

## 4. Test strategy

| AC | Test level | Test file | Test data / mocks | Command |
|----|------------|-----------|-------------------|---------|
| AC-1 | unit | `frontend/src/cart/cartStore.test.ts` | in-memory storage; add product 7 qty 2; also a storage whose `setItem` throws: the line stays in memory (A-1) | `pnpm --filter frontend exec vitest run src/cart/cartStore.test.ts` |
| AC-2 | integration | `frontend/src/comopnents/Cart/AddToCart.test.tsx`, `frontend/src/views/ProductDetail.test.tsx` | product min 3, stock 10; detail page with fetch → that product | `pnpm --filter frontend exec vitest run src/comopnents/Cart/AddToCart.test.tsx`; `pnpm --filter frontend exec vitest run src/views/ProductDetail.test.tsx` |
| AC-3 | integration | `frontend/src/comopnents/Cart/AddToCart.test.tsx` | product min 3, stock 10; inputs 2, 11, 2.5, "" | `pnpm --filter frontend exec vitest run src/comopnents/Cart/AddToCart.test.tsx` |
| AC-4 | integration | `frontend/src/comopnents/Cart/AddToCart.test.tsx` | products stock 0; stock 2 + min 3 | `pnpm --filter frontend exec vitest run src/comopnents/Cart/AddToCart.test.tsx` |
| AC-5 | integration | `frontend/src/comopnents/Cart/QuickAddButton.test.tsx` | summary stock 0 | `pnpm --filter frontend exec vitest run src/comopnents/Cart/QuickAddButton.test.tsx` |
| AC-6 | integration | `frontend/src/comopnents/Cart/AddToCart.test.tsx`, `frontend/src/comopnents/Toast.test.tsx` | "Lamp", min 2, stock 5; `showToast` spy; `info` toast render | `pnpm --filter frontend exec vitest run src/comopnents/Cart/AddToCart.test.tsx`; `pnpm --filter frontend exec vitest run src/comopnents/Toast.test.tsx` |
| AC-7 | integration | `frontend/src/comopnents/Cart/QuickAddButton.test.tsx`, `frontend/src/comopnents/ProductListPageCom/ProductCard.test.tsx` | summary min 2, stock 5; `showToast` spy; card renders the button outside its link | `pnpm --filter frontend exec vitest run src/comopnents/Cart/QuickAddButton.test.tsx`; `pnpm --filter frontend exec vitest run src/comopnents/ProductListPageCom/ProductCard.test.tsx` |
| AC-8 | unit + integration | `frontend/src/cart/cartStore.test.ts`, `frontend/src/comopnents/Cart/AddToCart.test.tsx` | line qty 3, stock 5, add 4 | `pnpm --filter frontend exec vitest run src/cart/cartStore.test.ts`; `pnpm --filter frontend exec vitest run src/comopnents/Cart/AddToCart.test.tsx` |
| AC-9 | unit + integration | `frontend/src/cart/cartStore.test.ts`, `frontend/src/comopnents/Cart/AddToCart.test.tsx` | line qty 5, stock 5 | `pnpm --filter frontend exec vitest run src/cart/cartStore.test.ts`; `pnpm --filter frontend exec vitest run src/comopnents/Cart/AddToCart.test.tsx` |
| AC-10 | unit + integration | `frontend/src/cart/cartStore.test.ts`, `frontend/src/comopnents/Cart/QuickAddButton.test.tsx` | 50 lines (ids 1-50), add id 51 | `pnpm --filter frontend exec vitest run src/cart/cartStore.test.ts`; `pnpm --filter frontend exec vitest run src/comopnents/Cart/QuickAddButton.test.tsx` |
| AC-11 | integration | `frontend/src/comopnents/Cart/CartBadge.test.tsx`, `frontend/src/comopnents/Header.test.tsx` | empty cart; `Header` with `theme="light"` | `pnpm --filter frontend exec vitest run src/comopnents/Cart/CartBadge.test.tsx`; `pnpm --filter frontend exec vitest run src/comopnents/Header.test.tsx` |
| AC-12 | integration | `frontend/src/comopnents/Cart/CartBadge.test.tsx` | lines qty 2 and 3 | `pnpm --filter frontend exec vitest run src/comopnents/Cart/CartBadge.test.tsx` |
| AC-13 | integration | `frontend/src/comopnents/Cart/CartBadge.test.tsx` | badge 5; click the `AddToCart` button (qty 1, min 1) and the `QuickAddButton` (min 1), both rendered next to the badge | `pnpm --filter frontend exec vitest run src/comopnents/Cart/CartBadge.test.tsx` |
| AC-14 | integration | `frontend/src/views/Cart.test.tsx` | line id 7 qty 2; fetch → Lamp, 19.99, thumbnail U | `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-15 | unit + integration | `frontend/src/cart/money.test.ts`, `frontend/src/views/Cart.test.tsx` | 19.99 × 2, 0.10 × 3 | `pnpm --filter frontend exec vitest run src/cart/money.test.ts`; `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-16 | unit + integration | `frontend/src/cart/money.test.ts`, `frontend/src/views/Cart.test.tsx` | 1234.5 × 1 | `pnpm --filter frontend exec vitest run src/cart/money.test.ts`; `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-17 | integration | `frontend/src/views/Cart.test.tsx` | query cache pre-filled with price 10; fetch returns 12 | `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-18 | integration | `frontend/src/views/Cart.test.tsx` | empty cart | `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-19 | integration | `frontend/src/views/Cart.test.tsx` | line qty 2; product min 2, stock 6, price 10; type 4 + Enter | `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-20 | integration | `frontend/src/views/Cart.test.tsx` | same line; type 7, 1, 2.5 + blur | `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-21 | integration | `frontend/src/views/Cart.test.tsx` | lines (qty 2, price 10), (qty 3, price 1); badge rendered too | `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-22 | unit + integration | `frontend/src/cart/cartStore.test.ts`, `frontend/src/views/Cart.test.tsx` | 2 lines, clear | `pnpm --filter frontend exec vitest run src/cart/cartStore.test.ts`; `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-23 | integration | `frontend/src/views/Cart.test.tsx` | fetch → 404 for one line | `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-24 | integration | `frontend/src/views/Cart.test.tsx` | line qty 8; product stock 5 | `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-25 | integration | `frontend/src/views/Cart.test.tsx` | line qty 2; product min 3 | `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-26 | unit | `frontend/src/cart/cartStore.test.ts` | store A writes; new store B on the same storage | `pnpm --filter frontend exec vitest run src/cart/cartStore.test.ts` |
| AC-27 | unit | `frontend/src/cart/cartStore.test.ts` | raw `"not json"`, `'{"a":1}'` | `pnpm --filter frontend exec vitest run src/cart/cartStore.test.ts` |
| AC-28 | unit | `frontend/src/cart/cartStore.test.ts` | the AC-28 JSON | `pnpm --filter frontend exec vitest run src/cart/cartStore.test.ts` |
| AC-29 | integration | `frontend/src/cart/cartFlow.test.tsx` | fetch spy (section 3.7 check); detail add, card add, change, remove, clear | `pnpm --filter frontend exec vitest run src/cart/cartFlow.test.tsx` |
| AC-30 | unit + integration | `frontend/src/cart/cartTexts.test.ts`, `frontend/src/cart/cartFlow.test.tsx` | `T` equals the FR-13 table; every visible text and accessible name of each cart screen is a `T` text | `pnpm --filter frontend exec vitest run src/cart/cartTexts.test.ts`; `pnpm --filter frontend exec vitest run src/cart/cartFlow.test.tsx` |
| AC-31 | integration + manual | `frontend/src/views/Cart.test.tsx` | skeleton while fetch is pending; timing: manual, see NFR-6 | `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-32 | unit + integration | `frontend/src/cart/cartStore.test.ts`, `frontend/src/comopnents/Cart/CartBadge.test.tsx`, `frontend/src/views/Cart.test.tsx` | `window.dispatchEvent(new StorageEvent('storage', { key: 'cart', newValue }))`; badge and `/cart` update | `pnpm --filter frontend exec vitest run src/cart/cartStore.test.ts`; `pnpm --filter frontend exec vitest run src/comopnents/Cart/CartBadge.test.tsx`; `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |
| AC-33 | integration | `frontend/src/views/Cart.test.tsx` | fetch → 500, then 200 after `Thử lại` | `pnpm --filter frontend exec vitest run src/views/Cart.test.tsx` |

How each NFR is checked:
- **NFR-1:** AC-29 (only `GET /products` and `GET /products/:id` are requested); the verifier checks that no file under `backend/` changed since the Baseline.
- **NFR-2:** AC-26 (a new store on the same storage reads the same lines); in the browser by the manual check below (reload, close and reopen the tab).
- **NFR-3:** AC-30 (`T` equals FR-13; every visible text is a `T` text), plus the exact texts in AC-3, AC-6, AC-8, AC-9, AC-14, AC-18, AC-20, AC-23–AC-25, AC-33.
- **NFR-4:** AC-29 (no credentials, cookie or auth header; every action works).
- **NFR-5:** AC-27, AC-28.
- **NFR-6:** manual check by the user in `/feature-implement`, after the verifier's PASS and before Accept, on the local setup (`pnpm db:up`, `pnpm seed`, `pnpm dev`): put 20 product ids in `localStorage` `cart`, open `/cart` with the browser DevTools Network panel, and confirm all 20 lines show their prices within 2 s; then reload, and close and reopen the tab, and confirm the cart is the same (NFR-2). The result is written in `verify.md`. The skeleton part is automated in AC-31.

## 5. Traceability

| Requirement | Tasks | Test files |
|-------------|-------|------------|
| US-1 | T-2, T-3, T-4, T-5 | `frontend/src/comopnents/Cart/AddToCart.test.tsx`, `frontend/src/views/ProductDetail.test.tsx` |
| US-2 | T-2, T-3, T-4, T-5 | `frontend/src/comopnents/Cart/QuickAddButton.test.tsx`, `frontend/src/comopnents/ProductListPageCom/ProductCard.test.tsx` |
| US-3 | T-4, T-5 | `frontend/src/comopnents/Cart/CartBadge.test.tsx`, `frontend/src/comopnents/Header.test.tsx` |
| US-4 | T-6, T-7 | `frontend/src/views/Cart.test.tsx` |
| US-5 | T-6, T-7 | `frontend/src/views/Cart.test.tsx` |
| US-6 | T-2, T-3 | `frontend/src/cart/cartStore.test.ts` |
| FR-1 | T-2, T-3, T-4, T-5, T-6, T-7 | `frontend/src/cart/cartStore.test.ts`, `frontend/src/comopnents/Cart/CartBadge.test.tsx`, `frontend/src/views/Cart.test.tsx` |
| FR-2 | T-2, T-3, T-4, T-5 | `frontend/src/cart/cartStore.test.ts`, `frontend/src/comopnents/Cart/AddToCart.test.tsx` |
| FR-3 | T-4, T-5 | `frontend/src/comopnents/Cart/AddToCart.test.tsx`, `frontend/src/views/ProductDetail.test.tsx` |
| FR-4 | T-4, T-5 | `frontend/src/comopnents/Cart/QuickAddButton.test.tsx`, `frontend/src/comopnents/ProductListPageCom/ProductCard.test.tsx` |
| FR-5 | T-2, T-3, T-4, T-5 | `frontend/src/cart/cartStore.test.ts`, `frontend/src/comopnents/Cart/AddToCart.test.tsx`, `frontend/src/comopnents/Cart/QuickAddButton.test.tsx`, `frontend/src/comopnents/Toast.test.tsx` |
| FR-6 | T-4, T-5 | `frontend/src/comopnents/Cart/CartBadge.test.tsx`, `frontend/src/comopnents/Header.test.tsx` |
| FR-7 | T-2, T-3, T-6, T-7 | `frontend/src/cart/money.test.ts`, `frontend/src/views/Cart.test.tsx` |
| FR-8 | T-6, T-7 | `frontend/src/views/Cart.test.tsx` |
| FR-9 | T-2, T-3, T-6, T-7 | `frontend/src/cart/cartStore.test.ts`, `frontend/src/views/Cart.test.tsx` |
| FR-10 | T-6, T-7 | `frontend/src/views/Cart.test.tsx` |
| FR-11 | T-6, T-7 | `frontend/src/views/Cart.test.tsx` |
| FR-12 | T-2, T-3 | `frontend/src/cart/cartStore.test.ts` |
| FR-13 | T-2, T-3, T-6, T-7 | `frontend/src/cart/cartTexts.test.ts`, `frontend/src/cart/cartFlow.test.tsx` |
| NFR-1 | T-6, T-7 | `frontend/src/cart/cartFlow.test.tsx` |
| NFR-2 | T-2, T-3 | `frontend/src/cart/cartStore.test.ts` |
| NFR-3 | T-2, T-3, T-6, T-7 | `frontend/src/cart/cartTexts.test.ts`, `frontend/src/cart/cartFlow.test.tsx` |
| NFR-4 | T-6, T-7 | `frontend/src/cart/cartFlow.test.tsx` |
| NFR-5 | T-2, T-3 | `frontend/src/cart/cartStore.test.ts` |
| NFR-6 | T-6, T-7 | `frontend/src/views/Cart.test.tsx` (skeleton; timing checked manually, section 4) |

## 6. Risks and rollback
- **Hydration mismatch:** the server renders an empty cart (`getServerSnapshot`) and the client then reads `localStorage`. `useSyncExternalStore` handles this without a hydration error; the badge bubble appears right after hydration. Mitigation: AC-11/AC-12 tests; the browser console is watched during the NFR-6 manual check.
- **Nested interactive elements in `ProductCard`:** a button inside the card `<Link>` would navigate on click. Mitigation: `QuickAddButton` is placed outside the `<Link>`, as `CardMenu` is (checked in `ProductCard.test.tsx`).
- **Stale prices on `/cart`:** the app-wide `staleTime` is 30 s (`providers.tsx`). Mitigation: the cart queries use `staleTime: 0` (AC-17).
- **Test-only export in app code:** `resetCartStoreForTests` ships in the bundle. Mitigation: it is small, not called by app code, and named so its purpose is clear.
- **Existing behaviour:** `Header`, `ProductCard`, `ProductDetail` and `Toast` change. Mitigation: changes are additive (new elements, a new toast kind); `pnpm build`, `pnpm lint` and `pnpm --filter frontend typecheck` must stay clean; the `created`, `deleted` and `error` toasts keep their markup.
- **Tooling:** adding Vitest changes `frontend/package.json`, `frontend/tsconfig.json` and `pnpm-lock.yaml`. Test files under `src/` are type-checked by `next build`; T-1 checks build, lint and typecheck right after the setup.
- **Data:** no server data changes. Browsers keep a `cart` key in `localStorage`; it is harmless if the feature is removed.
- **Rollback:** revert the feature's commits (no migration, no feature flag needed).
- **Roadmap:** `roadmap.md` phase 8 (Cart) is `planned`. When this feature is accepted, report to the user that phase 8 can move to `done`; the constitution is changed only when the user asks.

## 7. Assumptions
- **A-1 (spec OQ-2, left open):** when `localStorage` cannot be read or written (blocked or full), the cart keeps working in memory for the session, with no message (checked in `cartStore.test.ts`, in the AC-1 test with a throwing `setItem`).
- **A-2 (spec OQ-5, left open):** toast T-9 is `Giỏ hàng đã đủ 50 sản phẩm`.
- **A-3 (spec OQ-6, left open):** when stored data holds more than 50 valid lines after merging, only the first 50 (in stored order) are kept.
- **A-4 (spec OQ-4, left open):** "Xoá giỏ hàng" clears the cart at once, without confirmation.
- **A-5:** the toast for an add is the existing top-center toast (`kind: 'info'`, 4 s auto-hide as in `providers.tsx`).

## 8. Definition of Done
- Every AC test in section 4 passes: `pnpm -r test` exits 0, with each test name starting with its AC ID.
- `pnpm build`, `pnpm lint` and `pnpm --filter frontend typecheck` exit 0.
- NFR-6 (and the browser part of NFR-2) checked manually by the user before Accept, as in section 4, and recorded in `verify.md`.
- No file outside the tasks' Files changed since the `verify.md` Baseline; nothing under `backend/` changed.
- Every task in `tasks.md` has Status `Done`.
- The user is told that `roadmap.md` phase 8 can be updated.
