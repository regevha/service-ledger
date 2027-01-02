// @vitest-environment jsdom
// SL-248: Admin opens on a home page of cards, one section per group, a card per tool with its live status;
// a card that needs attention comes first in its section. About is a footer line.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { EmailIntakeStatus } from '../api/emailIntake';

const state = vi.hoisted(() => ({ email: { enabled: false } as Partial<EmailIntakeStatus>, held: 0 }));
vi.mock('../api/emailIntake', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/emailIntake')>()),
  getEmailIntakeStatus: vi.fn(async () => state.email),
  listHeldFiles: vi.fn(async () => Array.from({ length: state.held }, (_, i) => ({ id: String(i) }))),
}));
vi.mock('../api/http', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/http')>()),
  apiFetch: vi.fn(async (path: string) => {
    if (path === '/admin/translation-review') return { show_translation_review: true };
    throw new Error('not in this test');
  }),
}));

import { AdminHome } from './AdminHome';
import { attentionFirst, emailCardStatus } from './adminCardStatus';

afterEach(() => { cleanup(); state.email = { enabled: false }; state.held = 0; });

const cardNames = (group: string) =>
  within(screen.getByRole('group', { name: group })).getAllByRole('button').map((b) => b.querySelector('.admin-tool-name')?.textContent);

describe('AdminHome', () => {
  it('shows Intake, Setup and General, in that order, with a card per tool and About only in the footer', () => {
    render(<AdminHome onSection={() => {}} instrumentCount={3} providerEnabled={false} />);
    expect(screen.getAllByRole('group').map((g) => within(g).getByRole('heading').textContent)).toEqual(['Intake', 'Setup', 'General']);
    expect(cardNames('Intake')).toEqual(['Email intake', 'Translation review', 'Reading accuracy']);
    expect(cardNames('Setup')).toEqual(['Templates', 'Instruments', 'Field aliases']);
    expect(cardNames('General')).toEqual(['Data export', 'Help']);
    expect(screen.getByTestId('admin-home-footer').textContent).toContain('About');
    expect(screen.getByTestId('admin-status-instruments').textContent).toBe('3 instruments');
  });

  it('says what each tool is for, and opens the tool at its address', () => {
    const onSection = vi.fn();
    render(<AdminHome onSection={onSection} instrumentCount={0} providerEnabled={false} />);
    expect(screen.getByTestId('admin-nav-export').textContent).toContain('CSV');
    fireEvent.click(screen.getByTestId('admin-nav-export'));
    expect(onSection).toHaveBeenCalledWith('export');
    fireEvent.click(screen.getByTestId('admin-nav-about'));
    expect(onSection).toHaveBeenCalledWith('about');
  });

  it('puts Email intake first with a coloured edge when its automatic checks stopped or files wait', async () => {
    state.email = { enabled: true, mailbox_setup: 'configured', automatic_status: 'stale' };
    state.held = 2;
    render(<AdminHome onSection={() => {}} instrumentCount={0} providerEnabled={false} />);
    await waitFor(() => expect(screen.getByTestId('admin-status-email').textContent).toContain('2 files to check'));
    expect(screen.getByTestId('admin-status-email').textContent).toContain('No recent automatic check');
    expect(screen.getByTestId('admin-nav-email').getAttribute('data-attention')).toBe('true');
    expect(screen.getByTestId('admin-status-translation-review').textContent).toBe('Translation checked before reading');
  });

  it('shows Model provider under Setup only where it is switched on', () => {
    render(<AdminHome onSection={() => {}} instrumentCount={0} providerEnabled />);
    expect(cardNames('Setup')).toEqual(['Templates', 'Instruments', 'Field aliases', 'Model provider']);
  });
});

describe('card status', () => {
  it('reads Email intake off, working, failing, and a mailbox that needs setting up', () => {
    const base = { enabled: true, mailbox_setup: 'configured', automatic_status: 'healthy' } as EmailIntakeStatus;
    expect(emailCardStatus(null, null)).toEqual([]);
    expect(emailCardStatus({ ...base, enabled: false }, null)).toEqual([{ text: 'Off', attention: false }]);
    expect(emailCardStatus(base, 0)).toEqual([{ text: 'Automatic checks working', attention: false }]);
    expect(emailCardStatus({ ...base, automatic_status: 'failing' }, 1)).toEqual([
      { text: 'Automatic checks failing', attention: true },
      { text: '1 file to check', attention: true },
    ]);
    expect(emailCardStatus({ ...base, mailbox_setup: 'required' }, 0)[0]).toEqual({ text: 'Mailbox setup needed', attention: true });
  });

  it('moves cards that need attention to the front and keeps the rest in order', () => {
    const cards = [{ id: 'a', attention: false }, { id: 'b', attention: true }, { id: 'c', attention: false }, { id: 'd', attention: true }];
    expect(attentionFirst(cards).map((c) => c.id)).toEqual(['b', 'd', 'a', 'c']);
  });
});
