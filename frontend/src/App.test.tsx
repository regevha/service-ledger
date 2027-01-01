// @vitest-environment jsdom
// SL-240 (issue #675): Templates and Instruments live only under Admin. Their old addresses open the same screens
// inside Admin, the More screen lists Home and Admin, and the pages that lead back to Instruments lead back to Admin.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

vi.mock('./api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api')>()),
  listInstruments: vi.fn(async () => []),
  getAppConfig: vi.fn(async () => ({ field_confidence_threshold: 0.7, classification_confidence_threshold: 0.85 })),
  countReports: vi.fn(async () => 0),
  getWorkerStatus: vi.fn(async () => null),
}));
vi.mock('./api/emailIntake', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api/emailIntake')>()),
  getEmailIntakeStatus: vi.fn(async () => ({ enabled: false })),
  listHeldFiles: vi.fn(async () => []),
}));
// The screens themselves have their own tests; here they only show that they are on show and what they were given.
vi.mock('./components/TemplateManager', () => ({
  TemplateManagerScreen: ({ request }: { request: { model: string } | null }) => <p data-testid="templates-stub">{request ? `request for ${request.model}` : 'no request'}</p>,
}));
vi.mock('./components/InstrumentManager', () => ({
  InstrumentManagerScreen: ({ onOpenTrend }: { onOpenTrend: (id: string) => void }) => (
    <button type="button" data-testid="instruments-stub" onClick={() => onOpenTrend('i-1')}>
      instruments
    </button>
  ),
}));
vi.mock('./components/HomeScreen', () => ({
  HomeScreen: ({ onOpenInstruments }: { onOpenInstruments: () => void }) => (
    <button type="button" data-testid="home-stub" onClick={onOpenInstruments}>
      home
    </button>
  ),
}));
vi.mock('./components/IntakeFlow', () => ({
  IntakeFlow: ({ onCreateTemplate }: { onCreateTemplate: (r: { instrumentType: string; reportType: string; model: string }) => void }) => (
    <button type="button" data-testid="intake-stub" onClick={() => onCreateTemplate({ instrumentType: 't', reportType: 'repair', model: 'Model Q' })}>
      intake
    </button>
  ),
}));
vi.mock('./components/ReportsListScreen', () => ({
  ReportsListScreen: ({ outsideBack }: { outsideBack?: { label: string; go: () => void } }) => (
    <div data-testid="reports-stub">{outsideBack && <button type="button" onClick={outsideBack.go}>{outsideBack.label}</button>}</div>
  ),
}));
vi.mock('./components/AnalyticsScreen', () => ({ AnalyticsScreen: () => <p>analytics</p> }));

import App from './App';

function setPhone(phone: boolean) {
  window.matchMedia = ((query: string) => ({
    matches: phone,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as unknown as typeof window.matchMedia;
}

function openAt(hash: string) {
  window.history.replaceState(null, '', hash);
  return render(<App />);
}

/** What happens when the person types an address or presses Back: the address changes, then hashchange fires. */
function goTo(hash: string) {
  act(() => {
    window.history.pushState(null, '', hash);
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  });
}

const adminItem = (name: string) => within(screen.getByRole('navigation', { name: 'Admin sections' })).getByRole('button', { name });

beforeEach(() => setPhone(false));
afterEach(() => {
  cleanup();
  window.history.replaceState(null, '', '#/');
});

describe('Templates and Instruments under Admin (SL-240)', () => {
  it('the old #/templates address opens Templates inside Admin and puts the address right', async () => {
    openAt('#/templates');
    expect(await screen.findByTestId('templates-stub')).toBeTruthy();
    expect(screen.getByTestId('admin-screen')).toBeTruthy();
    expect(adminItem('Templates').getAttribute('aria-current')).toBe('page');
    expect(window.location.hash).toBe('#/admin/templates');
    expect(screen.getByTestId('tab-admin').getAttribute('aria-current')).toBe('page');
  });

  it('an old #/instruments address with more after it opens Instruments inside Admin', async () => {
    openAt('#/instruments/anything');
    expect(await screen.findByTestId('instruments-stub')).toBeTruthy();
    expect(adminItem('Instruments').getAttribute('aria-current')).toBe('page');
    expect(window.location.hash).toBe('#/admin/instruments/anything');
  });

  it('an old address typed while the app is open lands in Admin too', async () => {
    openAt('#/home');
    await screen.findByTestId('home-stub');
    goTo('#/instruments');
    expect(await screen.findByTestId('instruments-stub')).toBeTruthy();
    expect(window.location.hash).toBe('#/admin/instruments');
  });

  it("Home's link to the instruments opens Admin > Instruments", async () => {
    openAt('#/home');
    fireEvent.click(await screen.findByTestId('home-stub'));
    expect(await screen.findByTestId('instruments-stub')).toBeTruthy();
    expect(window.location.hash).toBe('#/admin/instruments');
  });

  it('a page opened from Instruments says Back to Admin and returns to Admin > Instruments', async () => {
    openAt('#/admin/instruments');
    fireEvent.click(await screen.findByTestId('instruments-stub'));
    expect(window.location.hash).toBe('#/reports/instrument/i-1/trend');
    fireEvent.click(await screen.findByRole('button', { name: 'Back to Admin' }));
    expect(await screen.findByTestId('instruments-stub')).toBeTruthy();
    expect(window.location.hash).toBe('#/admin/instruments');
  });

  it('a report that needs a template opens Admin > Templates with the request', async () => {
    openAt('#/new');
    fireEvent.click(await screen.findByTestId('intake-stub'));
    expect((await screen.findByTestId('templates-stub')).textContent).toBe('request for Model Q');
    expect(window.location.hash).toBe('#/admin/templates');
    // Moving to another Admin section lets the request go.
    fireEvent.click(adminItem('Instruments'));
    fireEvent.click(adminItem('Templates'));
    expect((await screen.findByTestId('templates-stub')).textContent).toBe('no request');
  });

  it('the phone More screen lists Home and Admin only', async () => {
    setPhone(true);
    openAt('#/more');
    const more = await screen.findByTestId('more-screen');
    const items = within(more).getAllByRole('button');
    expect(items.map((b) => b.querySelector('strong')?.textContent)).toEqual(['Home', 'Admin']);
    expect(more.textContent).not.toMatch(/Data export, field aliases/);
    expect(more.textContent).not.toMatch(/Templates/);
    fireEvent.click(screen.getByTestId('more-screen-admin'));
    await waitFor(() => expect(screen.getByTestId('admin-screen')).toBeTruthy());
    expect(window.location.hash).toBe('#/admin');
  });
});
