# Feature Spec: Shopping cart

**Status:** Approved
**Owner:** Khanh Tran
**Created:** 2026-12-04

## 1. Context
- Shoppers can browse, search, filter and open product details, but they cannot collect the products they are about to buy.
- The roadmap lists the shopping cart as the next phase (phase 9, `planned`).
- The constitution rules out accounts and login, so the cart is anonymous. It is kept only in the shopper's browser, and the backend does not change.

## 2. Goals
- A shopper can add products to a cart from the product detail page and from a product card on the list page.
- A shopper can see the cart on a `/cart` page, change quantities, remove items, and see the total.
- The cart keeps the quantity rules: at least `minimumOrderQuantity`, at most `stock`, and no out-of-stock products.
- The cart survives a page reload and a browser restart, and shows the current price, stock and title of each product.
- A placeholder purchase button marks where purchasing will be added later.

## 3. Non-goals
- Checkout, orders, payment and shipping. The purchase button is a placeholder only (left to a later feature).
- A server-side cart, cart API or database tables: no backend change.
- Sharing a cart between browsers or devices, or keeping a cart after the browser's site data is cleared.
- Accounts, login and roles (out of scope in the mission).
- Translation: labels are Vietnamese, like the rest of the UI (out of scope in the mission).
- Reserving stock: adding to the cart does not change a product's `stock`.
- Applying `discountPercentage` to the cart total: the total uses `price` as it is (FR-7).

## 4. User Stories
- **US-1:** As a shopper, I want to add a product with a chosen quantity from its detail page, so that I can collect what I plan to buy.
- **US-2:** As a shopper, I want to add a product from its card on the list page, choosing the quantity in a popup, so that I don't have to open each product.
- **US-3:** As a shopper, I want to see how many items are in my cart from any page, so that I know what I have collected.
- **US-4:** As a shopper, I want a cart page with each product, its quantity, its line total and the cart total, so that I know what I am about to buy.
- **US-5:** As a shopper, I want to change a quantity or remove a product in the cart, so that the cart matches what I want.
- **US-6:** As a shopper, I want the cart to show current prices and warn me about products whose stock changed or that were deleted, so that I am not misled by old data.
- **US-7:** As a shopper, I want to keep my cart when I reload or come back later in the same browser, so that I don't lose it.

## 5. Functional Requirements
- **FR-1 Cart storage:** The cart is stored in the browser's `localStorage` (key name and JSON shape: see OQ-9). It holds one line per product: the product `id` and the `quantity` (a whole number). It holds no price, title or stock. The cart stays after a reload and after closing and reopening the browser, until the site data is cleared.
- **FR-2 Quantity rules:** A quantity is valid when all of these hold. They are checked against the product's current data, in this order, and only the first failing rule's message is shown:

  | # | Rule | Condition |
  |---|------|-----------|
  | 1 | Whole number | an integer ≥ 1, written with digits only (no decimals, sign, spaces or exponent) |
  | 2 | In stock | `stock > 0` |
  | 3 | Minimum | `quantity >= minimumOrderQuantity` |
  | 4 | Maximum | `quantity <= stock` |

  An invalid quantity is never saved to the cart: the add or change is refused and the message is shown next to the quantity input. Message texts: see OQ-4. Rule 2 can only fail on `/cart` changes, because the add buttons are disabled for such products (FR-3, FR-4).
- **FR-3 Add from detail page:** The product detail page (`/products/[id]`) shows a labelled quantity input and an "Add to cart" button. When `stock` is 0 or `minimumOrderQuantity > stock`, the button is disabled. On a valid add, the line is added or increased (FR-5) and a toast confirms it.
- **FR-4 Add from list card:** Each product card on the list page has an add-to-cart button. It opens a modal popup with a labelled quantity input whose placeholder is `1`. When the shopper confirms with the input empty, the quantity is `1`. A valid add follows FR-5, closes the popup and shows a confirmation toast. An invalid one keeps the popup open with the message. When `stock` is 0 or `minimumOrderQuantity > stock`, the button is disabled.
- **FR-5 Adding a product already in the cart:** The rules of FR-2 are checked on the sum of the existing quantity and the added quantity. A valid sum becomes the line's quantity; the cart keeps one line per product. An invalid sum is refused with its message, and the line keeps its old quantity.
- **FR-6 Header badge:** The header shows a cart icon on every page with the total number of items (the sum of all line quantities). It links to `/cart`. Display with an empty cart or a large count: see OQ-5.
- **FR-7 Cart page:** `/cart` lists each line with the product's thumbnail, title, unit price, labelled quantity input, line total and a remove button, followed by the cart total.
  - The unit price is the product's `price` field as it is; `discountPercentage` is not applied.
  - Line total = `price × quantity`. Cart total = the sum of the line totals of lines that have loaded successfully (FR-10).
  - Amounts are shown as `$` followed by the amount with 2 decimals (e.g. `$19.98`), as in the form preview card.
  - An empty cart shows an empty state with a link back to the product list.
