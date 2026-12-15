// @vitest-environment jsdom
// Issue #555, part 1 (SL-196): a load that failed says so with Try again, and never looks like empty data.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { ApiError, type Instrument, type ReportListItem } from '../api';
import * as api from '../api';
import { KeptSearchContext, type KeptSearchApi } from '../keptSearchContext';
import { ReportsListScreen } from './ReportsListScreen';
import { SavedFilters } from './SavedFilters';
import { InstrumentDetailScreen } from './InstrumentDetailScreen';

const never = () => new Promise<never>(() => undefined);

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>();
  return {
    ...actual,
    listReportsPage: vi.fn(),
    getReportItem: vi.fn(),
    listReports: vi.fn(),
    listSavedFilters: vi.fn(),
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

const serverDown = () => new ApiError(503, 'The server is not answering.');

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

beforeEach(() => {
  vi.clearAllMocks();
  // Answers queued for one call and not used by a test must not reach the next one.
  for (const fn of [listReportsPage, getReportItem, listReports, listSavedFilters]) fn.mockReset();
  listSavedFilters.mockResolvedValue({ items: [], cap: 5 });
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as unknown as typeof window.matchMedia;
});
afterEach(cleanup);

function withKept(kept: KeptSearchApi['kept'], children: ReactNode) {
  const value: KeptSearchApi = {
    kept,
    checking: false,
    notice: null,
    save: () => undefined,
    removeCondition: () => undefined,
    clear: () => undefined,
    dismissNotice: () => undefined,
  };
  return <KeptSearchContext.Provider value={value}>{children}</KeptSearchContext.Provider>;
}

describe('Reports list', () => {
  it('a failed load shows the error and Try again, not "No reports match"; Try again asks again', async () => {
    listReportsPage.mockRejectedValueOnce(serverDown()).mockResolvedValueOnce({ items: [REPORT], total: 1 });
    render(<ReportsListScreen instruments={[]} fieldConfidenceThreshold={0.8} />);

    expect(await screen.findByText('The server is not answering.')).toBeTruthy();
    expect(screen.queryByTestId('empty-hint')).toBeNull();
    expect(screen.queryByText(/No reports match/)).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByTestId('report-row')).toBeTruthy();
    expect(listReportsPage).toHaveBeenCalledTimes(2);
    expect(screen.queryByText('The server is not answering.')).toBeNull();
  });

  it('a failed reload does not keep showing the rows of the earlier load', async () => {
    listReportsPage.mockResolvedValueOnce({ items: [REPORT], total: 1 }).mockRejectedValueOnce(serverDown());
    const { rerender } = render(withKept(null, <ReportsListScreen instruments={[]} fieldConfidenceThreshold={0.8} />));
    expect(await screen.findByTestId('report-row')).toBeTruthy();

    // A new search from outside the screen changes the filters and loads again; that load fails.
    rerender(
      withKept(
        { text: 'repairs', filters: { report_type: 'repair' }, understood: [] },
        <ReportsListScreen instruments={[]} fieldConfidenceThreshold={0.8} />
      )
    );
    expect(await screen.findByText('The server is not answering.')).toBeTruthy();
    expect(screen.queryByTestId('report-row')).toBeNull();
    expect(screen.queryByTestId('empty-hint')).toBeNull();
  });

  it('a report link that fails (not "not found") says so, and Try again opens it again', async () => {
    listReportsPage.mockResolvedValue({ items: [], total: 0 });
    getReportItem.mockRejectedValueOnce(serverDown()).mockImplementationOnce(never);
    const onPath = vi.fn();
    render(<ReportsListScreen instruments={[]} fieldConfidenceThreshold={0.8} path="r-1" onPath={onPath} />);

    expect(await screen.findByText('Could not open this report.')).toBeTruthy();
    expect(onPath).not.toHaveBeenCalledWith('');
    const alert = screen.getByText('Could not open this report.').closest('[role="alert"]') as HTMLElement;
    fireEvent.click(alert.querySelector('button') as HTMLButtonElement);
    await waitFor(() => expect(getReportItem).toHaveBeenCalledTimes(2));
    expect(getReportItem).toHaveBeenLastCalledWith('r-1');
    expect(screen.queryByText('Could not open this report.')).toBeNull();
  });

  // Unchanged behaviour, kept as a guard: only a failure other than "not found" gets the notice.
  it('a report link to a report that no longer exists goes back to the list with no notice', async () => {
    listReportsPage.mockResolvedValue({ items: [], total: 0 });
    getReportItem.mockRejectedValueOnce(new ApiError(404, 'Report not found.'));
    const onPath = vi.fn();
    render(<ReportsListScreen instruments={[]} fieldConfidenceThreshold={0.8} path="r-1" onPath={onPath} />);
    await waitFor(() => expect(onPath).toHaveBeenCalledWith(''));
    expect(screen.queryByText('Could not open this report.')).toBeNull();
  });
});

describe('Reports list and saved filters down together', () => {
  it('shows one notice and one Try again, which loads both again', async () => {
    listReportsPage.mockRejectedValueOnce(serverDown()).mockResolvedValue({ items: [REPORT], total: 1 });
    listSavedFilters.mockReset();
    listSavedFilters.mockRejectedValueOnce(serverDown()).mockResolvedValue({ items: [], cap: 5 });
    render(<ReportsListScreen instruments={[]} fieldConfidenceThreshold={0.8} />);

    expect(await screen.findByText('The server is not answering.')).toBeTruthy();
    await waitFor(() => expect(listSavedFilters).toHaveBeenCalledTimes(1));
    expect(screen.getAllByRole('button', { name: 'Try again' })).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(listSavedFilters).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByText(/The server is not answering\./)).toBeNull());
    expect(screen.getByRole('option', { name: 'Saved filters (0 of 5)' })).toBeTruthy();
  });
});

describe('Saved filters', () => {
  it('a failed load shows the error with Try again, which loads again', async () => {
    listSavedFilters.mockReset();
    listSavedFilters.mockRejectedValueOnce(serverDown()).mockResolvedValueOnce({ items: [], cap: 5 });
    render(<SavedFilters filters={{}} onApply={() => undefined} />);

    expect(await screen.findByText(/The server is not answering\./)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(listSavedFilters).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByText(/The server is not answering\./)).toBeNull());
    expect(screen.getByRole('option', { name: 'Saved filters (0 of 5)' })).toBeTruthy();
  });
});

describe('Instrument page', () => {
  it('a failed load shows Try again and does not say the instrument could not be found', async () => {
    listReports.mockRejectedValueOnce(serverDown()).mockResolvedValueOnce([]);
    render(<InstrumentDetailScreen instrumentId="i-1" instruments={[]} onBack={() => undefined} onOpenReport={() => undefined} />);

    expect(await screen.findByText('The server is not answering.')).toBeTruthy();
    expect(screen.queryByText('This instrument could not be found.')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(listReports).toHaveBeenCalledTimes(2));
  });

  it('a failed load of a known instrument shows no "No reports on file"', async () => {
    listReports.mockRejectedValueOnce(serverDown());
    render(
      <InstrumentDetailScreen instrumentId="i-1" instruments={[INSTRUMENT]} onBack={() => undefined} onOpenReport={() => undefined} />
    );

    expect(await screen.findByText('The server is not answering.')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
    expect(screen.queryByText(/No reports on file/)).toBeNull();
    expect(screen.getByText('Bench analyser')).toBeTruthy();
  });
});
