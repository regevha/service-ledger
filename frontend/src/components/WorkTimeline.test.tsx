// @vitest-environment jsdom
// SL-241 (#677): the work dates table lists every report (undated ones last), opens a report from its row and shows
// the photo count with the old Report history rule. Invented data only.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import type { ReportListItem } from '../api';
import { WorkTimeline } from './WorkTimeline';

const base: ReportListItem = {
  id: 'r-1',
  status: 'finalized',
  instrument_model: 'Model X',
  instrument_serial_number: 'SN-1001',
  report_type: 'repair',
  technician_name: 'Test Person A',
  report_date: '2026-03-01',
  created_at: '2026-03-02T10:00:00Z',
  finalized_at: '2026-03-03T10:00:00Z',
};
const DATED_LATE: ReportListItem = { ...base, id: 'r-late', report_date: '2026-06-01', technician_name: 'Test Person B', photo_count: 2 };
const DATED_EARLY: ReportListItem = { ...base, id: 'r-early', report_date: '2026-01-15', photo_count: 0 };
const UNDATED: ReportListItem = {
  ...base,
  id: 'r-undated',
  status: 'draft',
  report_date: null,
  report_type: 'preventive_maintenance',
  technician_name: 'Test Person C',
  created_at: '2026-07-01T10:00:00Z',
  finalized_at: null,
  photo_count: 1,
};

beforeEach(() => {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as unknown as typeof window.matchMedia;
});
afterEach(cleanup);

const rows = () => screen.getAllByTestId('work-dates-row');

describe('Work dates table', () => {
  it('lists undated reports after the dated ones, with "No date"', () => {
    render(<WorkTimeline reports={[UNDATED, DATED_LATE, DATED_EARLY]} />);
    const r = rows();
    expect(r).toHaveLength(3);
    expect(within(r[0]).getByText('Test Person A')).toBeTruthy();
    expect(within(r[1]).getByText('Test Person B')).toBeTruthy();
    expect(within(r[2]).getByText('No date')).toBeTruthy();
    expect(within(r[2]).getByText('Test Person C')).toBeTruthy();
    expect(screen.getByTestId('work-dates-undated-note').textContent).toMatch(/1 report has no work date: listed at the end/);
    // The undated report is not on the timeline: two markers only.
    expect(screen.getAllByTestId(/timeline-(dot|bar)/)).toHaveLength(2);
  });

  it('with only undated reports there is no timeline, but the table lists them', () => {
    render(<WorkTimeline reports={[UNDATED]} />);
    expect(screen.getByText(/No report has a work date yet/)).toBeTruthy();
    expect(screen.queryByTestId('timeline-dot')).toBeNull();
    expect(rows()).toHaveLength(1);
  });

  it('with no reports says so', () => {
    render(<WorkTimeline reports={[]} />);
    expect(screen.getByText('No reports on file for this instrument yet.')).toBeTruthy();
    expect(screen.queryByTestId('work-dates-row')).toBeNull();
  });

  it('a row opens its report by click, Enter and Space', () => {
    const onOpen = vi.fn();
    render(<WorkTimeline reports={[DATED_EARLY, UNDATED]} onOpenReport={onOpen} />);
    const [dated, undated] = rows();
    expect(dated.getAttribute('tabindex')).toBe('0');

    fireEvent.click(dated);
    expect(onOpen).toHaveBeenLastCalledWith(DATED_EARLY);
    fireEvent.keyDown(undated, { key: 'Enter' });
    expect(onOpen).toHaveBeenLastCalledWith(UNDATED);
    fireEvent.keyDown(dated, { key: ' ' });
    expect(onOpen).toHaveBeenLastCalledWith(DATED_EARLY);
    fireEvent.keyDown(dated, { key: 'a' });
    expect(onOpen).toHaveBeenCalledTimes(3);
  });

  it('without onOpenReport the rows are plain (not focusable)', () => {
    render(<WorkTimeline reports={[DATED_EARLY]} />);
    expect(rows()[0].getAttribute('tabindex')).toBeNull();
  });

  it('shows the photo count only when photos are on and the count is above 0', () => {
    const { rerender } = render(<WorkTimeline reports={[DATED_EARLY, DATED_LATE, UNDATED]} photosEnabled />);
    const [early, late, undated] = rows();
    expect(within(early).queryByTestId('photo-count-pill')).toBeNull();
    expect(within(late).getByTestId('photo-count-pill').textContent).toBe('2 photos');
    expect(within(undated).getByTestId('photo-count-pill').textContent).toBe('1 photo');

    rerender(<WorkTimeline reports={[DATED_EARLY, DATED_LATE, UNDATED]} photosEnabled={false} />);
    expect(screen.queryByTestId('photo-count-pill')).toBeNull();
  });
  it('has a Summary column after Type: the report\'s own summary, or a dash (#708)', () => {
    render(<WorkTimeline reports={[{ ...DATED_EARLY, summary: 'No signal on the violet laser' }, { ...DATED_LATE, summary: null }]} />);
    const heads = screen.getAllByRole('columnheader').map((h) => h.textContent);
    expect(heads.slice(0, 3)).toEqual(['Date', 'Type', 'Summary']);
    const cells = screen.getAllByTestId('summary-cell');
    expect(cells[0].textContent).toBe('No signal on the violet laser');
    expect(cells[0].querySelector('span')?.getAttribute('title')).toBe('No signal on the violet laser');
    expect(cells[1].textContent).toBe('—');
  });
});
