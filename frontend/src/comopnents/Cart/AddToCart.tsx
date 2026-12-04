'use client';
import { useState } from 'react';
import { canAdd, validateQuantity } from '../../cart/cartStore';
import { T } from '../../cart/cartTexts';
import { addResultMessage, useCart } from '../../hooks/useCart';
import { useToast } from '../../hooks/useToast';
import type { Product } from '../../types/product';

const button =
    'h-10 cursor-pointer rounded-pill bg-accent px-5 font-sans text-body font-bold text-surface ' +
    'disabled:cursor-not-allowed disabled:opacity-50';

// ô số lượng + nút "Thêm vào giỏ" trên trang chi tiết (FR-2, FR-3, FR-5)
function AddToCart({ product }: { product: Product }) {
    const { add } = useCart();
    const showToast = useToast();
    const [value, setValue] = useState(String(product.minimumOrderQuantity));

    if (!canAdd(product)) {
        return (
            <div className="flex items-center gap-3">
                <button type="button" className={button} disabled>{T.addButton}</button>
                <span className="font-sans text-meta font-semibold text-danger">{T.outOfStock}</span>
            </div>
        );
    }

    const n = validateQuantity(value, product);

    const onAdd = () => {
        if (n === null) return;
        const result = add(product.id, n, product);
        showToast({ kind: 'info', message: addResultMessage(result, n, product.title) });
    };

    return (
        <div className="flex flex-col gap-1.5">
            <div className="flex items-center gap-3">
                <input id="cart-quantity" aria-label={T.quantityLabel} inputMode="numeric"
                    className="h-10 w-20 rounded-lg border border-line bg-surface px-3 font-sans text-body text-ink"
                    value={value} onChange={(e) => setValue(e.target.value)} />
                <button type="button" className={button} disabled={n === null} onClick={onAdd}>{T.addButton}</button>
            </div>
            {n === null && (
                <p className="font-sans text-meta text-danger">{T.quantityError(product.minimumOrderQuantity, product.stock)}</p>
            )}
        </div>
    );
}

export default AddToCart;
