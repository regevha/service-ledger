// @vitest-environment jsdom
// SL-199 (issue #566): Email intake is the first item in the Admin menu. SL-248: Admin opens on a home page of cards.
// SL-240 (issue #675): the menu is in three groups, Templates and Instruments live here, Appearance is gone.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';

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

const menu = () => within(screen.getByRole('navigation', { name: 'Admin sections' }));

describe('AdminScreen menu (SL-199, SL-240)', () => {
  it('beside a tool, shows three groups with headings, in order, each with its sections in order', () => {
    render(<AdminScreen section="email" onSection={() => {}} instruments={[]} />);
    const groups = menu().getAllByRole('group');
    expect(groups.map((g) => within(g).getByRole('heading').textContent)).toEqual(['Intake', 'Setup', 'General']);
    expect(groups.map((g) => within(g).getAllByRole('button').map((b) => b.textContent))).toEqual([
      ['Email intake', 'Translation review', 'Reading accuracy'],
      ['Templates', 'Instruments', 'Field aliases'],
      ['Data export', 'Help', 'About'],
    ]);
    // Each group is named by its heading, for screen readers.
    expect(menu().getByRole('group', { name: 'Setup' })).toBeTruthy();
  });

  it('adds Model provider only under Setup when the local capability is enabled', () => {
    const onSection = vi.fn();
    const { rerender } = render(<AdminScreen section="email" onSection={onSection} instruments={[]} providerEnabled />);
    const setup = within(menu().getByRole('group', { name: 'Setup' }));
    expect(setup.getAllByRole('button').map((b) => b.textContent)).toEqual(
      ['Templates', 'Instruments', 'Field aliases', 'Model provider'],
    );
    fireEvent.click(setup.getByRole('button', { name: 'Model provider' }));
    expect(onSection).toHaveBeenCalledWith('model-provider');
    rerender(<AdminScreen section="model-provider" onSection={onSection} instruments={[]} providerEnabled={false} />);
    // Switched off, its address opens Admin's home page, with no Model provider card.
    expect(screen.getByTestId('admin-home')).toBeTruthy();
    expect(screen.queryByTestId('admin-nav-model-provider')).toBeNull();
  });

  it('lists Email intake first and has no Appearance', () => {
    render(<AdminScreen section="email" onSection={() => {}} instruments={[]} />);
    const items = menu().getAllByRole('button');
    expect(items[0].textContent).toMatch(/^Email intake/);
    expect(menu().queryByRole('button', { name: 'Appearance' })).toBeNull();
  });

  it('opening Admin with no section shows the home page of cards, with no menu and no Back link', () => {
    render(<AdminScreen section="" onSection={() => {}} instruments={[]} />);
    expect(screen.getByTestId('admin-home')).toBeTruthy();
    expect(screen.queryByRole('navigation', { name: 'Admin sections' })).toBeNull();
    expect(screen.queryByTestId('admin-back')).toBeNull();
    expect(screen.queryByTestId('admin-export-link')).toBeNull();
  });

  it('the old Appearance address opens the home page', () => {
    render(<AdminScreen section="appearance" onSection={() => {}} instruments={[]} />);
    expect(screen.getByTestId('admin-home')).toBeTruthy();
    expect(screen.queryByTestId('appearance')).toBeNull();
  });

  it('a tool has a Back to Admin link that opens the home page', () => {
    const onSection = vi.fn();
    render(<AdminScreen section="help" onSection={onSection} instruments={[]} />);
    fireEvent.click(screen.getByTestId('admin-back'));
    expect(onSection).toHaveBeenCalledWith('');
  });

  it('Data export has its own address, and its menu item goes there', () => {
    const onSection = vi.fn();
    render(<AdminScreen section="export" onSection={onSection} instruments={[]} />);
    expect(screen.getByRole('button', { name: 'Data export' }).getAttribute('aria-current')).toBe('page');
    expect(screen.getByTestId('admin-export-link')).toBeTruthy();
    screen.getByRole('button', { name: 'Data export' }).click();
    expect(onSection).toHaveBeenCalledWith('export');
  });

  it('Templates and Instruments show the screens App passes in, also with more of the address after them', () => {
    const onSection = vi.fn();
    const { rerender } = render(
      <AdminScreen section="templates" onSection={onSection} instruments={[]} templatesScreen={<p>templates here</p>} instrumentsScreen={<p>instruments here</p>} />
    );
    expect(screen.getByText('templates here')).toBeTruthy();
    expect(screen.queryByText('instruments here')).toBeNull();
    expect(screen.getByRole('button', { name: 'Templates' }).getAttribute('aria-current')).toBe('page');
    rerender(<AdminScreen section="instruments/models" onSection={onSection} instruments={[]} templatesScreen={<p>templates here</p>} instrumentsScreen={<p>instruments here</p>} />);
    expect(screen.getByText('instruments here')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Instruments' }).getAttribute('aria-current')).toBe('page');
    screen.getByRole('button', { name: 'Templates' }).click();
    expect(onSection).toHaveBeenCalledWith('templates');
  });

  it('Help and About open at their own addresses', () => {
    const { rerender } = render(<AdminScreen section="help" onSection={() => {}} instruments={[]} />);
    expect(screen.getByTestId('admin-help')).toBeTruthy();
    rerender(<AdminScreen section="about" onSection={() => {}} instruments={[]} />);
    expect(screen.getByTestId('admin-about')).toBeTruthy();
  });
});
