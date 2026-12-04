import { describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToastContext } from '../hooks/useToast';
import { CART_KEY } from '../cart/cartStore';
import { T } from '../cart/cartTexts';
import type { Product } from '../types/product';
import ProductDetail from './ProductDetail';

vi.mock('next/navigation', () => ({
    useRouter: () => ({ push: vi.fn() }),
    useParams: () => ({ id: '7' }),
    usePathname: () => '/',
}));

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

function makeProduct(over: Partial<Product>): Product {
    return {
        id: 7, title: 'Lamp', description: 'A lamp', category: 'home', brand: 'Acme', sku: 'L-7',
        price: 19.99, discountPercentage: 0, rating: 4, stock: 10, minimumOrderQuantity: 1,
        availabilityStatus: 'In Stock', weight: null, dimensions: { width: null, height: null, depth: null },
        warrantyInformation: null, shippingInformation: null, returnPolicy: null, thumbnail: null, reviewCount: 0,
        tags: [], images: [], reviews: [],
        meta: { barcode: null, qrCode: null, createdAt: '2026-01-01', updatedAt: '2026-01-01' },
        ...over,
    };
}

function mockProduct(product: Product) {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(JSON.stringify(product), { status: 200 }));
}

describe('ProductDetail add to cart', () => {
    it('AC-2: the detail page of a product with minimum 3 and stock 10 shows quantity 3 and an enabled add button', async () => {
        mockProduct(makeProduct({ minimumOrderQuantity: 3, stock: 10 }));
        renderWithProviders(<ProductDetail />);

        const input = await screen.findByRole('textbox', { name: T.quantityLabel });
        expect(input).toHaveValue('3');
        expect(screen.getByRole('button', { name: T.addButton })).toBeEnabled();
    });

    it('AC-4: the detail page of a product with stock 0 disables the add button and shows "Hết hàng"', async () => {
        mockProduct(makeProduct({ stock: 0 }));
        renderWithProviders(<ProductDetail />);

        const button = await screen.findByRole('button', { name: T.addButton });
        expect(button).toBeDisabled();
        expect(screen.getByText('Hết hàng')).toBeInTheDocument();
    });

    it('AC-6: adding quantity 4 on the detail page stores one line of 4 and shows the added toast', async () => {
        const user = userEvent.setup();
        mockProduct(makeProduct({ id: 7, title: 'Lamp', minimumOrderQuantity: 2, stock: 5 }));
        const { showToast } = renderWithProviders(<ProductDetail />);

        const input = await screen.findByRole('textbox', { name: T.quantityLabel });
        await user.clear(input);
        await user.type(input, '4');
        await user.click(screen.getByRole('button', { name: T.addButton }));

        expect(JSON.parse(localStorage.getItem(CART_KEY) ?? 'null')).toEqual([{ productId: 7, quantity: 4 }]);
        expect(showToast).toHaveBeenCalledWith({ kind: 'info', message: 'Đã thêm 4 × Lamp vào giỏ' });
    });
});
