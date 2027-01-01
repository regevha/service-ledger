// @vitest-environment jsdom
// SL-241 (#677): the instrument page has no Report history; the work dates table lists the reports, opens them and
// shows photo counts, also while the Trend fields fail to load and on a phone without unfolding. Invented data only.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ApiError, type Instrument, type ReportListItem } from '../api';
import * as api from '../api';
import { InstrumentDetailScreen } from './InstrumentDetailScreen';

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>();
  return {
    ...actual,
    listReports: vi.fn(),
    getInstrumentTrend: vi.fn(() => new Promise(() => undefined)),
    getInstrumentTrendFields: vi.fn(),
    useReportPhotosEnabled: vi.fn(() => true),
  };
});

const listReports = vi.mocked(api.listReports);
const getInstrumentTrendFields = vi.mocked(api.getInstrumentTrendFields);
const usePhotos = vi.mocked(api.useReportPhotosEnabled);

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
const DATED: ReportListItem = {
  id: 'r-1',
  status: 'finalized',
  instrument_model: 'Model X',
  instrument_serial_number: 'SN-1001',
  report_type: 'repair',
  technician_name: 'Test Person A',
  report_date: '2026-03-01',
  created_at: '2026-03-02T10:00:00Z',
  finalized_at: '2026-03-03T10:00:00Z',
  photo_count: 3,
};
const UNDATED: ReportListItem = { ...DATED, id: 'r-2', status: 'draft', report_date: null, finalized_at: null, photo_count: 0, technician_name: 'Test Person B' };

function phone(matches: boolean) {
  window.matchMedia = ((query: string) => ({
    matches,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as unknown as typeof window.matchMedia;
}

beforeEach(() => {
  vi.clearAllMocks();
  listReports.mockReset();
  getInstrumentTrendFields.mockReset();
  usePhotos.mockReturnValue(true);
  phone(false);
});
afterEach(cleanup);

const renderPage = (onOpenReport = vi.fn()) =>
  render(<InstrumentDetailScreen instrumentId="i-1" instruments={[INSTRUMENT]} onBack={() => undefined} onOpenReport={onOpenReport} />);

describe('Instrument page without Report history', () => {
  it('lists every report in the work dates table, opens one from its row, and keeps the two stat tiles', async () => {
    listReports.mockResolvedValue([UNDATED, DATED]);
    getInstrumentTrendFields.mockResolvedValue([]);
    const onOpen = vi.fn();
    renderPage(onOpen);

    const rows = await screen.findAllByTestId('work-dates-row');
    expect(rows).toHaveLength(2);
    expect(within(rows[1]).getByText('No date')).toBeTruthy();
    expect(within(rows[0]).getByTestId('photo-count-pill').textContent).toBe('3 photos');
    expect(within(rows[1]).queryByTestId('photo-count-pill')).toBeNull();

    fireEvent.click(rows[1]);
    expect(onOpen).toHaveBeenCalledWith(UNDATED);

    expect(screen.queryByText('Report history')).toBeNull();
    expect(document.querySelector('.instrument-report-row-body')).toBeNull();
    expect(screen.getByText('Reports on file (1 finalized)')).toBeTruthy();
    expect(screen.getByText(/Most recent activity/)).toBeTruthy();
  });

  it('with photos off, no photo count shows', async () => {
    usePhotos.mockReturnValue(false);
    listReports.mockResolvedValue([DATED]);
    getInstrumentTrendFields.mockResolvedValue([]);
    renderPage();
    await screen.findAllByTestId('work-dates-row');
    expect(screen.queryByTestId('photo-count-pill')).toBeNull();
  });

  it('the work dates table shows when the Trend fields fail to load', async () => {
    listReports.mockResolvedValue([DATED]);
    getInstrumentTrendFields.mockRejectedValue(new ApiError(503, 'The server is not answering.'));
    renderPage();

    expect(await screen.findByText('The server is not answering.')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
    expect(screen.getAllByTestId('work-dates-row')).toHaveLength(1);
  });

  it('the work dates table shows while the Trend fields are still loading', async () => {
    listReports.mockResolvedValue([DATED]);
    getInstrumentTrendFields.mockReturnValue(new Promise(() => undefined));
    renderPage();
    expect(await screen.findAllByTestId('work-dates-row')).toHaveLength(1);
  });

  it('on a phone the Trend section starts open, so the table shows without a tap', async () => {
    phone(true);
    listReports.mockResolvedValue([DATED]);
    getInstrumentTrendFields.mockResolvedValue([]);
    renderPage();

    expect(await screen.findAllByTestId('work-dates-row')).toHaveLength(1);
    const toggle = screen.getByRole('button', { name: /Trend/ });
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(toggle);
    await waitFor(() => expect(screen.queryByTestId('work-dates-row')).toBeNull());
  });

  it('while the reports load, a spinner shows instead of "No reports on file"', async () => {
    listReports.mockReturnValue(new Promise(() => undefined));
    getInstrumentTrendFields.mockResolvedValue([]);
    renderPage();
    expect(await screen.findByText('Loading reports…')).toBeTruthy();
    expect(screen.queryByText('No reports on file for this instrument yet.')).toBeNull();
  });
});
