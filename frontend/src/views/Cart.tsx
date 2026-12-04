'use client';
import Link from 'next/link';
import { useQueries } from '@tanstack/react-query';
import { getProductById } from '../api/productsQuerParam';
import { productKeys } from '../api/queryKeys';
import { T } from '../cart/cartTexts';
import { formatCents, lineTotalCents } from '../cart/money';
import { useCart } from '../hooks/useCart';
import CartLine from '../comopnents/Cart/CartLine';

const main = 'flex grow flex-col gap-[22px] bg-bg px-12 pt-[26px] pb-9';

// trang /cart: tải giá hiện tại của mọi dòng song song (staleTime 0, AC-17)
function Cart() {
    const { lines, clear } = useCart();
    const results = useQueries({
        queries: lines.map((l) => ({
            queryKey: productKeys.detail(l.productId),
            queryFn: () => getProductById(l.productId),
            staleTime: 0,
        })),
    });

    const heading = <h1 className="font-display text-h1 leading-[1.1] font-normal text-ink">{T.cartTitle}</h1>;

    if (lines.length === 0) {
        return (
            <main className={main}>
                {heading}
                <p className="font-sans text-body text-muted">{T.empty}</p>
                <Link href="/" className="font-sans font-semibold text-accent no-underline">{T.continueShopping}</Link>
            </main>
        );
    }

    let totalCents = 0;
    lines.forEach((line, i) => {
        const r = results[i];
        if (r?.status === 'success' && r.data) totalCents += lineTotalCents(r.data.price, line.quantity);
    });

    return (
        <main className={main}>
            {heading}
            <div className="flex flex-col gap-3">
                {lines.map((line, i) => {
                    const r = results[i];
                    return (
                        <CartLine key={line.productId} line={line}
                            query={{
                                status: r?.status ?? 'pending',
                                data: r?.data,
                                error: r?.error ?? null,
                                refetch: () => { void r?.refetch(); },
                            }} />
                    );
                })}
            </div>
            <div className="flex items-center justify-between">
                <button type="button" onClick={clear}
                    className="h-10 cursor-pointer rounded-pill border border-line bg-chip px-5 font-sans text-body font-bold text-ink">
                    {T.clearButton}
                </button>
                <div className="flex items-center gap-3">
                    <span className="font-sans text-body text-muted">{T.grandTotal}</span>
                    <span data-testid="cart-grand-total" className="font-sans text-h2 font-bold text-ink">{formatCents(totalCents)}</span>
                </div>
            </div>
        </main>
    );
}

export default Cart;
