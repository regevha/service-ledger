// @vitest-environment jsdom
// SL-199 (issue #566): Email intake is the first item in the Admin menu; opening Admin still shows Data export.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  countReports: vi.fn(async () => 0),
  getWorkerStatus: vi.fn(async () => null),
}));
vi.mock('../api/emailIntake', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/emailIntake')>()),
  getEmailIntakeStatus: vi.fn(async () => ({ enabled: false })),
  listHeldFiles: vi.fn(async () => []),
}));

import { AdminScreen } from './AdminScreen';

afterEach(cleanup);

describe('AdminScreen menu (SL-199)', () => {
  it('lists Email intake first', () => {
    render(<AdminScreen section="" onSection={() => {}} instruments={[]} />);
    const items = within(screen.getByRole('navigation', { name: 'Admin sections' })).getAllByRole('button');
    expect(items[0].textContent).toMatch(/^Email intake/);
    expect(items.map((b) => b.textContent)).toEqual([
      'Email intake',
      'Data export',
      'Reading accuracy',
      'Field aliases',
      'Appearance',
      'Translation review',
    ]);
  });

  it('opening Admin with no section still shows Data export', () => {
    render(<AdminScreen section="" onSection={() => {}} instruments={[]} />);
    expect(screen.getByRole('button', { name: 'Data export' }).getAttribute('aria-current')).toBe('page');
    expect(screen.getByTestId('admin-export-link')).toBeTruthy();
  });
});
