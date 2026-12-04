import { describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToastContext } from '../hooks/useToast';
import { CART_KEY, resetCartStoreForTests, type CartLine } from '../cart/cartStore';
import { T } from '../cart/cartTexts';
import { productKeys } from '../api/queryKeys';
import type { Product } from '../types/product';
import CartBadge from '../comopnents/Cart/CartBadge';
import Cart from './Cart';

vi.mock('next/navigation', () => ({
    useRouter: () => ({ push: vi.fn() }),
    useParams: () => ({ id: '7' }),
    usePathname: () => '/',
}));

// Render wrapper (plan 3.8): the badge is rendered next to the cart page
function renderCart(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
    const showToast = vi.fn();
    const ui: ReactNode = (
        <>
            <CartBadge />
            <Cart />
        </>
    );
    const result = render(
        <QueryClientProvider client={client}>
            <ToastContext value={showToast}>{ui}</ToastContext>
        </QueryClientProvider>,
    );
    return { ...result, showToast, client };
}

function seedCart(lines: CartLine[]) {
    resetCartStoreForTests(JSON.stringify(lines));
}

function storedLines(): CartLine[] {
    return JSON.parse(localStorage.getItem(CART_KEY) ?? '[]');
}

function makeProduct(over: Partial<Product>): Product {
    return {
        id: 7, title: 'Lamp', description: 'A lamp', category: 'home', brand: 'Acme', sku: 'L-7',
        price: 10, discountPercentage: 0, rating: 4, stock: 10, minimumOrderQuantity: 1,
        availabilityStatus: 'In Stock', weight: null, dimensions: { width: null, height: null, depth: null },
        warrantyInformation: null, shippingInformation: null, returnPolicy: null, thumbnail: null, reviewCount: 0,
        tags: [], images: [], reviews: [],
        meta: { barcode: null, qrCode: null, createdAt: '2026-01-01', updatedAt: '2026-01-01' },
        ...over,
    };
}

type Reply = Product | 404 | 500 | 'pending';

// fetch mocked by product id (plan 3.8); a function reply is called on each request
function mockFetch(replies: Record<number, Reply | (() => Reply)>) {
    return vi.spyOn(globalThis, 'fetch').mockImplementation((input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
        const match = /\/products\/(\d+)$/.exec(url);
        const entry = match ? replies[Number(match[1])] : undefined;
        const reply = typeof entry === 'function' ? entry() : entry;
        if (reply === 'pending') return new Promise<Response>(() => {});
        if (reply === undefined || reply === 404) return Promise.resolve(new Response('{}', { status: 404 }));
        if (reply === 500) return Promise.resolve(new Response('{}', { status: 500 }));
        return Promise.resolve(new Response(JSON.stringify(reply), { status: 200 }));
    });
}

const grandTotal = () => screen.getByTestId('cart-grand-total');
const bubble = () => screen.queryByTestId('cart-badge-count');
const quantityInput = () => screen.getByLabelText(T.quantityLabel);

