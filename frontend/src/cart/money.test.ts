import { describe, expect, it } from 'vitest';
import { formatCents, lineTotalCents, toCents } from './money';

describe('money (FR-7)', () => {
    it('AC-15: converts prices to integer cents', () => {
        expect(toCents(19.99)).toBe(1999);
        expect(toCents(0.1)).toBe(10);
        expect(toCents(1234.5)).toBe(123450);
        expect(toCents(0)).toBe(0);
    });

    it('AC-15: line totals are cents x quantity, with no floating-point error', () => {
        expect(lineTotalCents(19.99, 2)).toBe(3998);
        expect(lineTotalCents(0.1, 3)).toBe(30);
        expect(Number.isInteger(lineTotalCents(0.1, 3))).toBe(true);
    });

    it('AC-15: 19.99 x 2 and 0.10 x 3 show $39.98, $0.30 and a grand total of $40.28', () => {
        const a = lineTotalCents(19.99, 2);
        const b = lineTotalCents(0.1, 3);
        expect(formatCents(a)).toBe('$39.98');
        expect(formatCents(b)).toBe('$0.30');
        expect(formatCents(a + b)).toBe('$40.28');
    });

    it('AC-16: 1234.5 x 1 shows $1,234.50', () => {
        expect(formatCents(toCents(1234.5))).toBe('$1,234.50');
        expect(formatCents(lineTotalCents(1234.5, 1))).toBe('$1,234.50');
    });

    it('AC-16: formats with en-US grouping and always 2 decimals', () => {
        expect(formatCents(4028)).toBe('$40.28');
        expect(formatCents(123450)).toBe('$1,234.50');
        expect(formatCents(0)).toBe('$0.00');
        expect(formatCents(5)).toBe('$0.05');
        expect(formatCents(100000000)).toBe('$1,000,000.00');
    });
});
