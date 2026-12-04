# Feature Spec: Shopping cart

**Status:** Implemented
**Owner:** khanh
**Created:** 2026-12-04

## 1. Context
The app lets visitors browse the product catalog (list with search, sort, paging and price filter; product detail), but nobody can collect products they want to buy. The roadmap plans a cart (phase 8, `planned`). Shoppers are anonymous visitors with no login (`mission.md` → Users); user accounts are out of scope. So the cart lives only in the shopper's browser and uses the existing product API to show current product data. The app has no roles: the cart actions and the cart badge are added to the same list and detail pages that also show the staff actions (edit, delete).

## 2. Goals
- A shopper can add products to a cart from the product list and from the product detail page.
- A shopper can see the cart with current prices, change quantities, remove lines, and clear it.
- The cart keeps its content across page reloads in the same browser, without login and without backend changes.
- Quantities respect each product's minimum order quantity and stock.

## 3. Non-goals
- Checkout: placing an order, payment, shipping, or an order history (a later feature).
- Storing the cart on the server, sharing it across devices or browsers, or linking it to a user account.
- Reserving or decreasing stock when a product is in a cart.
- Discount codes, taxes, or shipping costs.
- Separate pages or roles for shoppers and staff.
- Any change to the backend API or database.

## 4. User Stories
**US-1:** As a shopper, I want to add a product to my cart from its detail page with a chosen quantity, so that I can collect what I want to buy.
**US-2:** As a shopper, I want to quick-add a product from its card in the product list, so that I don't have to open every product.
**US-3:** As a shopper, I want to see how many items are in my cart from any page, so that I know what I have collected and can open the cart.
**US-4:** As a shopper, I want to see my cart with current prices and totals, so that I know what my selection costs now.
**US-5:** As a shopper, I want to change quantities, remove lines, and clear my cart, so that the cart matches what I want.
**US-6:** As a shopper, I want my cart to still be there after I reload or come back later in the same browser, so that I don't lose my selection.

## 5. Functional Requirements
**FR-1 Cart storage.** The cart is stored in the browser's `localStorage` only, as a JSON array of lines `{ "productId": <integer ≥ 1>, "quantity": <integer ≥ 1> }`, at most one line per `productId`, at most 50 lines. No price, title or image is stored. The cart is read when the app loads and written after every change. When the cart changes in another tab of the same browser, this tab shows the new cart at once, without a reload (header badge, list, detail page and `/cart`).

**FR-2 Quantity rules.** For a product with `stock` and `minimumOrderQuantity` from the product API (the API always returns `minimumOrderQuantity` as an integer ≥ 1):

| Rule | Value |
|------|-------|
| Lowest allowed quantity | `minimumOrderQuantity` |
| Highest allowed quantity | `stock` |
| Allowed values | whole numbers only |
| Product can be added | only when `stock ≥ minimumOrderQuantity` (so `stock` 0 can never be added) |

**FR-3 Add from detail page.** `/products/[id]` shows a quantity input (default `minimumOrderQuantity`) and a "Thêm vào giỏ" button. When the input is empty, not a whole number, or outside FR-2's range, the value stays in the input, the quantity error text (T-5) is shown under it, and the button is disabled until the value is valid. Clicking the button with a valid value adds the quantity to the cart (FR-5) and shows a toast. When the product cannot be added (FR-2), the button is disabled and the page shows the out-of-stock text (T-4).

**FR-4 Quick add from list card.** Each product card in the list has a "Thêm vào giỏ" action that adds `minimumOrderQuantity` of the product (FR-5), using the `stock` and `minimumOrderQuantity` in the list data, and shows a toast. When the product cannot be added (FR-2), the action is disabled.

**FR-5 Adding to the cart.**

