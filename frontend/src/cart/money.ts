// FR-7: money is computed in integer cents
export function toCents(price: number): number {
    return Math.round(price * 100);
}

export function lineTotalCents(price: number, quantity: number): number {
    return toCents(price) * quantity;
}

// 4028 -> "$40.28", 123450 -> "$1,234.50"
export function formatCents(cents: number): string {
    return (
        '$' +
        (cents / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    );
}
