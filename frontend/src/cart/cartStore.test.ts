import { afterEach, describe, expect, it, vi } from 'vitest';
import {
    CART_KEY,
    MAX_LINES,
    addToCart,
    canAdd,
    cartCount,
    cartStore,
    createCartStore,
    parseCart,
    removeLine,
    resetCartStoreForTests,
    setQuantity,
    validateQuantity,
    type CartLine,
    type StockInfo,
} from './cartStore';

// In-memory storage (plan 4: AC-1, AC-26)
function memoryStorage(initial?: Record<string, string>) {
    const data = new Map<string, string>(Object.entries(initial ?? {}));
    return {
        data,
        getItem: vi.fn((key: string) => (data.has(key) ? data.get(key)! : null)),
        setItem: vi.fn((key: string, value: string) => {
            data.set(key, String(value));
        }),
    };
}

// Storage that throws on every call (assumption A-1)
function throwingStorage() {
    return {
        getItem: vi.fn((): string | null => {
            throw new Error('SecurityError: storage blocked');
        }),
        setItem: vi.fn((): void => {
            throw new Error('QuotaExceededError: storage full');
        }),
    };
}

function stored(storage: { data: Map<string, string> }): unknown {
    const raw = storage.data.get(CART_KEY);
    return raw === undefined ? undefined : JSON.parse(raw);
}

function lines(n: number, quantity = 1): CartLine[] {
    return Array.from({ length: n }, (_, i) => ({ productId: i + 1, quantity }));
}

const stock10: StockInfo = { stock: 10, minimumOrderQuantity: 1 };
const stock5: StockInfo = { stock: 5, minimumOrderQuantity: 1 };

afterEach(() => {
    resetCartStoreForTests(null);
});

describe('cartStore constants', () => {
    it('AC-1: stores the cart under the localStorage key "cart"', () => {
        expect(CART_KEY).toBe('cart');
    });

    it('AC-10: allows at most 50 lines', () => {
        expect(MAX_LINES).toBe(50);
    });
});

describe('canAdd (FR-2)', () => {
    it('AC-1: a product with stock >= minimumOrderQuantity and stock > 0 can be added', () => {
        expect(canAdd({ stock: 10, minimumOrderQuantity: 3 })).toBe(true);
        expect(canAdd({ stock: 3, minimumOrderQuantity: 3 })).toBe(true);
        expect(canAdd({ stock: 1, minimumOrderQuantity: 1 })).toBe(true);
    });

    it('AC-1: a product with stock 0 or stock below minimumOrderQuantity cannot be added', () => {
        expect(canAdd({ stock: 0, minimumOrderQuantity: 1 })).toBe(false);
        expect(canAdd({ stock: 2, minimumOrderQuantity: 3 })).toBe(false);
    });
});

describe('validateQuantity (FR-2)', () => {
    const p: StockInfo = { stock: 10, minimumOrderQuantity: 3 };

    it('AC-1: accepts a whole number from minimumOrderQuantity to stock, trimmed', () => {
        expect(validateQuantity('3', p)).toBe(3);
        expect(validateQuantity('10', p)).toBe(10);
        expect(validateQuantity(' 5 ', p)).toBe(5);
    });

    it('AC-1: rejects empty, non-integer, negative and out-of-range input', () => {
        for (const input of ['', '   ', '2', '11', '2.5', 'abc', '-1', '1e1', '5a']) {
            expect(validateQuantity(input, p), `input ${JSON.stringify(input)}`).toBeNull();
        }
    });
});