| Case | Result | Toast |
|------|--------|-------|
| Product not in the cart, cart has fewer than 50 lines | New line with quantity `n` | T-1 |
| Product not in the cart, cart already has 50 lines | Nothing changes | T-9 |
| Product in the cart, line quantity + `n` ≤ `stock` | Line quantity increases by `n` | T-1 |
| Product in the cart, line quantity + `n` > `stock`, line below `stock` | Line quantity set to `stock` | T-2 |
| Product in the cart, line already at `stock` | Nothing changes | T-3 |

**FR-6 Header badge.** The header shows a cart icon on every page, linking to `/cart`. When the cart has lines, a bubble on the icon shows the sum of the quantities of all lines; when the cart is empty, the icon shows no bubble. The badge updates right after every cart change, without a reload.

**FR-7 Cart page.** `/cart` lists the cart lines in the order they were added. For each line it loads the product's current data with `GET /products/:id` (all lines in parallel; each line shows a skeleton while it loads) and shows: thumbnail image, title (link to `/products/{id}`), unit price (`price`), quantity input, line total (`price × quantity`) and a "Xoá" button. It shows a grand total = sum of the line totals of the lines whose product loaded. Amounts are computed in whole cents (no floating-point rounding) and shown as `$` + en-US number format with 2 decimals, e.g. `$1,234.50`. An empty cart shows the empty-state text (T-8) with a link "Tiếp tục mua sắm" to the product list.

**FR-8 Change quantity.** On `/cart`, the shopper can type a line's quantity. The value is checked and saved when the input loses focus or Enter is pressed. A valid value (FR-2, using the product's current data) is saved, and the line total, grand total and badge update. An invalid value (empty, not a whole number, or out of range) is not saved, and the line shows the quantity error text (T-5).

**FR-9 Remove and clear.** On `/cart`, "Xoá" removes one line, and "Xoá giỏ hàng" clears the whole cart. The grand total and the header badge update at once.

**FR-10 Unavailable product.** When `GET /products/:id` returns 404 for a line, the line shows the unavailable text (T-10), has no price or quantity input, is left out of the grand total, and can be removed with "Xoá". When the request fails for another reason (network error or 5xx), the line shows the load-error text (T-14) with a "Thử lại" button (T-15) that loads it again, is left out of the grand total, and can be removed with "Xoá".

**FR-11 Stock warning.** When a line's quantity is above the product's current `stock`, the line shows the stock warning (T-6); when it is below the current `minimumOrderQuantity`, the line shows the minimum warning (T-7). The quantity is not changed automatically.

**FR-12 Reading stored data.** When the app loads the cart from `localStorage`:

| Stored data | Result |
|-------------|--------|
| Missing, not valid JSON, or not an array | Empty cart |
| A line whose `productId` or `quantity` is not a positive integer, or that is not an object | That line is dropped |
| Several lines with the same `productId` | Merged into one line (at the place of the first), quantities summed |

**FR-13 Texts.** The feature shows exactly these Vietnamese texts (`{…}` is filled in):

| ID | Where | Text |
|----|-------|------|
| T-1 | Toast, added | `Đã thêm {n} × {title} vào giỏ` |
| T-2 | Toast, limited by stock | `Đã giới hạn theo tồn kho: còn {stock} sản phẩm` |
| T-3 | Toast, already at stock | `Giỏ đã có tối đa {stock} sản phẩm` |
| T-4 | Detail page, cannot be added | `Hết hàng` |
| T-5 | Quantity error (detail page and /cart) | `Số lượng phải là số nguyên từ {min} đến {stock}` |
| T-6 | /cart line, quantity above stock | `Chỉ còn {stock} sản phẩm` |
| T-7 | /cart line, quantity below minimum | `Tối thiểu {min} sản phẩm` |
| T-8 | /cart, empty cart | `Giỏ hàng trống` (link: `Tiếp tục mua sắm`) |
| T-9 | Toast, cart has 50 lines | See OQ-5 |
| T-10 | /cart line, product deleted | `Sản phẩm không còn tồn tại` |
| T-11 | /cart page title; accessible name of the header cart icon | `Giỏ hàng` |
| T-12 | /cart, label of the grand total | `Tổng cộng` |
| T-13 | Accessible name of the quantity inputs (detail page and /cart) | `Số lượng` |
| T-14 | /cart line, product failed to load (not 404) | `Không tải được sản phẩm` |
| T-15 | /cart line, button to load it again | `Thử lại` |
| — | Buttons | `Thêm vào giỏ`, `Xoá`, `Xoá giỏ hàng` |

