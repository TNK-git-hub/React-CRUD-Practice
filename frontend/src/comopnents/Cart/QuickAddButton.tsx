'use client';
import { canAdd } from '../../cart/cartStore';
import { T } from '../../cart/cartTexts';
import { addResultMessage, useCart } from '../../hooks/useCart';
import { useToast } from '../../hooks/useToast';
import type { ProductSummary } from '../../types/product';

// nút thêm nhanh trên thẻ sản phẩm: thêm đúng số lượng tối thiểu (FR-4)
function QuickAddButton({ product }: { product: ProductSummary }) {
    const { add } = useCart();
    const showToast = useToast();

    const onClick = () => {
        const n = product.minimumOrderQuantity;
        const result = add(product.id, n, product);
        showToast({ kind: 'info', message: addResultMessage(result, n, product.title) });
    };

    return (
        <button type="button" disabled={!canAdd(product)} onClick={onClick}
            className="h-8 cursor-pointer rounded-pill bg-accent px-3.5 font-sans text-meta font-bold text-surface disabled:cursor-not-allowed disabled:opacity-50">
            {T.addButton}
        </button>
    );
}

export default QuickAddButton;
