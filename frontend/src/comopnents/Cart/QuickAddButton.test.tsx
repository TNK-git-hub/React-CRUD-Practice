import { describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToastContext } from '../../hooks/useToast';
import { CART_KEY, resetCartStoreForTests, type CartLine } from '../../cart/cartStore';
import { T } from '../../cart/cartTexts';
import type { ProductSummary } from '../../types/product';
import QuickAddButton from './QuickAddButton';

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

function storedCart(): unknown {
    const raw = localStorage.getItem(CART_KEY);
    return raw === null ? null : JSON.parse(raw);
}

function makeSummary(over: Partial<ProductSummary>): ProductSummary {
    return {
        id: 9, title: 'Desk', description: null, category: 'home', brand: null, sku: null,
        price: 50, discountPercentage: 0, rating: 4, stock: 5, minimumOrderQuantity: 1,
        availabilityStatus: 'In Stock', weight: null, dimensions: { width: null, height: null, depth: null },
        warrantyInformation: null, shippingInformation: null, returnPolicy: null, thumbnail: null, reviewCount: 0,
        barcode: null, qrCode: null, createdAt: '2026-01-01', updatedAt: '2026-01-01',
        ...over,
    };
}

const addButton = () => screen.getByRole('button', { name: T.addButton });

describe('QuickAddButton', () => {
    it('AC-5: a product with stock 0 has a disabled quick add button', () => {
        renderWithProviders(<QuickAddButton product={makeSummary({ stock: 0 })} />);

        expect(addButton()).toBeDisabled();
    });

    it('AC-7: quick add of a product with minimum 2 adds one line of 2 and shows the added toast', async () => {
        const user = userEvent.setup();
        const { showToast } = renderWithProviders(
            <QuickAddButton product={makeSummary({ id: 9, title: 'Desk', minimumOrderQuantity: 2, stock: 5 })} />,
        );

        expect(addButton()).toBeEnabled();
        await user.click(addButton());

        expect(storedCart()).toEqual([{ productId: 9, quantity: 2 }]);
        expect(showToast).toHaveBeenCalledTimes(1);
        expect(showToast).toHaveBeenCalledWith({ kind: 'info', message: T.added(2, 'Desk') });
    });

    it('AC-10: quick add of a new product to a cart of 50 lines changes nothing and shows the full toast', async () => {
        const user = userEvent.setup();
        const fifty: CartLine[] = Array.from({ length: 50 }, (_, i) => ({ productId: i + 1, quantity: 1 }));
        resetCartStoreForTests(JSON.stringify(fifty));
        const { showToast } = renderWithProviders(
            <QuickAddButton product={makeSummary({ id: 51, minimumOrderQuantity: 1, stock: 5 })} />,
        );

        await user.click(addButton());

        expect(storedCart()).toEqual(fifty);
        expect(showToast).toHaveBeenCalledWith({ kind: 'info', message: 'Giỏ hàng đã đủ 50 sản phẩm' });
    });
});