## 6. Non-functional Requirements
**NFR-1 No backend change.** The feature uses only the existing `GET /products` and `GET /products/:id` API; no backend endpoint, table or migration is added.
**NFR-2 Persistence.** The cart content survives a page reload and closing and reopening the browser tab (same browser, same origin), as long as the browser's site data is not cleared.
**NFR-3 Language.** All user-facing text of the feature is in Vietnamese (`techstack.md` → Constraints), as listed in FR-13.
**NFR-4 No login.** Every cart action works for an anonymous visitor, with no session or credentials.
**NFR-5 Robust storage reading.** Invalid stored data never crashes the app or shows an error screen (FR-12).
**NFR-6 Cart page speed.** On the local setup (`pnpm db:up` + `pnpm dev`, seeded data), `/cart` with 20 lines shows all 20 lines with their prices within 2 s of opening the page.

## 7. Acceptance Criteria (Given / When / Then)
**AC-1:** Given an empty cart, When the shopper adds a product on its detail page, Then `localStorage` holds exactly one line `{ productId, quantity }` for it, with no price or title stored.
**AC-2:** Given a product with `minimumOrderQuantity` 3 and `stock` 10, When its detail page opens, Then the quantity input shows 3 and "Thêm vào giỏ" is enabled.
**AC-3:** Given the detail page of a product with `minimumOrderQuantity` 3 and `stock` 10, When the shopper types 2, 11, 2.5, or clears the input, Then the text `Số lượng phải là số nguyên từ 3 đến 10` is shown and "Thêm vào giỏ" is disabled.
**AC-4:** Given a product with `stock` 0, or with `stock` 2 and `minimumOrderQuantity` 3, When the shopper views its detail page, Then "Thêm vào giỏ" is disabled and `Hết hàng` is shown.
**AC-5:** Given a product with `stock` 0 in the list, When the shopper views its card, Then the card's "Thêm vào giỏ" action is disabled.
**AC-6:** Given an empty cart and a product titled "Lamp" with `minimumOrderQuantity` 2 and `stock` 5, When the shopper sets quantity 4 on its detail page and clicks "Thêm vào giỏ", Then the cart has one line with quantity 4 and the toast `Đã thêm 4 × Lamp vào giỏ` is shown.
**AC-7:** Given an empty cart, When the shopper uses quick add on the list card of a product with `minimumOrderQuantity` 2, Then the cart has one line for it with quantity 2 and a T-1 toast is shown.
**AC-8:** Given a cart line with quantity 3 for a product with `stock` 5, When the shopper adds 4 more, Then the line's quantity is 5 and the toast `Đã giới hạn theo tồn kho: còn 5 sản phẩm` is shown.
**AC-9:** Given a cart line with quantity 5 for a product with `stock` 5, When the shopper adds the product again, Then the quantity stays 5 and the toast `Giỏ đã có tối đa 5 sản phẩm` is shown.
**AC-10:** Given a cart with 50 lines, When the shopper adds a product not in the cart, Then the cart still has the same 50 lines and the T-9 toast is shown.
**AC-11:** Given an empty cart, When any page is shown, Then the header shows the cart icon linking to `/cart` with no bubble.
**AC-12:** Given a cart with lines of quantity 2 and 3, When any page is shown, Then the badge bubble shows 5.
**AC-13:** Given a cart whose badge shows 5, When the shopper adds 1 from a detail page or a list card, Then the badge shows 6 at once, without a reload.
**AC-14:** Given a cart with one line of quantity 2 for a product (id 7, title "Lamp", price 19.99, thumbnail URL U), When the shopper opens `/cart`, Then the line shows the image U, the title "Lamp" linking to `/products/7`, the unit price `$19.99`, the quantity 2, and the line total `$39.98`.
**AC-15:** Given a cart with a line of quantity 2 at price 19.99 and a line of quantity 3 at price 0.10, When the shopper opens `/cart`, Then the line totals are `$39.98` and `$0.30` and the grand total is `$40.28`.
**AC-16:** Given a cart with a line of quantity 1 at price 1234.5, When the shopper opens `/cart`, Then the unit price and the grand total are shown as `$1,234.50`.
**AC-17:** Given a cart line whose product's price changed in the backend after it was added, When the shopper opens `/cart`, Then the line shows the current price from `GET /products/:id`.
**AC-18:** Given an empty cart, When the shopper opens `/cart`, Then `Giỏ hàng trống` is shown with a link `Tiếp tục mua sắm` to the product list.
**AC-19:** Given a cart line of quantity 2 for a product with `minimumOrderQuantity` 2, `stock` 6 and price 10, When the shopper types 4 and presses Enter, Then the line total is `$40.00` and the grand total and the badge update.
**AC-20:** Given the same line, When the shopper types 7, 1, or 2.5 and leaves the input, Then the stored quantity stays 2 and the text `Số lượng phải là số nguyên từ 2 đến 6` is shown on the line.
**AC-21:** Given a cart with two lines (quantities 2 and 3, prices 10 and 1), When the shopper clicks "Xoá" on the first line, Then only the second line remains, the grand total is `$3.00`, and the badge shows 3.
**AC-22:** Given a cart with lines, When the shopper clicks "Xoá giỏ hàng", Then `/cart` shows the empty state, `localStorage` holds no lines, and the badge shows no bubble.
**AC-23:** Given a cart line whose product was deleted (the API returns 404), When the shopper opens `/cart`, Then the line shows `Sản phẩm không còn tồn tại`, is left out of the grand total, and is removed when the shopper clicks its "Xoá".
**AC-24:** Given a cart line with quantity 8 for a product whose current `stock` is 5, When the shopper opens `/cart`, Then the line shows `Chỉ còn 5 sản phẩm` and the quantity stays 8.
**AC-25:** Given a cart line with quantity 2 for a product whose current `minimumOrderQuantity` is 3, When the shopper opens `/cart`, Then the line shows `Tối thiểu 3 sản phẩm` and the quantity stays 2.
**AC-26:** Given a cart with lines, When the shopper reloads the page, or closes and reopens the tab, Then the cart shows the same lines and quantities.
**AC-27:** Given `localStorage` holds text that is not JSON, or a JSON object instead of an array, When the app loads, Then no error screen appears and the cart is empty.
**AC-28:** Given `localStorage` holds `[{"productId":1,"quantity":2},{"productId":2,"quantity":"x"},{"productId":3,"quantity":0},{"productId":1,"quantity":1}]`, When the app loads, Then the cart has one line `{ productId: 1, quantity: 3 }` and the badge shows 3.
**AC-29:** Given an anonymous visitor (no session or credentials) with a cart of 2 lines, When the shopper adds from a detail page, adds from a list card, changes a quantity, removes a line and clears the cart, Then every action works and the only network requests are `GET /products` and `GET /products/:id`.
**AC-30:** Given each cart screen (detail page add, list card add, badge, `/cart` with an empty cart, a normal line, an unavailable line and a warning line), When it is shown, Then every text the feature shows is one of the FR-13 texts.
**AC-31:** Given the local setup with seeded data and a cart of 20 lines, When the shopper opens `/cart`, Then all 20 lines with their prices are shown within 2 s, and each line shows a skeleton until its product loads.
**AC-32:** Given the same browser with two tabs open, both showing the badge, When the shopper adds a product in the first tab, Then the badge in the second tab shows the new count at once, without a reload.
**AC-33:** Given a cart line whose product request fails with a 500, When the shopper opens `/cart`, Then the line shows `Không tải được sản phẩm` and a `Thử lại` button, is left out of the grand total, and when the shopper clicks `Thử lại` and the request now succeeds, the line shows the product.

