import { describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToastContext } from '../../hooks/useToast';
import { CART_KEY, resetCartStoreForTests, type CartLine } from '../../cart/cartStore';
import { T } from '../../cart/cartTexts';
import type { Product } from '../../types/product';
import AddToCart from './AddToCart';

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

function storedCart(): unknown {
    const raw = localStorage.getItem(CART_KEY);
    return raw === null ? null : JSON.parse(raw);
}

function makeProduct(over: Partial<Product>): Product {
    return {
        id: 7, title: 'Lamp', description: null, category: 'home', brand: null, sku: null,
        price: 19.99, discountPercentage: 0, rating: 4, stock: 10, minimumOrderQuantity: 1,
        availabilityStatus: 'In Stock', weight: null, dimensions: { width: null, height: null, depth: null },
        warrantyInformation: null, shippingInformation: null, returnPolicy: null, thumbnail: null, reviewCount: 0,
        tags: [], images: [], reviews: [],
        meta: { barcode: null, qrCode: null, createdAt: '2026-01-01', updatedAt: '2026-01-01' },
        ...over,
    };
}

const input = () => screen.getByRole('textbox', { name: T.quantityLabel });
const addButton = () => screen.getByRole('button', { name: T.addButton });

describe('AddToCart', () => {
    it('AC-2: a product with minimum 3 and stock 10 shows quantity 3 and an enabled add button', () => {
        renderWithProviders(<AddToCart product={makeProduct({ minimumOrderQuantity: 3, stock: 10 })} />);

        expect(input()).toHaveValue('3');
        expect(addButton()).toBeEnabled();
        expect(screen.queryByText(T.quantityError(3, 10))).not.toBeInTheDocument();
    });

    it.each(['2', '11', '2.5', ''])('AC-3: typing "%s" shows the quantity error and disables the add button', async (value) => {
        const user = userEvent.setup();
        renderWithProviders(<AddToCart product={makeProduct({ minimumOrderQuantity: 3, stock: 10 })} />);

        await user.clear(input());
        if (value) await user.type(input(), value);

        expect(input()).toHaveValue(value);
        expect(screen.getByText('Số lượng phải là số nguyên từ 3 đến 10')).toBeInTheDocument();
        expect(addButton()).toBeDisabled();
    });

    it('AC-3: a valid value again removes the error and enables the add button', async () => {
        const user = userEvent.setup();
        renderWithProviders(<AddToCart product={makeProduct({ minimumOrderQuantity: 3, stock: 10 })} />);

        await user.clear(input());
        await user.type(input(), '11');
        expect(addButton()).toBeDisabled();

        await user.clear(input());
        await user.type(input(), '5');
        expect(screen.queryByText(T.quantityError(3, 10))).not.toBeInTheDocument();
        expect(addButton()).toBeEnabled();
    });

    it.each([
        { stock: 0, minimumOrderQuantity: 1 },
        { stock: 2, minimumOrderQuantity: 3 },
    ])('AC-4: stock $stock with minimum $minimumOrderQuantity disables the add button and shows "Hết hàng"', (p) => {
        renderWithProviders(<AddToCart product={makeProduct(p)} />);

        expect(addButton()).toBeDisabled();
        expect(screen.getByText('Hết hàng')).toBeInTheDocument();
    });

    it('AC-6: quantity 4 of "Lamp" (min 2, stock 5) adds one line of 4 and shows the added toast', async () => {
        const user = userEvent.setup();
        const { showToast } = renderWithProviders(
            <AddToCart product={makeProduct({ id: 7, title: 'Lamp', minimumOrderQuantity: 2, stock: 5 })} />,
        );

        await user.clear(input());
        await user.type(input(), '4');
        await user.click(addButton());

        expect(storedCart()).toEqual([{ productId: 7, quantity: 4 }]);
        expect(showToast).toHaveBeenCalledTimes(1);
        expect(showToast).toHaveBeenCalledWith({ kind: 'info', message: 'Đã thêm 4 × Lamp vào giỏ' });
    });

    it('AC-8: adding 4 to a line of 3 with stock 5 sets the line to 5 and shows the capped toast', async () => {
        const user = userEvent.setup();
        seedCart([{ productId: 7, quantity: 3 }]);
        const { showToast } = renderWithProviders(
            <AddToCart product={makeProduct({ id: 7, minimumOrderQuantity: 1, stock: 5 })} />,
        );

        await user.clear(input());
        await user.type(input(), '4');
        await user.click(addButton());

        expect(storedCart()).toEqual([{ productId: 7, quantity: 5 }]);
        expect(showToast).toHaveBeenCalledWith({ kind: 'info', message: 'Đã giới hạn theo tồn kho: còn 5 sản phẩm' });
    });

    it('AC-9: adding to a line already at stock 5 keeps it at 5 and shows the at-stock toast', async () => {
        const user = userEvent.setup();
        seedCart([{ productId: 7, quantity: 5 }]);
        const { showToast } = renderWithProviders(
            <AddToCart product={makeProduct({ id: 7, minimumOrderQuantity: 1, stock: 5 })} />,
        );

        await user.click(addButton());

        expect(storedCart()).toEqual([{ productId: 7, quantity: 5 }]);
        expect(showToast).toHaveBeenCalledWith({ kind: 'info', message: 'Giỏ đã có tối đa 5 sản phẩm' });
    });
});
