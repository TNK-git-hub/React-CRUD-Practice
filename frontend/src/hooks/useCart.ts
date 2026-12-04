'use client';
import { useSyncExternalStore } from 'react';
import { cartCount, cartStore, type AddResult, type CartLine, type StockInfo } from '../cart/cartStore';
import { T } from '../cart/cartTexts';

export interface UseCart {
    lines: CartLine[];
    count: number; // cartCount(lines)
    add(productId: number, n: number, p: StockInfo): AddResult;
    setQuantity(productId: number, quantity: number): void;
    remove(productId: number): void;
    clear(): void;
}

// giỏ hàng nằm trong localStorage (cartStore); mọi component dùng chung 1 store
export function useCart(): UseCart {
    const lines = useSyncExternalStore(cartStore.subscribe, cartStore.getSnapshot, cartStore.getServerSnapshot);
    return {
        lines,
        count: cartCount(lines),
        add: cartStore.add,
        setQuantity: cartStore.setQuantity,
        remove: cartStore.remove,
        clear: cartStore.clear,
    };
}

// text của toast sau khi thêm vào giỏ (dùng chung cho AddToCart và QuickAddButton)
export function addResultMessage(result: AddResult, n: number, title: string): string {
    switch (result.kind) {
        case 'added':
            return T.added(n, title);
        case 'capped':
            return T.capped(result.stock);
        case 'at-stock':
            return T.atStock(result.stock);
        case 'full':
            return T.full;
    }
}