Coverage: FR-1 → AC-1, AC-26, AC-32; FR-2 → AC-2, AC-3, AC-4; FR-3 → AC-2, AC-3, AC-4, AC-6; FR-4 → AC-5, AC-7; FR-5 → AC-6, AC-8, AC-9, AC-10; FR-6 → AC-11, AC-12, AC-13; FR-7 → AC-14, AC-15, AC-16, AC-17, AC-18, AC-31; FR-8 → AC-19, AC-20; FR-9 → AC-21, AC-22; FR-10 → AC-23, AC-33; FR-11 → AC-24, AC-25; FR-12 → AC-27, AC-28; FR-13 → AC-30; NFR-1 → AC-29; NFR-2 → AC-26; NFR-3 → AC-30; NFR-4 → AC-29; NFR-5 → AC-27, AC-28; NFR-6 → AC-31.

## 8. Edge cases
- **Product deleted after it was added:** shown as unavailable (FR-10), not counted in the grand total.
- **Stock lowered or minimum raised after adding:** warning on the line, quantity unchanged (FR-11).
- **Quick add on a card whose list data is stale** (stock changed since the list loaded): the add uses the stock in the shown data; the cart page then shows the current stock and a warning if needed (FR-11).
- **Same product added from the list and the detail page:** one line, quantities summed and capped at stock (FR-5).
- **Corrupted or hand-edited `localStorage` data:** handled by FR-12 without a crash.
- **Stored data with more than 50 valid lines:** see OQ-6.
- **Cart open in two tabs:** a change in one tab is shown in the other at once (FR-1, AC-32).
- **`localStorage` not available or full** (e.g. blocked site data): see OQ-2.
- **Product request fails for a reason other than 404** (network error, 5xx) on `/cart`: error text with a retry button, left out of the total (FR-10, AC-33).

