export const CART_KEY = 'cart'; // localStorage key
export const MAX_LINES = 50;

export interface CartLine {
    productId: number;
    quantity: number;
} // both integers >= 1
export interface StockInfo {
    stock: number;
    minimumOrderQuantity: number;
}

function isPositiveInt(value: unknown): value is number {
    return typeof value === 'number' && Number.isInteger(value) && value >= 1;
}

// FR-12: null / not JSON / not an array -> []; drops invalid lines; merges duplicate productIds
// at the place of the first; keeps only the first MAX_LINES lines (assumption A-3).
export function parseCart(raw: string | null): CartLine[] {
    if (raw === null) return [];
    let data: unknown;
    try {
        data = JSON.parse(raw);
    } catch {
        return [];
    }
    if (!Array.isArray(data)) return [];
    const result: CartLine[] = [];
    const indexById = new Map<number, number>();
    for (const item of data) {
        if (typeof item !== 'object' || item === null || Array.isArray(item)) continue;
        const { productId, quantity } = item as Record<string, unknown>;
        if (!isPositiveInt(productId) || !isPositiveInt(quantity)) continue;
        const index = indexById.get(productId);
        if (index === undefined) {
            indexById.set(productId, result.length);
            result.push({ productId, quantity });
        } else {
            result[index] = { productId, quantity: result[index].quantity + quantity };
        }
    }
    return result.slice(0, MAX_LINES);
}

// FR-2
export function canAdd(p: StockInfo): boolean {
    return p.stock > 0 && p.stock >= p.minimumOrderQuantity;
}

// FR-2/FR-3/FR-8: digits only, minimumOrderQuantity <= n <= stock, else null
export function validateQuantity(input: string, p: StockInfo): number | null {
    const trimmed = input.trim();
    if (!/^\d+$/.test(trimmed)) return null;
    const n = Number(trimmed);
    if (!Number.isSafeInteger(n)) return null;
    if (n < p.minimumOrderQuantity || n > p.stock) return null;
    return n;
}

// FR-5. Never mutates `lines`; returns a new array when it changes, the same array when not.
export type AddResult =
    | { kind: 'added'; lines: CartLine[] } // toast T-1
    | { kind: 'capped'; lines: CartLine[]; stock: number } // toast T-2, line set to stock
    | { kind: 'at-stock'; lines: CartLine[]; stock: number } // toast T-3, lines unchanged
    | { kind: 'full'; lines: CartLine[] }; // toast T-9, lines unchanged

export function addToCart(lines: CartLine[], productId: number, n: number, p: StockInfo): AddResult {
    if (!canAdd(p)) throw new RangeError('Product cannot be added to the cart');
    if (!isPositiveInt(n)) throw new RangeError('Quantity must be an integer >= 1');
    const stock = p.stock;
    const index = lines.findIndex((l) => l.productId === productId);
    if (index === -1) {
        if (lines.length >= MAX_LINES) return { kind: 'full', lines };
        const quantity = Math.min(n, stock);
        const next = [...lines, { productId, quantity }];
        return n <= stock ? { kind: 'added', lines: next } : { kind: 'capped', lines: next, stock };
    }
    const current = lines[index].quantity;
    if (current >= stock) return { kind: 'at-stock', lines, stock };
    const wanted = current + n;
    const quantity = Math.min(wanted, stock);
    const next = lines.map((l, i) => (i === index ? { productId, quantity } : l));
    return wanted <= stock ? { kind: 'added', lines: next } : { kind: 'capped', lines: next, stock };
}

export function setQuantity(lines: CartLine[], productId: number, quantity: number): CartLine[] {
    if (!isPositiveInt(quantity)) throw new RangeError('Quantity must be an integer >= 1');
    const index = lines.findIndex((l) => l.productId === productId);
    if (index === -1) return lines;
    if (lines[index].quantity === quantity) return lines;
    return lines.map((l, i) => (i === index ? { productId, quantity } : l));
}