describe('addToCart (FR-5)', () => {
    it('AC-1: adds a new line at the end when the product is not in the cart', () => {
        const before: CartLine[] = [{ productId: 3, quantity: 1 }];
        const result = addToCart(before, 7, 2, stock10);
        expect(result).toEqual({
            kind: 'added',
            lines: [
                { productId: 3, quantity: 1 },
                { productId: 7, quantity: 2 },
            ],
        });
        expect(before).toEqual([{ productId: 3, quantity: 1 }]);
    });

    it('AC-1: increases the line quantity by n when line + n <= stock', () => {
        const before: CartLine[] = [{ productId: 7, quantity: 2 }];
        const result = addToCart(before, 7, 3, stock5);
        expect(result).toEqual({ kind: 'added', lines: [{ productId: 7, quantity: 5 }] });
        expect(before).toEqual([{ productId: 7, quantity: 2 }]);
    });

    it('AC-1: a new line with n above stock is set to stock (capped)', () => {
        const result = addToCart([], 7, 8, stock5);
        expect(result).toEqual({ kind: 'capped', lines: [{ productId: 7, quantity: 5 }], stock: 5 });
    });

    it('AC-8: a line with quantity 3, stock 5, add 4 -> quantity 5, capped with stock 5', () => {
        const before: CartLine[] = [
            { productId: 1, quantity: 1 },
            { productId: 7, quantity: 3 },
        ];
        const result = addToCart(before, 7, 4, stock5);
        expect(result).toEqual({
            kind: 'capped',
            lines: [
                { productId: 1, quantity: 1 },
                { productId: 7, quantity: 5 },
            ],
            stock: 5,
        });
        expect(before[1]).toEqual({ productId: 7, quantity: 3 });
    });

    it('AC-9: a line already at stock 5 stays 5 (at-stock), lines unchanged', () => {
        const before: CartLine[] = [{ productId: 7, quantity: 5 }];
        const result = addToCart(before, 7, 1, stock5);
        expect(result.kind).toBe('at-stock');
        expect(result).toMatchObject({ stock: 5 });
        expect(result.lines).toBe(before);
        expect(result.lines).toEqual([{ productId: 7, quantity: 5 }]);
    });

    it('AC-10: a cart with 50 lines does not take a new product (full), lines unchanged', () => {
        const before = lines(50);
        const result = addToCart(before, 51, 1, stock10);
        expect(result.kind).toBe('full');
        expect(result.lines).toBe(before);
        expect(result.lines).toHaveLength(50);
        expect(result.lines.some((l) => l.productId === 51)).toBe(false);
    });

    it('AC-10: a cart with 50 lines still adds to a product already in it', () => {
        const before = lines(50);
        const result = addToCart(before, 10, 2, stock10);
        expect(result.kind).toBe('added');
        expect(result.lines).toHaveLength(50);
        expect(result.lines[9]).toEqual({ productId: 10, quantity: 3 });
    });

    it('AC-1: throws RangeError when the product cannot be added or n is not an integer >= 1', () => {
        expect(() => addToCart([], 7, 1, { stock: 0, minimumOrderQuantity: 1 })).toThrow(RangeError);
        expect(() => addToCart([], 7, 1, { stock: 2, minimumOrderQuantity: 3 })).toThrow(RangeError);
        expect(() => addToCart([], 7, 0, stock10)).toThrow(RangeError);
        expect(() => addToCart([], 7, 1.5, stock10)).toThrow(RangeError);
        expect(() => addToCart([], 7, -1, stock10)).toThrow(RangeError);
    });
});

describe('setQuantity, removeLine, cartCount', () => {
    const before: CartLine[] = [
        { productId: 1, quantity: 2 },
        { productId: 2, quantity: 3 },
    ];

    it('AC-22: setQuantity changes one line without mutating the input', () => {
        const after = setQuantity(before, 2, 4);
        expect(after).toEqual([
            { productId: 1, quantity: 2 },
            { productId: 2, quantity: 4 },
        ]);
        expect(before[1].quantity).toBe(3);
    });

    it('AC-22: setQuantity with an unknown productId returns the same array', () => {
        expect(setQuantity(before, 99, 4)).toBe(before);
    });

    it('AC-22: setQuantity throws RangeError for a quantity that is not an integer >= 1', () => {
        expect(() => setQuantity(before, 1, 0)).toThrow(RangeError);
        expect(() => setQuantity(before, 1, 2.5)).toThrow(RangeError);
    });

    it('AC-22: removeLine removes one line; an unknown productId returns the same array', () => {
        expect(removeLine(before, 1)).toEqual([{ productId: 2, quantity: 3 }]);
        expect(before).toHaveLength(2);
        expect(removeLine(before, 99)).toBe(before);
    });

    it('AC-28: cartCount is the sum of the quantities', () => {
        expect(cartCount([])).toBe(0);
        expect(cartCount(before)).toBe(5);
    });
});