## 9. Open questions

| ID | Question | Affects | Status | Answer |
|----|----------|---------|--------|--------|
| OQ-1 | When the cart changes in one browser tab, must another open tab update at once, or only after a reload? | FR-1, FR-6, FR-7 | Resolved | At once, without a reload (2026-12-04, /feature-plan). Updated FR-1, AC-32, Coverage, Edge cases. |
| OQ-2 | When `localStorage` cannot be used (blocked or full), should the cart still work in memory for the session with a notice, or be disabled with a message? | FR-1, NFR-2 | Open | |
| OQ-3 | On `/cart`, when loading a line's product fails with a network error or 5xx, how is the line shown (error with retry?) and is the grand total shown as incomplete? | FR-7, FR-10 | Resolved | Error text `Không tải được sản phẩm` with a `Thử lại` button, removable, left out of the grand total, no extra note (2026-12-04, /feature-plan). Updated FR-10, FR-13 (T-14, T-15), AC-33, Coverage, Edge cases. |
| OQ-4 | Should "Xoá giỏ hàng" (clear the cart) ask for confirmation first? | FR-9 | Open | |
| OQ-5 | What is the exact toast text T-9 when the cart already has 50 lines? | FR-5, FR-13, AC-10 | Open | |
| OQ-6 | When stored data holds more than 50 valid lines (after merging), are the lines after the 50th dropped? | FR-1, FR-12 | Open | |
| OQ-7 | Which texts are used for the `/cart` page title, the grand total label, and the accessible names of the cart icon and quantity inputs (missing from FR-13)? | FR-13, AC-30 | Resolved | `Giỏ hàng`, `Tổng cộng`, `Số lượng` (2026-12-04, /feature-plan review). Updated FR-13 (T-11 to T-13). |
