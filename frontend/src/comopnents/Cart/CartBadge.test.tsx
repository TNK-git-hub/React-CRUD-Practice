import { describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToastContext } from '../../hooks/useToast';
import { CART_KEY, resetCartStoreForTests, type CartLine } from '../../cart/cartStore';
import { T } from '../../cart/cartTexts';
import type { Product, ProductSummary } from '../../types/product';
import CartBadge from './CartBadge';
import AddToCart from './AddToCart';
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

function seedCart(lines: CartLine[]) {
    resetCartStoreForTests(JSON.stringify(lines));
}

const base = {
    description: null, category: 'home', brand: null, sku: null, price: 10, discountPercentage: 0,
    rating: 4, availabilityStatus: 'In Stock', weight: null,
    dimensions: { width: null, height: null, depth: null },
    warrantyInformation: null, shippingInformation: null, returnPolicy: null, thumbnail: null, reviewCount: 0,
};

function makeProduct(over: Partial<Product>): Product {
    return {
        ...base, id: 20, title: 'Chair', stock: 10, minimumOrderQuantity: 1,
        tags: [], images: [], reviews: [],
        meta: { barcode: null, qrCode: null, createdAt: '2026-01-01', updatedAt: '2026-01-01' },
        ...over,
    };
}

function makeSummary(over: Partial<ProductSummary>): ProductSummary {
    return {
        ...base, id: 30, title: 'Desk', stock: 10, minimumOrderQuantity: 1,
        barcode: null, qrCode: null, createdAt: '2026-01-01', updatedAt: '2026-01-01',
        ...over,
    };
}

const bubble = () => screen.queryByTestId('cart-badge-count');

describe('CartBadge', () => {
    it('AC-11: an empty cart shows the cart icon linking to /cart with no bubble', () => {
        renderWithProviders(<CartBadge />);

        const link = screen.getByRole('link', { name: T.cartTitle });
        expect(link).toHaveAttribute('href', '/cart');
        expect(bubble()).not.toBeInTheDocument();
    });

    it('AC-12: lines of quantity 2 and 3 show a bubble of 5', () => {
        seedCart([{ productId: 1, quantity: 2 }, { productId: 2, quantity: 3 }]);
        renderWithProviders(<CartBadge />);

        expect(bubble()).toHaveTextContent('5');
    });

    it('AC-13: adding 1 from the detail page add form makes the badge show 6 at once', async () => {
        const user = userEvent.setup();
        seedCart([{ productId: 1, quantity: 5 }]);
        renderWithProviders(
            <>
                <CartBadge />
                <AddToCart product={makeProduct({ id: 20, stock: 10, minimumOrderQuantity: 1 })} />
            </>,
        );
        expect(bubble()).toHaveTextContent('5');

        await user.click(screen.getByRole('button', { name: T.addButton }));

        expect(bubble()).toHaveTextContent('6');
    });

    it('AC-13: adding 1 from a list card quick add makes the badge show 6 at once', async () => {
        const user = userEvent.setup();
        seedCart([{ productId: 1, quantity: 5 }]);
        renderWithProviders(
            <>
                <CartBadge />
                <QuickAddButton product={makeSummary({ id: 30, stock: 10, minimumOrderQuantity: 1 })} />
            </>,
        );
        expect(bubble()).toHaveTextContent('5');

        await user.click(screen.getByRole('button', { name: T.addButton }));

        expect(bubble()).toHaveTextContent('6');
    });

    it('AC-32: a cart change in another tab (storage event) updates the badge without a reload', () => {
        renderWithProviders(<CartBadge />);
        expect(bubble()).not.toBeInTheDocument();

        const newValue = JSON.stringify([{ productId: 4, quantity: 2 }, { productId: 5, quantity: 1 }]);
        act(() => {
            localStorage.setItem(CART_KEY, newValue);
            window.dispatchEvent(new StorageEvent('storage', { key: CART_KEY, newValue }));
        });

        expect(bubble()).toHaveTextContent('3');
    });
});