describe('parseCart (FR-12)', () => {
    it('AC-27: missing, non-JSON or non-array data gives an empty cart', () => {
        expect(parseCart(null)).toEqual([]);
        expect(parseCart('not json')).toEqual([]);
        expect(parseCart('{"a":1}')).toEqual([]);
        expect(parseCart('"text"')).toEqual([]);
        expect(parseCart('42')).toEqual([]);
        expect(parseCart('null')).toEqual([]);
    });

    it('AC-28: drops invalid lines and merges duplicates at the place of the first', () => {
        const raw =
            '[{"productId":1,"quantity":2},{"productId":2,"quantity":"x"},{"productId":3,"quantity":0},{"productId":1,"quantity":1}]';
        const parsed = parseCart(raw);
        expect(parsed).toEqual([{ productId: 1, quantity: 3 }]);
        expect(cartCount(parsed)).toBe(3);
    });

    it('AC-28: drops lines that are not objects or have a non-positive-integer id or quantity', () => {
        const raw = JSON.stringify([
            null,
            5,
            'x',
            [1, 2],
            { productId: 0, quantity: 1 },
            { productId: -2, quantity: 1 },
            { productId: 1.5, quantity: 1 },
            { productId: '4', quantity: 1 },
            { productId: 4, quantity: 1.5 },
            { productId: 4 },
            { quantity: 2 },
            { productId: 8, quantity: 2 },
            { productId: 9, quantity: 1 },
            { productId: 8, quantity: 3 },
        ]);
        expect(parseCart(raw)).toEqual([
            { productId: 8, quantity: 5 },
            { productId: 9, quantity: 1 },
        ]);
    });

    it('AC-28: keeps only the first 50 lines after merging (assumption A-3)', () => {
        const raw = JSON.stringify([...lines(55), { productId: 1, quantity: 4 }]);
        const parsed = parseCart(raw);
        expect(parsed).toHaveLength(50);
        expect(parsed[0]).toEqual({ productId: 1, quantity: 5 });
        expect(parsed[49]).toEqual({ productId: 50, quantity: 1 });
    });

    it('AC-28: stored lines hold only productId and quantity', () => {
        const parsed = parseCart('[{"productId":7,"quantity":2,"price":9.99,"title":"Lamp"}]');
        expect(parsed).toEqual([{ productId: 7, quantity: 2 }]);
        expect(Object.keys(parsed[0]).sort()).toEqual(['productId', 'quantity']);
    });
});

