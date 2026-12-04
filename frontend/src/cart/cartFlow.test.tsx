import { describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToastContext } from '../hooks/useToast';
import { CART_KEY, resetCartStoreForTests, type CartLine } from './cartStore';
import { T } from './cartTexts';
import type { Product, ProductSummary } from '../types/product';
import CartBadge from '../comopnents/Cart/CartBadge';
import AddToCart from '../comopnents/Cart/AddToCart';
import QuickAddButton from '../comopnents/Cart/QuickAddButton';
import ProductCard from '../comopnents/ProductListPageCom/ProductCard';
import ProductDetail from '../views/ProductDetail';
import Cart from '../views/Cart';

vi.mock('next/navigation', () => ({
    useRouter: () => ({ push: vi.fn() }),
    useParams: () => ({ id: '7' }),
    usePathname: () => '/',
}));

const BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'https://dummyjson.com';

// Render wrapper (plan 3.8)
function renderWithProviders(ui: ReactNode) {
    const showToast = vi.fn();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const result = render(
        <QueryClientProvider client={client}>
            <ToastContext value={showToast}>{ui}</ToastContext>
        </QueryClientProvider>,
    );
    return { ...result, showToast };
}

function seedCart(lines: CartLine[]) {
    resetCartStoreForTests(JSON.stringify(lines));
}

function storedLines(): CartLine[] {
    return JSON.parse(localStorage.getItem(CART_KEY) ?? '[]');
}

const base = {
    description: null, category: 'home', brand: null, sku: null, price: 10, discountPercentage: 0,
    rating: 4, availabilityStatus: 'In Stock', weight: null,
    dimensions: { width: null, height: null, depth: null },
    warrantyInformation: null, shippingInformation: null, returnPolicy: null, thumbnail: null, reviewCount: 0,
};

function makeProduct(over: Partial<Product>): Product {
    return {
        ...base, id: 7, title: 'Lamp', stock: 10, minimumOrderQuantity: 1,
        tags: [], images: [], reviews: [],
        meta: { barcode: null, qrCode: null, createdAt: '2026-01-01', updatedAt: '2026-01-01' },
        ...over,
    };
}

function makeSummary(over: Partial<ProductSummary>): ProductSummary {
    return {
        ...base, id: 9, title: 'Desk', stock: 10, minimumOrderQuantity: 1,
        barcode: null, qrCode: null, createdAt: '2026-01-01', updatedAt: '2026-01-01',
        ...over,
    };
}

type Reply = Product | 404 | 500;

function urlOf(input: RequestInfo | URL): string {
    return typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
}

// fetch mocked by product id (plan 3.8)
function mockFetch(replies: Record<number, Reply>) {
    return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
        const match = /\/products\/(\d+)$/.exec(urlOf(input));
        const reply = match ? replies[Number(match[1])] : undefined;
        if (reply === undefined || reply === 404) return new Response('{}', { status: 404 });
        if (reply === 500) return new Response('{}', { status: 500 });
        return new Response(JSON.stringify(reply), { status: 200 });
    });
}

// plan 3.7 AC-29 request check
function expectOnlyProductGets(fetchSpy: ReturnType<typeof mockFetch>) {
    expect(fetchSpy).toHaveBeenCalled();
    for (const [input, init] of fetchSpy.mock.calls) {
        const url = urlOf(input);
        const method = (init?.method ?? (input instanceof Request ? input.method : 'GET')).toUpperCase();
        expect(method).toBe('GET');
        expect(url.startsWith(BASE_URL)).toBe(true);
        const path = url.slice(BASE_URL.length);
        expect(/^\/products(\?.*)?$/.test(path) || /^\/products\/\d+$/.test(path)).toBe(true);
        expect(init?.credentials).toBeUndefined();
        const headers = new Headers(init?.headers);
        expect(headers.has('cookie')).toBe(false);
        expect(headers.has('authorization')).toBe(false);
    }
}

// Every text node (and accessible name) that holds a letter must be one of the allowed texts
function textsOf(container: HTMLElement): string[] {
    const texts: string[] = [];
    const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const text = (node.textContent ?? '').trim();
        if (text) texts.push(text);
    }
    for (const el of container.querySelectorAll('[aria-label], [title], img[alt], [placeholder]')) {
        for (const attr of ['aria-label', 'title', 'alt', 'placeholder']) {
            const value = el.getAttribute(attr)?.trim();
            if (value) texts.push(value);
        }
    }
    return texts.filter((t) => /\p{L}/u.test(t));
}

function expectOnlyAllowedTexts(container: HTMLElement, allowed: string[]) {
    const set = new Set(allowed);
    const extra = textsOf(container).filter((t) => !set.has(t) && !set.has(t.replace(/:\s*$/, '')));
    expect(extra).toEqual([]);
}

const staticTexts: string[] = (Object.values(T) as unknown[]).filter((v): v is string => typeof v === 'string');