describe('Cart page', () => {
    it('AC-14: a line shows the image, the title linking to /products/7, the unit price, the quantity and the line total', async () => {
        const U = 'https://cdn.example.com/lamp.png';
        seedCart([{ productId: 7, quantity: 2 }]);
        mockFetch({ 7: makeProduct({ id: 7, title: 'Lamp', price: 19.99, thumbnail: U }) });
        const { container } = renderCart();

        expect(screen.getByRole('heading', { name: T.cartTitle })).toBeInTheDocument();
        const link = await screen.findByRole('link', { name: 'Lamp' });
        expect(link).toHaveAttribute('href', '/products/7');
        expect(container.querySelector(`img[src="${U}"]`)).not.toBeNull();
        expect(screen.getByText('$19.99')).toBeInTheDocument();
        expect(quantityInput()).toHaveDisplayValue('2');
        // line total and grand total
        expect(screen.getAllByText('$39.98').length).toBeGreaterThanOrEqual(2);
    });

    it('AC-15: lines 19.99 × 2 and 0.10 × 3 show line totals $39.98 and $0.30 and a grand total of $40.28', async () => {
        seedCart([{ productId: 1, quantity: 2 }, { productId: 2, quantity: 3 }]);
        mockFetch({
            1: makeProduct({ id: 1, title: 'Lamp', price: 19.99 }),
            2: makeProduct({ id: 2, title: 'Pen', price: 0.1 }),
        });
        renderCart();

        await screen.findByRole('link', { name: 'Pen' });
        await screen.findByRole('link', { name: 'Lamp' });
        expect(screen.getByText('$39.98')).toBeInTheDocument();
        expect(screen.getByText('$0.30')).toBeInTheDocument();
        await waitFor(() => expect(grandTotal()).toHaveTextContent('$40.28'));
    });

    it('AC-16: a line of 1 × 1234.5 shows the unit price and the grand total as $1,234.50', async () => {
        seedCart([{ productId: 3, quantity: 1 }]);
        mockFetch({ 3: makeProduct({ id: 3, title: 'Sofa', price: 1234.5 }) });
        renderCart();

        await screen.findByRole('link', { name: 'Sofa' });
        expect(screen.getAllByText('$1,234.50').length).toBeGreaterThanOrEqual(2);
        await waitFor(() => expect(grandTotal()).toHaveTextContent('$1,234.50'));
    });

    it('AC-17: the line shows the current price from GET /products/:id, not the cached one', async () => {
        const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
        client.setQueryData(productKeys.detail(7), makeProduct({ id: 7, title: 'Lamp', price: 10 }));
        seedCart([{ productId: 7, quantity: 1 }]);
        const fetchSpy = mockFetch({ 7: makeProduct({ id: 7, title: 'Lamp', price: 12 }) });
        renderCart(client);

        expect((await screen.findAllByText('$12.00')).length).toBeGreaterThanOrEqual(1);
        expect(screen.queryByText('$10.00')).not.toBeInTheDocument();
        expect(fetchSpy).toHaveBeenCalled();
    });

    it('AC-18: an empty cart shows "Giỏ hàng trống" with a link "Tiếp tục mua sắm" to the product list', () => {
        const fetchSpy = mockFetch({});
        renderCart();

        expect(screen.getByRole('heading', { name: T.cartTitle })).toBeInTheDocument();
        expect(screen.getByText('Giỏ hàng trống')).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Tiếp tục mua sắm' })).toHaveAttribute('href', '/');
        expect(fetchSpy).not.toHaveBeenCalled();
    });

    it('AC-19: typing 4 and pressing Enter saves it; the line total, the grand total and the badge update', async () => {
        const user = userEvent.setup();
        seedCart([{ productId: 5, quantity: 2 }]);
        mockFetch({ 5: makeProduct({ id: 5, title: 'Chair', price: 10, minimumOrderQuantity: 2, stock: 6 }) });
        renderCart();

        await screen.findByRole('link', { name: 'Chair' });
        const input = quantityInput();
        await user.clear(input);
        await user.type(input, '4{Enter}');

        await waitFor(() => expect(grandTotal()).toHaveTextContent('$40.00'));
        expect(screen.getAllByText('$40.00').length).toBeGreaterThanOrEqual(2);
        expect(bubble()).toHaveTextContent('4');
        expect(storedLines()).toEqual([{ productId: 5, quantity: 4 }]);
    });

    it('AC-20: typing 7, 1 or 2.5 and leaving the input keeps the stored quantity 2 and shows the quantity error', async () => {
        const user = userEvent.setup();
        seedCart([{ productId: 5, quantity: 2 }]);
        mockFetch({ 5: makeProduct({ id: 5, title: 'Chair', price: 10, minimumOrderQuantity: 2, stock: 6 }) });
        renderCart();

        await screen.findByRole('link', { name: 'Chair' });
        for (const value of ['7', '1', '2.5']) {
            const input = quantityInput();
            await user.clear(input);
            await user.type(input, value);
            await user.tab();

            expect(await screen.findByText('Số lượng phải là số nguyên từ 2 đến 6')).toBeInTheDocument();
            expect(storedLines()).toEqual([{ productId: 5, quantity: 2 }]);
            expect(bubble()).toHaveTextContent('2');
        }
    });

    it('AC-21: removing the first of two lines leaves the second, a grand total of $3.00 and a badge of 3', async () => {
        const user = userEvent.setup();
        seedCart([{ productId: 1, quantity: 2 }, { productId: 2, quantity: 3 }]);
        mockFetch({
            1: makeProduct({ id: 1, title: 'Lamp', price: 10 }),
            2: makeProduct({ id: 2, title: 'Pen', price: 1 }),
        });
        renderCart();

        await screen.findByRole('link', { name: 'Lamp' });
        await screen.findByRole('link', { name: 'Pen' });
        await user.click(screen.getAllByRole('button', { name: T.removeButton })[0]);

        await waitFor(() => expect(screen.queryByRole('link', { name: 'Lamp' })).not.toBeInTheDocument());
        expect(screen.getByRole('link', { name: 'Pen' })).toBeInTheDocument();
        expect(grandTotal()).toHaveTextContent('$3.00');
        expect(bubble()).toHaveTextContent('3');
        expect(storedLines()).toEqual([{ productId: 2, quantity: 3 }]);
    });

    it('AC-22: "Xoá giỏ hàng" shows the empty state, leaves no lines in localStorage and hides the badge bubble', async () => {
        const user = userEvent.setup();
        seedCart([{ productId: 1, quantity: 2 }, { productId: 2, quantity: 3 }]);
        mockFetch({
            1: makeProduct({ id: 1, title: 'Lamp', price: 10 }),
            2: makeProduct({ id: 2, title: 'Pen', price: 1 }),
        });
        renderCart();

        await screen.findByRole('link', { name: 'Lamp' });
        await user.click(screen.getByRole('button', { name: T.clearButton }));

        expect(await screen.findByText(T.empty)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: T.continueShopping })).toHaveAttribute('href', '/');
        expect(storedLines()).toEqual([]);
        expect(bubble()).not.toBeInTheDocument();
    });

    it('AC-23: a line whose product returns 404 shows "Sản phẩm không còn tồn tại", is left out of the grand total and can be removed', async () => {
        const user = userEvent.setup();
        seedCart([{ productId: 99, quantity: 1 }, { productId: 2, quantity: 3 }]);
        mockFetch({ 99: 404, 2: makeProduct({ id: 2, title: 'Pen', price: 1 }) });
        renderCart();

        expect(await screen.findByText('Sản phẩm không còn tồn tại')).toBeInTheDocument();
        await screen.findByRole('link', { name: 'Pen' });
        expect(screen.getAllByLabelText(T.quantityLabel)).toHaveLength(1);
        await waitFor(() => expect(grandTotal()).toHaveTextContent('$3.00'));

        await user.click(screen.getAllByRole('button', { name: T.removeButton })[0]);

        await waitFor(() => expect(screen.queryByText(T.unavailable)).not.toBeInTheDocument());
        expect(storedLines()).toEqual([{ productId: 2, quantity: 3 }]);
    });

    it('AC-24: a line of 8 for a product with stock 5 shows "Chỉ còn 5 sản phẩm" and keeps quantity 8', async () => {
        seedCart([{ productId: 4, quantity: 8 }]);
        mockFetch({ 4: makeProduct({ id: 4, title: 'Mug', stock: 5, minimumOrderQuantity: 1 }) });
        renderCart();

        expect(await screen.findByText('Chỉ còn 5 sản phẩm')).toBeInTheDocument();
        expect(quantityInput()).toHaveDisplayValue('8');
        expect(storedLines()).toEqual([{ productId: 4, quantity: 8 }]);
    });

    it('AC-25: a line of 2 for a product with minimum 3 shows "Tối thiểu 3 sản phẩm" and keeps quantity 2', async () => {
        seedCart([{ productId: 4, quantity: 2 }]);
        mockFetch({ 4: makeProduct({ id: 4, title: 'Mug', stock: 10, minimumOrderQuantity: 3 }) });
        renderCart();

        expect(await screen.findByText('Tối thiểu 3 sản phẩm')).toBeInTheDocument();
        expect(quantityInput()).toHaveDisplayValue('2');
        expect(storedLines()).toEqual([{ productId: 4, quantity: 2 }]);
    });

    it('AC-31: each of 20 lines shows a skeleton while its product is loading', () => {
        const lines = Array.from({ length: 20 }, (_, i) => ({ productId: i + 1, quantity: 1 }));
        seedCart(lines);
        const replies: Record<number, Reply> = {};
        for (const l of lines) replies[l.productId] = 'pending';
        const fetchSpy = mockFetch(replies);
        renderCart();

        expect(screen.getAllByTestId('cart-line-skeleton')).toHaveLength(20);
        expect(fetchSpy).toHaveBeenCalledTimes(20);
    });

    it('AC-32: a cart change in another tab (storage event) updates /cart and the badge at once', async () => {
        seedCart([{ productId: 1, quantity: 2 }]);
        mockFetch({
            1: makeProduct({ id: 1, title: 'Lamp', price: 10 }),
            2: makeProduct({ id: 2, title: 'Pen', price: 1 }),
        });
        renderCart();

        await screen.findByRole('link', { name: 'Lamp' });
        expect(bubble()).toHaveTextContent('2');

        const newValue = JSON.stringify([{ productId: 1, quantity: 2 }, { productId: 2, quantity: 3 }]);
        act(() => {
            window.dispatchEvent(new StorageEvent('storage', { key: CART_KEY, newValue }));
        });

        expect(bubble()).toHaveTextContent('5');
        expect(await screen.findByRole('link', { name: 'Pen' })).toBeInTheDocument();
    });

    it('AC-33: a line whose request fails with 500 shows the load error and "Thử lại", is left out of the total, and shows the product after a retry', async () => {
        const user = userEvent.setup();
        let calls = 0;
        seedCart([{ productId: 6, quantity: 1 }, { productId: 2, quantity: 3 }]);
        mockFetch({
            6: () => (++calls === 1 ? 500 : makeProduct({ id: 6, title: 'Lamp', price: 10 })),
            2: makeProduct({ id: 2, title: 'Pen', price: 1 }),
        });
        renderCart();

        expect(await screen.findByText('Không tải được sản phẩm')).toBeInTheDocument();
        await screen.findByRole('link', { name: 'Pen' });
        await waitFor(() => expect(grandTotal()).toHaveTextContent('$3.00'));
        expect(screen.getAllByRole('button', { name: T.removeButton })).toHaveLength(2);

        await user.click(screen.getByRole('button', { name: 'Thử lại' }));

        expect(await screen.findByRole('link', { name: 'Lamp' })).toBeInTheDocument();
        expect(screen.queryByText(T.loadError)).not.toBeInTheDocument();
        await waitFor(() => expect(grandTotal()).toHaveTextContent('$13.00'));
    });
});