- **FR-8 Current product data:** When `/cart` is shown, each product is loaded with `GET /products/:id`. The title, thumbnail, price, stock and `minimumOrderQuantity` shown and used come from that response, never from stored data. While a line is loading it shows a skeleton and is not counted in the total.
- **FR-9 Change and remove:** A quantity change on `/cart` is applied when the input loses focus or Enter is pressed, and is checked with FR-2 (0 and empty are refused by rule 1). A valid value updates the stored line, the line total, the cart total and the header badge without a page reload. A refused value shows its message and the input goes back to the stored quantity. The remove button deletes the line.
- **FR-10 Lines that need attention:** On `/cart`, using the current data:
  - A line is marked with a warning when `stock` is 0, its quantity is more than `stock`, or its quantity is less than `minimumOrderQuantity`.
  - A product that returns `404` is shown as unavailable and offers only a remove action.
  - A product whose request fails for another reason (network error, `5xx`) shows an error with a retry action.
  - Unavailable and failed lines are not counted in the cart total.
- **FR-11 Placeholder purchase button:** `/cart` shows a purchase button. Clicking it shows a toast saying that purchasing is not available yet; the cart does not change. The button is disabled while the cart is empty or any line is loading, has a warning, is unavailable, or has failed (FR-8, FR-10).

## 6. Non-functional Requirements
- **NFR-1 No backend change:** The feature uses only the existing `GET /products/:id` endpoint; no backend endpoint, entity or environment variable is added.
- **NFR-2 Exact totals:** Line totals and the cart total equal the exact sum to the cent, with no floating-point error (for example 3 × 0.10 shows `$0.30`).
- **NFR-3 Broken storage:** If the stored cart cannot be read (missing, not valid JSON, or not the shape of OQ-9), the app treats the cart as empty and keeps working with no uncaught error. Single lines whose `id` is not a positive integer or whose `quantity` is not an integer ≥ 1 are dropped; the other lines are kept.
- **NFR-4 Storage unavailable:** If `localStorage` cannot be written (for example it is full or blocked), an add, change or remove shows an error toast, and the cart on screen and the badge keep their previous state.
- **NFR-5 Accessibility:** Every quantity input (detail page, popup, `/cart`) has a `<label>`. An invalid input has `aria-invalid="true"` and `aria-describedby` pointing to its message. The popup is a modal `<dialog>`: Esc closes it without adding, and focus returns to the add button that opened it.
- **NFR-6 Theme:** The cart UI takes all of its colours from the design tokens in `frontend/src/styles/index.css` (no other colour values) and works in both the light and dark themes.

## 7. Acceptance Criteria (Given / When / Then)
Message texts in the ACs below are checked once OQ-4 is answered; until then, the check is that the message of the named rule is shown.