describe('Cart whole flow', () => {
    it('AC-29: an anonymous visitor adds from the detail page and a list card, changes, removes and clears, and only GET /products requests are made', async () => {
        vi.spyOn(console, 'log').mockImplementation(() => {});
        const user = userEvent.setup();
        seedCart([{ productId: 1, quantity: 2 }, { productId: 2, quantity: 3 }]);
        const fetchSpy = mockFetch({
            1: makeProduct({ id: 1, title: 'Pen', price: 1 }),
            2: makeProduct({ id: 2, title: 'Cup', price: 2 }),
            7: makeProduct({ id: 7, title: 'Lamp', price: 19.99, stock: 10, minimumOrderQuantity: 1 }),
            9: makeProduct({ id: 9, title: 'Desk', price: 50, stock: 5, minimumOrderQuantity: 2 }),
        });

        // detail page add
        const detail = renderWithProviders(<ProductDetail />);
        await screen.findByRole('textbox', { name: T.quantityLabel });
        await user.click(screen.getByRole('button', { name: T.addButton }));
        expect(storedLines()).toEqual([
            { productId: 1, quantity: 2 }, { productId: 2, quantity: 3 }, { productId: 7, quantity: 1 },
        ]);
        detail.unmount();

        // list card add
        const card = renderWithProviders(
            <ProductCard product={makeSummary({ id: 9, title: 'Desk', stock: 5, minimumOrderQuantity: 2 })} onDelete={vi.fn()} />,
        );
        await user.click(screen.getByRole('button', { name: T.addButton }));
        expect(storedLines()).toContainEqual({ productId: 9, quantity: 2 });
        card.unmount();

        // /cart: change a quantity, remove a line, clear
        renderWithProviders(
            <>
                <CartBadge />
                <Cart />
            </>,
        );
        await screen.findByRole('link', { name: 'Pen' });
        await screen.findByRole('link', { name: 'Desk' });
        const input = screen.getAllByLabelText(T.quantityLabel)[0];
        await user.clear(input);
        await user.type(input, '4{Enter}');
        await waitFor(() => expect(storedLines()[0]).toEqual({ productId: 1, quantity: 4 }));

        await user.click(screen.getAllByRole('button', { name: T.removeButton })[1]);
        await waitFor(() => expect(storedLines().map((l) => l.productId)).toEqual([1, 7, 9]));

        await user.click(screen.getByRole('button', { name: T.clearButton }));
        expect(await screen.findByText(T.empty)).toBeInTheDocument();
        expect(storedLines()).toEqual([]);

        expectOnlyProductGets(fetchSpy);
    });

    it('AC-30: the detail page add form shows only FR-13 texts (normal, invalid quantity, out of stock)', async () => {
        const user = userEvent.setup();
        const product = makeProduct({ id: 7, title: 'Lamp', stock: 10, minimumOrderQuantity: 3 });
        const normal = renderWithProviders(<AddToCart product={product} />);
        expectOnlyAllowedTexts(normal.container, staticTexts);

        const input = screen.getByRole('textbox', { name: T.quantityLabel });
        await user.clear(input);
        await user.type(input, '2');
        expectOnlyAllowedTexts(normal.container, [...staticTexts, T.quantityError(3, 10)]);
        normal.unmount();

        const out = renderWithProviders(<AddToCart product={makeProduct({ stock: 0 })} />);
        expectOnlyAllowedTexts(out.container, staticTexts);
    });

    it('AC-30: the list card quick add and the badge show only FR-13 texts', () => {
        seedCart([{ productId: 1, quantity: 2 }]);
        const { container } = renderWithProviders(
            <>
                <QuickAddButton product={makeSummary({})} />
                <CartBadge />
            </>,
        );
        expectOnlyAllowedTexts(container, staticTexts);
    });

    it('AC-30: /cart with an empty cart shows only FR-13 texts', () => {
        mockFetch({});
        const { container } = renderWithProviders(<Cart />);
        expect(screen.getByText(T.empty)).toBeInTheDocument();
        expectOnlyAllowedTexts(container, staticTexts);
    });

    it('AC-30: /cart with a normal line, an unavailable line and warning lines shows only FR-13 texts and product titles', async () => {
        seedCart([
            { productId: 1, quantity: 2 },
            { productId: 99, quantity: 1 },
            { productId: 3, quantity: 8 },
            { productId: 4, quantity: 2 },
        ]);
        mockFetch({
            1: makeProduct({ id: 1, title: 'Lamp', price: 19.99 }),
            99: 404,
            3: makeProduct({ id: 3, title: 'Mug', price: 5, stock: 5, minimumOrderQuantity: 1 }),
            4: makeProduct({ id: 4, title: 'Vase', price: 7, stock: 10, minimumOrderQuantity: 3 }),
        });
        const { container } = renderWithProviders(<Cart />);

        await screen.findByRole('link', { name: 'Lamp' });
        await screen.findByText(T.unavailable);
        await screen.findByText(T.stockWarning(5));
        await screen.findByText(T.minWarning(3));

        expectOnlyAllowedTexts(container, [
            ...staticTexts, T.stockWarning(5), T.minWarning(3), 'Lamp', 'Mug', 'Vase',
        ]);
    });
});