describe('createCartStore', () => {
    it('AC-1: adding product 7 qty 2 to an empty cart writes exactly one line { productId, quantity }', () => {
        const storage = memoryStorage();
        const store = createCartStore(storage, null);
        const result = store.add(7, 2, stock10);
        expect(result.kind).toBe('added');
        expect(store.getSnapshot()).toEqual([{ productId: 7, quantity: 2 }]);
        expect(storage.setItem).toHaveBeenCalledWith(CART_KEY, expect.any(String));
        const saved = stored(storage) as Record<string, unknown>[];
        expect(saved).toEqual([{ productId: 7, quantity: 2 }]);
        expect(Object.keys(saved[0]).sort()).toEqual(['productId', 'quantity']);
    });

    it('AC-1: with a throwing setItem the line stays in memory and nothing throws (A-1)', () => {
        const storage = throwingStorage();
        let store!: ReturnType<typeof createCartStore>;
        expect(() => {
            store = createCartStore(storage, null);
        }).not.toThrow();
        expect(store.getSnapshot()).toEqual([]);
        const listener = vi.fn();
        store.subscribe(listener);
        expect(() => store.add(7, 2, stock10)).not.toThrow();
        expect(store.getSnapshot()).toEqual([{ productId: 7, quantity: 2 }]);
        expect(listener).toHaveBeenCalled();
        expect(() => store.setQuantity(7, 3)).not.toThrow();
        expect(store.getSnapshot()).toEqual([{ productId: 7, quantity: 3 }]);
        expect(() => store.clear()).not.toThrow();
        expect(store.getSnapshot()).toEqual([]);
    });

    it('AC-1: works with no storage and no events (server)', () => {
        const store = createCartStore(null, null);
        expect(store.getSnapshot()).toEqual([]);
        store.add(7, 2, stock10);
        expect(store.getSnapshot()).toEqual([{ productId: 7, quantity: 2 }]);
    });

    it('AC-1: getSnapshot keeps the same reference until the cart changes; getServerSnapshot is a fixed empty array', () => {
        const store = createCartStore(memoryStorage(), null);
        const first = store.getSnapshot();
        expect(store.getSnapshot()).toBe(first);
        store.add(7, 2, stock10);
        const second = store.getSnapshot();
        expect(second).not.toBe(first);
        expect(store.getSnapshot()).toBe(second);
        expect(store.getServerSnapshot()).toEqual([]);
        expect(store.getServerSnapshot()).toBe(store.getServerSnapshot());
    });

    it('AC-1: notifies subscribers on every change, and not after unsubscribe', () => {
        const store = createCartStore(memoryStorage(), null);
        const listener = vi.fn();
        const unsubscribe = store.subscribe(listener);
        store.add(7, 2, stock10);
        expect(listener).toHaveBeenCalledTimes(1);
        unsubscribe();
        store.add(7, 1, stock10);
        expect(listener).toHaveBeenCalledTimes(1);
    });

    it('AC-8: store.add caps at stock and saves the capped quantity', () => {
        const storage = memoryStorage({ [CART_KEY]: '[{"productId":7,"quantity":3}]' });
        const store = createCartStore(storage, null);
        const result = store.add(7, 4, stock5);
        expect(result).toMatchObject({ kind: 'capped', stock: 5 });
        expect(store.getSnapshot()).toEqual([{ productId: 7, quantity: 5 }]);
        expect(stored(storage)).toEqual([{ productId: 7, quantity: 5 }]);
    });

    it('AC-9: store.add at stock changes nothing and does not notify', () => {
        const storage = memoryStorage({ [CART_KEY]: '[{"productId":7,"quantity":5}]' });
        const store = createCartStore(storage, null);
        const before = store.getSnapshot();
        const listener = vi.fn();
        store.subscribe(listener);
        const result = store.add(7, 1, stock5);
        expect(result).toMatchObject({ kind: 'at-stock', stock: 5 });
        expect(store.getSnapshot()).toBe(before);
        expect(listener).not.toHaveBeenCalled();
    });

    it('AC-10: store.add on a full cart keeps the same 50 lines', () => {
        const storage = memoryStorage({ [CART_KEY]: JSON.stringify(lines(50)) });
        const store = createCartStore(storage, null);
        const result = store.add(51, 1, stock10);
        expect(result.kind).toBe('full');
        expect(store.getSnapshot()).toEqual(lines(50));
        expect(stored(storage)).toEqual(lines(50));
    });

    it('AC-22: clear empties the cart, writes "[]" and notifies listeners', () => {
        const storage = memoryStorage({
            [CART_KEY]: '[{"productId":1,"quantity":2},{"productId":2,"quantity":3}]',
        });
        const store = createCartStore(storage, null);
        expect(store.getSnapshot()).toHaveLength(2);
        const listener = vi.fn();
        store.subscribe(listener);
        store.clear();
        expect(store.getSnapshot()).toEqual([]);
        expect(storage.data.get(CART_KEY)).toBe('[]');
        expect(listener).toHaveBeenCalled();
    });

    it('AC-22: remove and setQuantity update the lines and the storage', () => {
        const storage = memoryStorage({
            [CART_KEY]: '[{"productId":1,"quantity":2},{"productId":2,"quantity":3}]',
        });
        const store = createCartStore(storage, null);
        store.setQuantity(2, 4);
        expect(stored(storage)).toEqual([
            { productId: 1, quantity: 2 },
            { productId: 2, quantity: 4 },
        ]);
        store.remove(1);
        expect(store.getSnapshot()).toEqual([{ productId: 2, quantity: 4 }]);
        expect(stored(storage)).toEqual([{ productId: 2, quantity: 4 }]);
    });

    it('AC-26: a new store on the same storage reads the same lines and quantities', () => {
        const storage = memoryStorage();
        const a = createCartStore(storage, null);
        a.add(7, 2, stock10);
        a.add(3, 4, stock10);
        const b = createCartStore(storage, null);
        expect(b.getSnapshot()).toEqual([
            { productId: 7, quantity: 2 },
            { productId: 3, quantity: 4 },
        ]);
    });

    it('AC-27: invalid stored data gives an empty cart without throwing', () => {
        for (const raw of ['not json', '{"a":1}']) {
            const storage = memoryStorage({ [CART_KEY]: raw });
            let store!: ReturnType<typeof createCartStore>;
            expect(() => {
                store = createCartStore(storage, null);
            }).not.toThrow();
            expect(store.getSnapshot()).toEqual([]);
        }
    });

    it('AC-28: the store loads the AC-28 data as one line of quantity 3', () => {
        const storage = memoryStorage({
            [CART_KEY]:
                '[{"productId":1,"quantity":2},{"productId":2,"quantity":"x"},{"productId":3,"quantity":0},{"productId":1,"quantity":1}]',
        });
        const store = createCartStore(storage, null);
        expect(store.getSnapshot()).toEqual([{ productId: 1, quantity: 3 }]);
        expect(cartCount(store.getSnapshot())).toBe(3);
    });

    it('AC-32: a storage event for key "cart" from another tab updates the lines and notifies', () => {
        const store = createCartStore(memoryStorage(), window);
        const listener = vi.fn();
        store.subscribe(listener);
        window.dispatchEvent(
            new StorageEvent('storage', { key: CART_KEY, newValue: '[{"productId":7,"quantity":2}]' }),
        );
        expect(store.getSnapshot()).toEqual([{ productId: 7, quantity: 2 }]);
        expect(listener).toHaveBeenCalled();
    });

    it('AC-32: a storage event with key null (storage cleared) re-parses newValue', () => {
        const storage = memoryStorage({ [CART_KEY]: '[{"productId":7,"quantity":2}]' });
        const store = createCartStore(storage, window);
        expect(store.getSnapshot()).toHaveLength(1);
        const listener = vi.fn();
        store.subscribe(listener);
        window.dispatchEvent(new StorageEvent('storage', { key: null, newValue: null }));
        expect(store.getSnapshot()).toEqual([]);
        expect(listener).toHaveBeenCalled();
    });

    it('AC-32: a storage event for another key does not change the cart', () => {
        const storage = memoryStorage({ [CART_KEY]: '[{"productId":7,"quantity":2}]' });
        const store = createCartStore(storage, window);
        const before = store.getSnapshot();
        window.dispatchEvent(new StorageEvent('storage', { key: 'theme', newValue: 'dark' }));
        expect(store.getSnapshot()).toBe(before);
    });

    it('AC-32: invalid data in a storage event gives an empty cart without throwing', () => {
        const storage = memoryStorage({ [CART_KEY]: '[{"productId":7,"quantity":2}]' });
        const store = createCartStore(storage, window);
        expect(() =>
            window.dispatchEvent(new StorageEvent('storage', { key: CART_KEY, newValue: 'not json' })),
        ).not.toThrow();
        expect(store.getSnapshot()).toEqual([]);
    });
});