- **AC-1 (FR-1):** Given a cart with 2 lines, When the shopper reloads the page, and again When the shopper closes and reopens the browser and opens the site, Then the cart page and header badge show the same 2 lines and quantities.
- **AC-2 (FR-2, FR-3):** Given a product with `stock` 10 and `minimumOrderQuantity` 2, When the shopper enters 1 on its detail page and clicks "Add to cart", Then nothing is added and the minimum message is shown.
- **AC-3 (FR-2, FR-3):** Given the same product, When the shopper enters 11 and clicks "Add to cart", Then nothing is added and the maximum message is shown.
- **AC-4 (FR-2, FR-3):** Given the same product, When the shopper enters 2.5 and clicks "Add to cart", Then nothing is added and the whole-number message is shown.
- **AC-5 (FR-3):** Given a product with `stock` 10 and `minimumOrderQuantity` 1 not in the cart, When the shopper enters 3 on its detail page and clicks "Add to cart", Then the cart has one line for it with quantity 3, a confirmation toast appears, and the header badge shows 3.
- **AC-6 (FR-3, FR-4):** Given a product with `stock` 0, and another with `stock` 2 and `minimumOrderQuantity` 5, When the shopper views their detail pages and cards, Then the add-to-cart buttons are disabled.
- **AC-7 (FR-4):** Given a product with `stock` 10 and `minimumOrderQuantity` 1, When the shopper clicks the add button on its card and confirms the popup without typing, Then 1 is added, the popup closes and a confirmation toast appears.
- **AC-8 (FR-4):** Given a product with `stock` 10 and `minimumOrderQuantity` 3, When the shopper confirms the card popup with the input empty, Then nothing is added and the popup stays open with the minimum message.
- **AC-9 (FR-5):** Given a product with `stock` 10 already in the cart with quantity 4, When the shopper adds 3 more, Then the cart has one line for it with quantity 7.
- **AC-10 (FR-5):** Given the same line with quantity 7, When the shopper adds 4 more, Then the add is refused with the maximum message and the quantity stays 7.
- **AC-11 (FR-5):** Given a product with `stock` 10 and `minimumOrderQuantity` 3 in the cart with quantity 3, When the shopper adds 1 more, Then the line's quantity becomes 4.
- **AC-12 (FR-6):** Given a cart with lines of quantity 2 and 3, When the shopper opens any page, Then the header badge shows 5 and clicking it opens `/cart`.
- **AC-13 (FR-7, NFR-2):** Given a cart with product A (`price` 9.99, `discountPercentage` 10) × 2 and product B (`price` 0.10) × 3, When the shopper opens `/cart`, Then each line shows its thumbnail, title, unit price, quantity input and remove button, the line totals are `$19.98` and `$0.30`, and the total is `$20.28`.
- **AC-14 (FR-7, FR-11):** Given an empty cart, When the shopper opens `/cart`, Then an empty state with a link to the product list is shown and the purchase button is disabled.
- **AC-15 (FR-8):** Given product A was added at price 10.00 and its price is then changed to 12.00 through the edit form, When the shopper opens `/cart`, Then line A shows `$12.00` and the total uses 12.00.
- **AC-16 (FR-8, FR-11):** Given a cart with 2 lines and a slow backend, When the shopper opens `/cart`, Then each line shows a skeleton until its product loads, and the purchase button stays disabled until both have loaded.
- **AC-17 (FR-9):** Given line A with quantity 2 and `stock` 10 on `/cart`, When the shopper changes it to 4 and presses Enter, Then the line total, cart total and header badge update without a page reload; When the shopper clicks remove, Then the line is gone and the totals and badge update.
- **AC-18 (FR-9, FR-2):** Given line A with quantity 2 and `stock` 5 on `/cart`, When the shopper types 6 and leaves the input, Then the maximum message is shown, the input goes back to 2, and the stored quantity is unchanged; the same happens for 0 and for an empty input (whole-number message).
- **AC-19 (FR-10, FR-11):** Given line A with quantity 5 whose product's `stock` dropped to 3, When the shopper opens `/cart`, Then line A shows a warning and the purchase button is disabled; When the shopper lowers the quantity to 3, Then the warning goes away and the button is enabled.
- **AC-20 (FR-10):** Given line A whose product's `stock` dropped to 0, and line B with quantity 1 whose product's `minimumOrderQuantity` rose to 2, When the shopper opens `/cart`, Then both lines show a warning.
- **AC-21 (FR-10, FR-11):** Given a line whose product was deleted, When the shopper opens `/cart`, Then the line is shown as unavailable with only a remove action, it is not counted in the total, and the purchase button is disabled until it is removed.
- **AC-22 (FR-10, FR-11):** Given the backend is unreachable, When the shopper opens `/cart`, Then each line shows an error with a retry action and the purchase button is disabled; When the backend is back and the shopper clicks retry, Then the line shows the current data.
- **AC-23 (FR-11):** Given a non-empty cart with no warnings, When the shopper clicks the purchase button, Then a "not available yet" toast appears and the cart is unchanged.
- **AC-24 (NFR-1):** Given the feature is implemented, When the `backend/` code is compared with the code before it, Then no endpoint, entity or environment variable was added.
- **AC-25 (NFR-3):** Given the stored cart value is not valid JSON, When the shopper opens any page, Then the header badge shows an empty cart and no uncaught error is logged.
- **AC-26 (NFR-3):** Given a stored cart with one valid line and one line with `quantity` -2, When the shopper opens `/cart`, Then only the valid line is shown.
- **AC-27 (NFR-4):** Given `localStorage` throws on write, When the shopper adds a product, changes a quantity on `/cart`, or removes a line, Then an error toast is shown and the cart on screen and the badge keep their previous state.
- **AC-28 (NFR-5):** Given the detail page, the card popup and `/cart` with an invalid quantity entered, When the inputs are inspected, Then each has a `<label>`, `aria-invalid="true"` and `aria-describedby` pointing to its message; When the shopper presses Esc in the popup, Then it closes, nothing is added, and focus is on the add button that opened it.
- **AC-29 (NFR-6):** Given the light theme and then the dark theme, When the shopper opens `/cart` and the card popup, Then all backgrounds, text and borders use colours from the design tokens of the active theme, and the cart UI code contains no colour values outside those tokens.

