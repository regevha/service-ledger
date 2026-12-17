// @vitest-environment jsdom
// Issue #332: the bar's lab manager and search fields reach the filters after a short pause. A bar that has just
// mounted must not write its starting text over filters that were set from outside during that pause (a question
// asked in the search sheet a moment after the Reports tab opened). It did, which dropped the kept search on the
// phone and made the phone search test fail at random.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useEffect, useState, type Dispatch, type SetStateAction } from 'react';
import { ReportFilterBar } from './ReportFilterBar';
import type { ReportFilters } from '../api';

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  listPlaces: vi.fn(async () => []),
  listSavedFilters: vi.fn(async () => ({ items: [], cap: 20 })),
}));

// What the screen holds, and its setter, for the test to read and to change "from outside".
const probe: { filters: ReportFilters; set: Dispatch<SetStateAction<ReportFilters>> } = { filters: {}, set: () => undefined };

function Harness() {
  const [filters, setFilters] = useState<ReportFilters>({});
  useEffect(() => {
    probe.filters = filters;
    probe.set = setFilters;
  }, [filters]);
  return <ReportFilterBar filters={filters} setFilters={setFilters} instruments={[]} />;
}

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('the filter bar and filters set from outside', () => {
  it('keeps a lab manager and search set from outside while its first pause runs', async () => {
    render(<Harness />);
    await act(async () => {
      vi.advanceTimersByTime(100);
    });
    act(() => probe.set({ technician: 'Dana Example', q: 'laser', report_type: 'repair' }));
    await act(async () => {
      vi.advanceTimersByTime(1000);
    });
    expect(probe.filters).toEqual({ technician: 'Dana Example', q: 'laser', report_type: 'repair' });
  });

  it('still sends what the person types, after the pause', async () => {
    render(<Harness />);
    fireEvent.change(screen.getByLabelText('Lab manager'), { target: { value: 'Ori Sample' } });
    fireEvent.change(screen.getByLabelText('Search reports'), { target: { value: 'pump' } });
    expect(probe.filters.technician).toBeUndefined();
    await act(async () => {
      vi.advanceTimersByTime(300);
    });
    expect(probe.filters).toMatchObject({ technician: 'Ori Sample', q: 'pump' });
    // Emptying a field takes it out again.
    fireEvent.change(screen.getByLabelText('Lab manager'), { target: { value: '' } });
    await act(async () => {
      vi.advanceTimersByTime(300);
    });
    expect(probe.filters.technician).toBeUndefined();
  });
});
