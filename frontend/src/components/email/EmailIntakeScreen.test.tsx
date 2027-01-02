// @vitest-environment jsdom
// Issue #627: when automatic checks stop, the screen says what it knows and where the cause can be found.
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { EmailIntakeStatus } from '../../api/emailIntake';

const api = vi.hoisted(() => ({ status: null as EmailIntakeStatus | null }));
vi.mock('../../api/emailIntake', () => ({
  getEmailIntakeStatus: () => Promise.resolve(api.status),
  listHeldFiles: () => Promise.resolve([]),
  updateAutomaticPolling: vi.fn(),
  pollEmailIntake: vi.fn(),
}));

import { EmailIntakeScreen } from './EmailIntakeScreen';

function status(overrides: Partial<EmailIntakeStatus>): EmailIntakeStatus {
  return {
    enabled: true, mailbox_setup: 'configured', mailbox: 'gmail', sender: 'gmail', intake_address: 'intake@example.invalid',
    max_pdfs_per_message: 10, max_pdf_megabytes: 30, poll_interval_seconds: 60, automatic_enabled: true,
    automatic_status: 'healthy', automatic_check: null, manual_check: null, receipt_check: null, receipt_links_enabled: false,
    ...overrides,
  };
}
const OLD = { checked_at: '2026-12-15T08:00:00Z', succeeded_at: '2026-12-15T08:00:00Z', error_code: null };

afterEach(() => { cleanup(); api.status = null; });

describe('EmailIntakeScreen automatic polling', () => {
  it('says the scheduled check stopped and that checking by hand still works (#627)', async () => {
    api.status = status({ automatic_status: 'stale', automatic_check: OLD,
      manual_check: { checked_at: '2026-12-19T09:00:00Z', succeeded_at: '2026-12-19T09:00:00Z', error_code: null } });
    render(<EmailIntakeScreen section="email/held" onHeldCount={() => {}} />);
    expect(await screen.findByText('No recent check')).toBeTruthy();
    const hint = screen.getByText(/scheduled check on the server has not run since the time above/);
    expect(hint.textContent).toContain('Checking by hand still works');
    expect(hint.textContent).toContain("setup script's status command");
  });

  it('does not claim checking by hand works when the last manual check failed', async () => {
    api.status = status({ automatic_status: 'stale', automatic_check: OLD,
      manual_check: { checked_at: '2026-12-19T09:00:00Z', succeeded_at: '2026-12-10T09:00:00Z', error_code: 'poll_failed' } });
    render(<EmailIntakeScreen section="email/held" onHeldCount={() => {}} />);
    const hint = await screen.findByText(/scheduled check on the server has not run/);
    expect(hint.textContent).not.toContain('Checking by hand');
  });

  it('shows no hint while automatic checks are working', async () => {
    api.status = status({ automatic_status: 'healthy', automatic_check: { ...OLD, checked_at: new Date().toISOString(), succeeded_at: new Date().toISOString() } });
    render(<EmailIntakeScreen section="email/held" onHeldCount={() => {}} />);
    expect(await screen.findByText('Working')).toBeTruthy();
    expect(screen.queryByText(/scheduled check on the server/)).toBeNull();
  });
});