## 8. Edge cases
- **Two tabs open:** a change in one tab may not show in the other until it reloads (see OQ-3).
- **Product deleted after being added:** handled by FR-10 (unavailable, remove only).
- **`minimumOrderQuantity` greater than `stock`:** no valid quantity exists; the add buttons are disabled (FR-3, FR-4). A line already in the cart gets a warning on `/cart` (FR-10).
- **Quantity typed with spaces, a leading `+`, or in scientific notation (`1e2`):** refused by rule 1 of FR-2.
- **Very large quantity typed (e.g. 999999999999):** refused by rule 4 of FR-2, since it is more than `stock`.
- **Stored line with a quantity that is no longer valid** (stock or minimum changed): kept as stored and marked by FR-10, not changed silently.
- **Adding more to a line that already has a warning:** FR-5 checks the new sum against the current data; a valid sum clears the warning, an invalid one is refused.
- **Backend set to dummyjson** (`NEXT_PUBLIC_API_URL` not set): FR-8 loads products from dummyjson the same way the detail page does.

## 9. Open questions

| ID | Question | Affects | Status | Answer |
|----|----------|---------|--------|--------|
| OQ-1 | The card popup defaults to 1 when empty. For a product with `minimumOrderQuantity` > 1, that default is always refused. Should the default (or the placeholder) be the product's minimum instead? | FR-4, AC-8 | Open | |
| OQ-2 | Should lines shown as unavailable (`404`) or failed (network/`5xx`) also disable the purchase button? | FR-11, AC-21, AC-22 | Resolved | Yes. Loading, unavailable and failed lines are left out of the total and disable the purchase button (FR-7, FR-8, FR-10, FR-11 updated). |
| OQ-3 | Should the cart and header badge stay in sync across tabs of the same browser (e.g. with the `storage` event)? | FR-1, FR-6 | Open | |
| OQ-4 | What are the exact Vietnamese texts of the quantity messages (one per rule of FR-2), the toasts ("added", "not available yet", storage error), the empty state, the warning labels and the unavailable/error labels? | FR-2–FR-4, FR-7, FR-10, FR-11, NFR-4, ACs with messages | Open | |
| OQ-5 | How should the header badge look with an empty cart (no number, or `0`), and with a large count (e.g. `99+`)? | FR-6, AC-12, AC-25 | Open | |
| OQ-6 | What is the default value of the quantity input on the detail page (empty with placeholder 1 like the popup, or the product's minimum)? | FR-3 | Open | |
| OQ-7 | Should a cart line also show the discount (badge or crossed-out old price, as on the cards), and should large amounts use a thousands separator (e.g. `$1,234.50`)? | FR-7, AC-13 | Open | |
| OQ-8 | How should a product with a missing or `null` `minimumOrderQuantity` be treated (e.g. as 1)? | FR-2, FR-10 | Open | |
| OQ-9 | What are the `localStorage` key and the exact JSON shape of the cart (e.g. an array of `{ "id", "quantity" }`, a version field), and how are duplicate ids in stored data handled (merged or dropped)? | FR-1, NFR-3, AC-25, AC-26 | Open | |
| OQ-10 | Is there a maximum number of lines in the cart? | FR-1, FR-5, FR-8 | Open | |