export function removeLine(lines: CartLine[], productId: number): CartLine[] {
    if (!lines.some((l) => l.productId === productId)) return lines;
    return lines.filter((l) => l.productId !== productId);
}

export function cartCount(lines: CartLine[]): number {
    return lines.reduce((sum, l) => sum + l.quantity, 0);
}

type Storage_ = Pick<Storage, 'getItem' | 'setItem'>;
type Events_ = Pick<Window, 'addEventListener' | 'removeEventListener'>;
export interface CartStore {
    getSnapshot(): CartLine[]; // same array reference until the cart changes
    getServerSnapshot(): CartLine[]; // always the same empty array
    subscribe(listener: () => void): () => void;
    add(productId: number, n: number, p: StockInfo): AddResult;
    setQuantity(productId: number, quantity: number): void;
    remove(productId: number): void;
    clear(): void;
}

const SERVER_SNAPSHOT: CartLine[] = [];

function createCartStoreInternal(storage: Storage_ | null, events: Events_ | null) {
    const listeners = new Set<() => void>();

    function read(): CartLine[] {
        if (!storage) return [];
        try {
            return parseCart(storage.getItem(CART_KEY));
        } catch {
            return []; // assumption A-1: storage blocked, cart works in memory
        }
    }

    let lines: CartLine[] = read();

    function notify() {
        for (const listener of [...listeners]) listener();
    }

    function write(next: CartLine[]) {
        lines = next;
        if (storage) {
            try {
                storage.setItem(CART_KEY, JSON.stringify(next));
            } catch {
                // assumption A-1: storage blocked or full, keep the cart in memory
            }
        }
        notify();
    }

    function change(next: CartLine[]) {
        if (next !== lines) write(next);
    }

    function reload(raw: string | null) {
        lines = parseCart(raw);
        notify();
    }

    if (events) {
        events.addEventListener('storage', (event: Event) => {
            const e = event as StorageEvent;
            if (e.key !== CART_KEY && e.key !== null) return;
            reload(e.newValue ?? null);
        });
    }

    const store: CartStore = {
        getSnapshot: () => lines,
        getServerSnapshot: () => SERVER_SNAPSHOT,
        subscribe(listener) {
            listeners.add(listener);
            return () => {
                listeners.delete(listener);
            };
        },
        add(productId, n, p) {
            const result = addToCart(lines, productId, n, p);
            change(result.lines);
            return result;
        },
        setQuantity(productId, quantity) {
            change(setQuantity(lines, productId, quantity));
        },
        remove(productId) {
            change(removeLine(lines, productId));
        },
        clear() {
            write([]);
        },
    };

    return { store, reload: () => reload(storage ? safeGet(storage) : null) };
}

function safeGet(storage: Storage_): string | null {
    try {
        return storage.getItem(CART_KEY);
    } catch {
        return null;
    }
}

// Reads storage once on creation; writes and notifies after every change; listens to the window
// `storage` event for changes made in other tabs (FR-1, AC-32).
export function createCartStore(storage: Storage_ | null, events: Events_ | null): CartStore {
    return createCartStoreInternal(storage, events).store;
}

function browserStorage(): Storage | null {
    if (typeof window === 'undefined') return null;
    try {
        return window.localStorage;
    } catch {
        return null;
    }
}

const appStore = createCartStoreInternal(
    browserStorage(),
    typeof window === 'undefined' ? null : window,
);

// App-wide instance: (window.localStorage, window) in the browser; (null, null) on the server.
export const cartStore: CartStore = appStore.store;

// Test only (called by tests and by vitest.setup.ts after each test). raw === undefined:
// re-reads window.localStorage; raw === null: removes the key; a string: writes it to
// localStorage first. Then reloads the app-wide store's lines and notifies its listeners.
export function resetCartStoreForTests(raw?: string | null): void {
    const storage = browserStorage();
    if (storage) {
        if (raw === null) storage.removeItem(CART_KEY);
        else if (raw !== undefined) storage.setItem(CART_KEY, raw);
    }
    appStore.reload();
}
