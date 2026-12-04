'use client';
import { useState, type KeyboardEvent } from 'react';
import Link from 'next/link';
import { validateQuantity, type CartLine as CartLineData } from '../../cart/cartStore';
import { T } from '../../cart/cartTexts';
import { formatCents, lineTotalCents, toCents } from '../../cart/money';
import { useCart } from '../../hooks/useCart';
import { ApiError } from '../../api/client';
import type { Product } from '../../types/product';

export interface CartLineQuery {
    status: 'pending' | 'error' | 'success';
    data?: Product;
    error: Error | null;
    refetch: () => void;
}

const row = 'flex items-center gap-4 rounded-lg border border-line bg-surface p-3';
const smallButton =
    'h-8 cursor-pointer rounded-pill border border-line bg-chip px-3.5 font-sans text-meta font-bold text-ink';

// ô số lượng của 1 dòng: lưu khi blur hoặc Enter nếu hợp lệ (FR-8)
// key = số lượng đã lưu -> khi số lượng trong giỏ đổi, ô hiện lại giá trị mới
function QuantityInput({ productId, quantity, product }: { productId: number; quantity: number; product: Product }) {
    const { setQuantity } = useCart();
    const [value, setValue] = useState(String(quantity));
    const [invalid, setInvalid] = useState(false);

    const save = () => {
        const n = validateQuantity(value, product);
        if (n === null) {
            setInvalid(true);
            return;
        }
        setInvalid(false);
        if (n !== quantity) setQuantity(productId, n);
    };

    const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
        if (e.key === 'Enter') save();
    };

    return (
        <div className="flex flex-col gap-1">
            <input aria-label={T.quantityLabel} inputMode="numeric"
                className="h-9 w-20 rounded-lg border border-line bg-surface px-3 font-sans text-body text-ink"
                value={value} onChange={(e) => setValue(e.target.value)} onBlur={save} onKeyDown={onKeyDown} />
            {invalid && (
                <p className="font-sans text-meta text-danger">{T.quantityError(product.minimumOrderQuantity, product.stock)}</p>
            )}
        </div>
    );
}

// 1 dòng của trang /cart (FR-7 đến FR-11)
function CartLine({ line, query }: { line: CartLineData; query: CartLineQuery }) {
    const { remove } = useCart();
    const removeButton = (
        <button type="button" className={smallButton} onClick={() => remove(line.productId)}>{T.removeButton}</button>
    );

    if (query.status === 'pending') {
        return <div data-testid="cart-line-skeleton" className={`${row} h-[76px] animate-pulse bg-chip`} />;
    }

    if (query.status === 'error' || !query.data) {
        if (query.error instanceof ApiError && query.error.status === 404) {
            return (
                <div className={row}>
                    <span className="grow font-sans text-body text-muted">{T.unavailable}</span>
                    {removeButton}
                </div>
            );
        }
        return (
            <div className={row}>
                <span className="grow font-sans text-body text-danger">{T.loadError}</span>
                <button type="button" className={smallButton} onClick={() => query.refetch()}>{T.retry}</button>
                {removeButton}
            </div>
        );
    }

    const product = query.data;
    return (
        <div className={row}>
            {product.thumbnail
                ? <img src={product.thumbnail} alt="" className="size-14 rounded-lg object-cover" />
                : <div className="size-14 rounded-lg bg-chip" />}
            <div className="flex grow flex-col gap-1">
                <Link href={`/products/${product.id}`} className="font-sans text-body font-bold text-ink no-underline">
                    {product.title}
                </Link>
                <span className="font-sans text-meta text-muted">{formatCents(toCents(product.price))}</span>
                {line.quantity > product.stock && (
                    <span className="font-sans text-meta text-danger">{T.stockWarning(product.stock)}</span>
                )}
                {line.quantity < product.minimumOrderQuantity && (
                    <span className="font-sans text-meta text-danger">{T.minWarning(product.minimumOrderQuantity)}</span>
                )}
            </div>
            <QuantityInput key={line.quantity} productId={line.productId} quantity={line.quantity} product={product} />
            <span className="w-24 text-right font-sans text-body font-bold text-ink">
                {formatCents(lineTotalCents(product.price, line.quantity))}
            </span>
            {removeButton}
        </div>
    );
}

export default CartLine;
