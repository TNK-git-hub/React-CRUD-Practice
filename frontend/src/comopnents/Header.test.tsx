import { describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToastContext } from '../hooks/useToast';
import { resetCartStoreForTests } from '../cart/cartStore';
import { T } from '../cart/cartTexts';
import Header from './Header';

// Render wrapper (plan 3.8)
function renderWithProviders(ui: ReactNode) {
    const showToast = vi.fn();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
        <QueryClientProvider client={client}>
            <ToastContext value={showToast}>{ui}</ToastContext>
        </QueryClientProvider>,
    );
}

describe('Header cart badge', () => {
    it('AC-11: with an empty cart the header shows the cart icon linking to /cart with no bubble', () => {
        renderWithProviders(<Header theme="light" toggleTheme={vi.fn()} />);

        const link = screen.getByRole('link', { name: T.cartTitle });
        expect(link).toHaveAttribute('href', '/cart');
        expect(screen.queryByTestId('cart-badge-count')).not.toBeInTheDocument();
    });

    it('AC-12: with lines of quantity 2 and 3 the header badge shows 5', () => {
        resetCartStoreForTests(JSON.stringify([{ productId: 1, quantity: 2 }, { productId: 2, quantity: 3 }]));
        renderWithProviders(<Header theme="light" toggleTheme={vi.fn()} />);

        expect(screen.getByTestId('cart-badge-count')).toHaveTextContent('5');
    });
});
