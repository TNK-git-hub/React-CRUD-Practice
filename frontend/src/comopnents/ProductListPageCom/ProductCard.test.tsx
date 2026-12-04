import { describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToastContext } from '../../hooks/useToast';
import { CART_KEY } from '../../cart/cartStore';
import { T } from '../../cart/cartTexts';
import type { ProductSummary } from '../../types/product';
import ProductCard from './ProductCard';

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

function makeSummary(over: Partial<ProductSummary>): ProductSummary {
    return {
        id: 9, title: 'Desk', description: null, category: 'home', brand: 'Acme', sku: null,
        price: 50, discountPercentage: 10, rating: 4, stock: 5, minimumOrderQuantity: 1,
        availabilityStatus: 'In Stock', weight: null, dimensions: { width: null, height: null, depth: null },
        warrantyInformation: null, shippingInformation: null, returnPolicy: null, thumbnail: null, reviewCount: 0,
        barcode: null, qrCode: null, createdAt: '2026-01-01', updatedAt: '2026-01-01',
        ...over,
    };
}

describe('ProductCard quick add', () => {
    it('AC-7: the card shows the quick add button outside its link, and it adds the minimum with a toast', async () => {
        vi.spyOn(console, 'log').mockImplementation(() => {});
        const user = userEvent.setup();
        const { showToast } = renderWithProviders(
            <ProductCard product={makeSummary({ id: 9, title: 'Desk', minimumOrderQuantity: 2, stock: 5 })} onDelete={vi.fn()} />,
        );

        const button = screen.getByRole('button', { name: T.addButton });
        expect(button.closest('a')).toBeNull();
        expect(button).toBeEnabled();

        await user.click(button);

        expect(JSON.parse(localStorage.getItem(CART_KEY) ?? 'null')).toEqual([{ productId: 9, quantity: 2 }]);
        expect(showToast).toHaveBeenCalledWith({ kind: 'info', message: T.added(2, 'Desk') });
    });

    it('AC-5: the card of a product with stock 0 has a disabled quick add button', () => {
        vi.spyOn(console, 'log').mockImplementation(() => {});
        renderWithProviders(<ProductCard product={makeSummary({ stock: 0 })} onDelete={vi.fn()} />);

        expect(screen.getByRole('button', { name: T.addButton })).toBeDisabled();
    });
});
