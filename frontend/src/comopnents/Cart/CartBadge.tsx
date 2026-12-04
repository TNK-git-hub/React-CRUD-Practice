'use client';
import Link from 'next/link';
import { useCart } from '../../hooks/useCart';
import { T } from '../../cart/cartTexts';

// icon giỏ hàng trên header; bong bóng số lượng chỉ hiện khi giỏ có hàng (FR-6)
function CartBadge() {
    const { count } = useCart();

    return (
        <Link href="/cart" aria-label={T.cartTitle}
            className="relative inline-flex size-9 items-center justify-center rounded-pill border border-line bg-chip text-ink no-underline">
            <svg viewBox="0 0 24 24" aria-hidden="true" className="size-[18px] stroke-ink" fill="none" strokeWidth={1.9} strokeLinecap="round" strokeLinejoin="round">
                <path d="M3 4h2.2l2.2 11h11.1l2-8H6.4" />
                <circle cx="9.5" cy="19.5" r="1.3" />
                <circle cx="17" cy="19.5" r="1.3" />
            </svg>
            {count > 0 && (
                <span data-testid="cart-badge-count"
                    className="absolute -top-1.5 -right-1.5 min-w-[18px] rounded-pill bg-accent px-1 text-center font-sans text-[10.5px] leading-[18px] font-bold text-surface">
                    {count}
                </span>
            )}
        </Link>
    );
}

export default CartBadge;
