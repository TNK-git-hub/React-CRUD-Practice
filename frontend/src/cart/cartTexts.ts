// Spec FR-13: every text of the cart screens
export const T = {
    added: (n: number, title: string) => `Đã thêm ${n} × ${title} vào giỏ`, // T-1
    capped: (stock: number) => `Đã giới hạn theo tồn kho: còn ${stock} sản phẩm`, // T-2
    atStock: (stock: number) => `Giỏ đã có tối đa ${stock} sản phẩm`, // T-3
    outOfStock: 'Hết hàng', // T-4
    quantityError: (min: number, stock: number) => `Số lượng phải là số nguyên từ ${min} đến ${stock}`, // T-5
    stockWarning: (stock: number) => `Chỉ còn ${stock} sản phẩm`, // T-6
    minWarning: (min: number) => `Tối thiểu ${min} sản phẩm`, // T-7
    empty: 'Giỏ hàng trống', // T-8
    continueShopping: 'Tiếp tục mua sắm', // T-8
    full: 'Giỏ hàng đã đủ 50 sản phẩm', // T-9 (assumption A-2)
    unavailable: 'Sản phẩm không còn tồn tại', // T-10
    cartTitle: 'Giỏ hàng', // T-11
    grandTotal: 'Tổng cộng', // T-12
    quantityLabel: 'Số lượng', // T-13
    loadError: 'Không tải được sản phẩm', // T-14
    retry: 'Thử lại', // T-15
    addButton: 'Thêm vào giỏ',
    removeButton: 'Xoá',
    clearButton: 'Xoá giỏ hàng',
} as const;
