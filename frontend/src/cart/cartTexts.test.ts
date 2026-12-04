import { describe, expect, it } from 'vitest';
import { T } from './cartTexts';

// The FR-13 table of the spec (T-9: assumption A-2)
describe('cartTexts (FR-13)', () => {
    it('AC-30: T-1 added toast', () => {
        expect(T.added(2, 'Lamp')).toBe('Đã thêm 2 × Lamp vào giỏ');
    });

    it('AC-30: T-2 limited by stock toast', () => {
        expect(T.capped(5)).toBe('Đã giới hạn theo tồn kho: còn 5 sản phẩm');
    });

    it('AC-30: T-3 already at stock toast', () => {
        expect(T.atStock(5)).toBe('Giỏ đã có tối đa 5 sản phẩm');
    });

    it('AC-30: T-4 out of stock', () => {
        expect(T.outOfStock).toBe('Hết hàng');
    });

    it('AC-30: T-5 quantity error', () => {
        expect(T.quantityError(3, 10)).toBe('Số lượng phải là số nguyên từ 3 đến 10');
    });

    it('AC-30: T-6 quantity above stock', () => {
        expect(T.stockWarning(5)).toBe('Chỉ còn 5 sản phẩm');
    });

    it('AC-30: T-7 quantity below minimum', () => {
        expect(T.minWarning(3)).toBe('Tối thiểu 3 sản phẩm');
    });

    it('AC-30: T-8 empty cart and its link', () => {
        expect(T.empty).toBe('Giỏ hàng trống');
        expect(T.continueShopping).toBe('Tiếp tục mua sắm');
    });

    it('AC-30: T-9 cart full (assumption A-2)', () => {
        expect(T.full).toBe('Giỏ hàng đã đủ 50 sản phẩm');
    });

    it('AC-30: T-10 to T-15', () => {
        expect(T.unavailable).toBe('Sản phẩm không còn tồn tại');
        expect(T.cartTitle).toBe('Giỏ hàng');
        expect(T.grandTotal).toBe('Tổng cộng');
        expect(T.quantityLabel).toBe('Số lượng');
        expect(T.loadError).toBe('Không tải được sản phẩm');
        expect(T.retry).toBe('Thử lại');
    });

    it('AC-30: button texts', () => {
        expect(T.addButton).toBe('Thêm vào giỏ');
        expect(T.removeButton).toBe('Xoá');
        expect(T.clearButton).toBe('Xoá giỏ hàng');
    });

    it('AC-30: T holds exactly the FR-13 texts, no other key', () => {
        expect(Object.keys(T).sort()).toEqual(
            [
                'added',
                'capped',
                'atStock',
                'outOfStock',
                'quantityError',
                'stockWarning',
                'minWarning',
                'empty',
                'continueShopping',
                'full',
                'unavailable',
                'cartTitle',
                'grandTotal',
                'quantityLabel',
                'loadError',
                'retry',
                'addButton',
                'removeButton',
                'clearButton',
            ].sort(),
        );
    });
});
