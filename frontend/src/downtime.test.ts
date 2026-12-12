import { describe, expect, it } from 'vitest';
import { barExtent, capDowntimeMonths, downtimeOf, downtimePayload, formatMonth, formatWorkingDays, hasDowntimeBar, sameDowntime } from './downtime';
import { reviewSnapshot } from './reviewSnapshot';

describe('formatWorkingDays', () => {
  it('uses the singular for exactly 1', () => {
    expect(formatWorkingDays(1)).toBe('1 working day');
  });
  it('uses the plural for halves, zero and larger numbers', () => {
    expect(formatWorkingDays(0.5)).toBe('0.5 working days');
    expect(formatWorkingDays(2.5)).toBe('2.5 working days');
    expect(formatWorkingDays(0)).toBe('0 working days');
  });
});

describe('downtimeOf', () => {
  it('reads missing halves as their defaults', () => {
    expect(downtimeOf({})).toEqual({ faultDate: null, faultHalf: 'am', endHalf: 'pm' });
    expect(downtimeOf({ fault_noticed_date: '2026-12-01', fault_noticed_half: 'pm', service_end_half: 'am' })).toEqual({
      faultDate: '2026-12-01',
      faultHalf: 'pm',
      endHalf: 'am',
    });
  });
});

describe('downtimePayload', () => {
  it('sends nulls for all three when the date is cleared', () => {
    expect(downtimePayload({ faultDate: null, faultHalf: 'pm', endHalf: 'am' })).toEqual({
      fault_noticed_date: null,
      fault_noticed_half: null,
      service_end_half: null,
    });
  });
  it('sends the date and both halves otherwise', () => {
    expect(downtimePayload({ faultDate: '2026-12-01', faultHalf: 'am', endHalf: 'pm' })).toEqual({
      fault_noticed_date: '2026-12-01',
      fault_noticed_half: 'am',
      service_end_half: 'pm',
    });
  });
});

describe('sameDowntime', () => {
  it('ignores the halves while there is no date', () => {
    expect(sameDowntime({ faultDate: null, faultHalf: 'pm', endHalf: 'am' }, { faultDate: null, faultHalf: 'am', endHalf: 'pm' })).toBe(true);
  });
  it('notices a changed half once there is a date', () => {
    expect(sameDowntime({ faultDate: '2026-12-01', faultHalf: 'pm', endHalf: 'pm' }, { faultDate: '2026-12-01', faultHalf: 'am', endHalf: 'pm' })).toBe(false);
  });
});

describe('reviewSnapshot with downtime', () => {
  const base = { faultDate: '2026-12-01', faultHalf: 'am', endHalf: 'pm' } as const;
  it('differs when any of the three values differs', () => {
    const a = reviewSnapshot({}, '2026-12-03', base);
    expect(reviewSnapshot({}, '2026-12-03', { ...base, faultDate: '2026-12-02' })).not.toBe(a);
    expect(reviewSnapshot({}, '2026-12-03', { ...base, faultHalf: 'pm' })).not.toBe(a);
    expect(reviewSnapshot({}, '2026-12-03', { ...base, endHalf: 'am' })).not.toBe(a);
  });
  it('is equal for equal values and when no date makes the halves meaningless', () => {
    expect(reviewSnapshot({}, null, { ...base })).toBe(reviewSnapshot({}, null, { ...base }));
    expect(reviewSnapshot({}, null, { faultDate: null, faultHalf: 'pm', endHalf: 'am' })).toBe(reviewSnapshot({}, null));
  });
});

describe('downtime chart helpers', () => {
  it('shows a bar only with a fault date and a number', () => {
    expect(hasDowntimeBar({ status: 'finalized', fault_noticed_date: '2026-01-05', downtime_working_days: 0 })).toBe(true);
    expect(hasDowntimeBar({ status: 'finalized', fault_noticed_date: '2026-01-05', downtime_working_days: null })).toBe(false);
    expect(hasDowntimeBar({ status: 'finalized', fault_noticed_date: null, downtime_working_days: 2 })).toBe(false);
    expect(hasDowntimeBar({})).toBe(false);
    // Only finalized repairs count.
    expect(hasDowntimeBar({ status: 'in_review', fault_noticed_date: '2026-01-05', downtime_working_days: 3 })).toBe(false);
    expect(hasDowntimeBar({ status: 'draft', fault_noticed_date: '2026-01-05', downtime_working_days: 3 })).toBe(false);
  });
  it('keeps the latest 120 months of a long span', () => {
    const months = Array.from({ length: 130 }, (_, i) => ({ month: `m${i}`, working_days: i }));
    const { shown, cut } = capDowntimeMonths(months);
    expect(cut).toBe(true);
    expect(shown).toHaveLength(120);
    expect(shown[0].month).toBe('m10');
    expect(capDowntimeMonths(months.slice(0, 120)).cut).toBe(false);
  });
  it('names months', () => {
    expect(formatMonth('2026-03')).toBe('Mar 2026');
  });
  it('gives a same-day bar a minimum width', () => {
    expect(barExtent(10, 10, 8)).toEqual({ x: 10, width: 8 });
    expect(barExtent(10, 50, 8)).toEqual({ x: 10, width: 40 });
  });
});