describe('app-wide cartStore and resetCartStoreForTests', () => {
    it('AC-26: the app-wide store reads window.localStorage', () => {
        resetCartStoreForTests('[{"productId":7,"quantity":2}]');
        expect(localStorage.getItem(CART_KEY)).toBe('[{"productId":7,"quantity":2}]');
        expect(cartStore.getSnapshot()).toEqual([{ productId: 7, quantity: 2 }]);
    });

    it('AC-1: adding through the app-wide store writes window.localStorage', () => {
        resetCartStoreForTests(null);
        expect(cartStore.getSnapshot()).toEqual([]);
        cartStore.add(7, 2, stock10);
        expect(JSON.parse(localStorage.getItem(CART_KEY) ?? 'null')).toEqual([{ productId: 7, quantity: 2 }]);
    });

    it('AC-26: resetCartStoreForTests() re-reads localStorage and notifies listeners', () => {
        resetCartStoreForTests(null);
        const listener = vi.fn();
        const unsubscribe = cartStore.subscribe(listener);
        localStorage.setItem(CART_KEY, '[{"productId":3,"quantity":1}]');
        resetCartStoreForTests();
        expect(cartStore.getSnapshot()).toEqual([{ productId: 3, quantity: 1 }]);
        expect(listener).toHaveBeenCalled();
        unsubscribe();
    });

    it('AC-26: resetCartStoreForTests(null) removes the key and empties the store', () => {
        resetCartStoreForTests('[{"productId":3,"quantity":1}]');
        resetCartStoreForTests(null);
        expect(localStorage.getItem(CART_KEY)).toBeNull();
        expect(cartStore.getSnapshot()).toEqual([]);
    });
});
