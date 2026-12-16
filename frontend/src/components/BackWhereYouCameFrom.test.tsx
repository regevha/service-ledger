// @vitest-environment jsdom
// Issue #558, item 1 (SL-202): Back goes where the person came from, and says where that is.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { Instrument, ReportListItem } from '../api';
import * as api from '../api';
import { ReportsListScreen } from './ReportsListScreen';
import { FieldAliasManagerScreen } from './FieldAliasManager';

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>();
  return {
    ...actual,
    listReportsPage: vi.fn(),
    getReportItem: vi.fn(),
    getReport: vi.fn(() => new Promise(() => undefined)),
    listReports: vi.fn(),
    listSavedFilters: vi.fn(),
    listFieldAliases: vi.fn(() => Promise.resolve([])),
    countReports: vi.fn(() => Promise.resolve(0)),
    listPlaces: vi.fn(() => Promise.resolve([])),
    getInstrumentTrend: vi.fn(() => new Promise(() => undefined)),
    getInstrumentTrendFields: vi.fn(() => new Promise(() => undefined)),
    useReportPhotosEnabled: () => false,
  };
});

const listReportsPage = vi.mocked(api.listReportsPage);
const getReportItem = vi.mocked(api.getReportItem);
const listReports = vi.mocked(api.listReports);
const listSavedFilters = vi.mocked(api.listSavedFilters);

const REPORT: ReportListItem = {
  id: 'r-1',
  status: 'finalized',
  instrument_model: 'Model X',
  instrument_serial_number: 'SN-1001',
  report_type: 'repair',
  technician_name: 'Test Person',
  report_date: '2026-11-01',
  created_at: '2026-11-01T10:00:00Z',
  finalized_at: '2026-11-02T10:00:00Z',
};

const INSTRUMENT: Instrument = {
  id: 'i-1',
  name: 'Bench analyser',
  instrument_type: 'analyser',
  model: 'Model X',
  manufacturer: null,
  distributor: null,
  lab_manager: null,
  institution: null,
  serial_number: 'SN-1001',
  location: null,
  status: 'active' as Instrument['status'],
};

const backLink = () => document.querySelector('.back-link') as HTMLButtonElement;

beforeEach(() => {
  vi.clearAllMocks();
  for (const fn of [listReportsPage, getReportItem, listReports, listSavedFilters]) fn.mockReset();
  listReportsPage.mockResolvedValue({ items: [REPORT], total: 1 });
  listReports.mockResolvedValue([REPORT]);
  getReportItem.mockResolvedValue(REPORT);
  listSavedFilters.mockResolvedValue({ items: [], cap: 5 });
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as unknown as typeof window.matchMedia;
});
afterEach(cleanup);

describe('Instrument page', () => {
  it('opened from Home: Back says Home and goes there', async () => {
    const go = vi.fn();
    render(
      <ReportsListScreen
        instruments={[INSTRUMENT]}
        fieldConfidenceThreshold={0.8}
        path="instrument/i-1"
        outsideBack={{ label: 'Back to Home', go }}
      />
    );
    await waitFor(() => expect(backLink().textContent).toBe('← Back to Home'));
    fireEvent.click(backLink());
    expect(go).toHaveBeenCalledTimes(1);
  });

  it('opened by its address with nowhere else to return: Back goes to the Reports list', async () => {
    const onPath = vi.fn();
    render(<ReportsListScreen instruments={[INSTRUMENT]} fieldConfidenceThreshold={0.8} path="instrument/i-1" onPath={onPath} />);
    await waitFor(() => expect(backLink().textContent).toBe('← Back to reports'));
    fireEvent.click(backLink());
    await waitFor(() => expect(onPath).toHaveBeenCalledWith(''));
  });
});

describe('Report page', () => {
  it('a report link on the instrument page comes back to that page, and says so', async () => {
    const onPath = vi.fn();
    const { rerender } = render(
      <ReportsListScreen instruments={[INSTRUMENT]} fieldConfidenceThreshold={0.8} path="instrument/i-1/trend" onPath={onPath} />
    );
    await waitFor(() => expect(backLink()).toBeTruthy());
    // The work timeline's report link changes the address.
    rerender(<ReportsListScreen instruments={[INSTRUMENT]} fieldConfidenceThreshold={0.8} path="r-1" onPath={onPath} />);
    await waitFor(() => expect(backLink().textContent).toBe('← Back to the instrument'));
    fireEvent.click(backLink());
    await waitFor(() => expect(onPath).toHaveBeenLastCalledWith('instrument/i-1/trend'));
  });

  it('opened from Home: Back says Home and goes there', async () => {
    const go = vi.fn();
    render(
      <ReportsListScreen instruments={[INSTRUMENT]} fieldConfidenceThreshold={0.8} path="r-1" outsideBack={{ label: 'Back to Home', go }} />
    );
    await waitFor(() => expect(backLink().textContent).toBe('← Back to Home'));
    fireEvent.click(backLink());
    expect(go).toHaveBeenCalledTimes(1);
  });

  it('opened from the list: Back goes to the list, whatever opened the tab', async () => {
    const go = vi.fn();
    render(<ReportsListScreen instruments={[INSTRUMENT]} fieldConfidenceThreshold={0.8} outsideBack={{ label: 'Back to Home', go }} />);
    fireEvent.click(await screen.findByTestId('report-row'));
    await waitFor(() => expect(backLink().textContent).toBe('← Back to reports'));
    fireEvent.click(backLink());
    expect(go).not.toHaveBeenCalled();
    expect(await screen.findByTestId('report-row')).toBeTruthy();
  });
});

describe('Field aliases', () => {
  it('as an Admin section it shows no Back link; inside Templates it goes back to templates', async () => {
    render(<FieldAliasManagerScreen />);
    await waitFor(() => expect(api.listFieldAliases).toHaveBeenCalled());
    expect(backLink()).toBeNull();
    cleanup();

    const onBack = vi.fn();
    render(<FieldAliasManagerScreen onBack={onBack} />);
    expect(backLink().textContent).toBe('← Back to templates');
  });
});
