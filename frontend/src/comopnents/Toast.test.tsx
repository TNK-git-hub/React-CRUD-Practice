import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import Toast from './Toast';
import type { ToastData } from './Toast';
import { T } from '../cart/cartTexts';

describe('Toast info kind', () => {
    it('AC-6: the info toast shows its message in a status region', () => {
        const toast: ToastData = { kind: 'info', message: T.added(4, 'Lamp') };
        render(<Toast toast={toast} onClose={vi.fn()} />);

        const status = screen.getByRole('status');
        expect(status).toHaveTextContent('Đã thêm 4 × Lamp vào giỏ');
        expect(status.textContent?.trim()).toBe('Đã thêm 4 × Lamp vào giỏ');
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(screen.queryByRole('button')).not.toBeInTheDocument();
    });

    it('AC-6: the created, deleted and error toasts keep their texts', () => {
        const { unmount } = render(<Toast toast={{ kind: 'created', title: 'Lamp', id: 7 }} onClose={vi.fn()} />);
        expect(screen.getByRole('status')).toHaveTextContent('Đã tạo Lamp — id 7.');
        unmount();

        const del = render(<Toast toast={{ kind: 'deleted', title: 'Lamp', onUndo: vi.fn() }} onClose={vi.fn()} />);
        expect(screen.getByRole('status')).toHaveTextContent('Đã xoá Lamp.');
        expect(screen.getByRole('button', { name: 'Hoàn tác' })).toBeInTheDocument();
        del.unmount();

        render(<Toast toast={{ kind: 'error', title: 'Lamp', message: 'boom' }} onClose={vi.fn()} />);
        expect(screen.getByRole('alert')).toHaveTextContent('Không xoá được Lamp — boom');
    });
});
