// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { RowMenu } from './RowMenu';

afterEach(cleanup);

describe('RowMenu', () => {
  it('opens a menu with a backdrop, and a tap on the backdrop closes it', () => {
    const onSelect = vi.fn();
    const { container } = render(<RowMenu label="Row actions" items={[{ label: 'Delete', onSelect }]} />);
    expect(container.querySelector('.row-menu-backdrop')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Row actions' }));
    expect(screen.getByRole('menu')).toBeTruthy();
    fireEvent.click(container.querySelector('.row-menu-backdrop') as HTMLElement);
    expect(screen.queryByRole('menu')).toBeNull();
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('runs the chosen item and closes', () => {
    const onSelect = vi.fn();
    render(<RowMenu label="Row actions" items={[{ label: 'Delete', onSelect }]} />);
    fireEvent.click(screen.getByRole('button', { name: 'Row actions' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete' }));
    expect(onSelect).toHaveBeenCalledOnce();
    expect(screen.queryByRole('menu')).toBeNull();
  });
});
