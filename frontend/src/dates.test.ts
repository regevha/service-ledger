// Issue #360: every date on screen reads day first, whatever the browser's language; the API keeps YYYY-MM-DD.
import { describe, expect, it } from 'vitest';
import { dayFirstText, formatDate, formatDateTime, parseDayFirst } from './dates';

describe('formatDate', () => {
  it('writes a day day first with two-digit day and month', () => {
    expect(formatDate('2026-08-13')).toBe('13/08/2026');
    expect(formatDate('2026-01-05')).toBe('05/01/2026');
  });
  it('keeps a YYYY-MM-DD day on that calendar day (no time zone shift)', () => {
    expect(formatDate('2026-12-31')).toBe('31/12/2026');
    expect(formatDate('2027-01-01')).toBe('01/01/2027');
  });
  it('shows a dash for nothing and leaves text that is not a date alone', () => {
    expect(formatDate(null)).toBe('—');
    expect(formatDate('')).toBe('—');
    expect(formatDate('development')).toBe('development');
  });
});

describe('formatDateTime', () => {
  it('adds the 24-hour time of day', () => {
    const local = new Date(2026, 7, 13, 14, 5, 9);
    expect(formatDateTime(local)).toBe('13/08/2026, 14:05');
    expect(formatDateTime(local, { seconds: true })).toBe('13/08/2026, 14:05:09');
  });
  it('leaves text that is not a moment alone', () => {
    expect(formatDateTime('development')).toBe('development');
  });
});

describe('dayFirstText and parseDayFirst', () => {
  it('round-trip a day without changing it', () => {
    for (const iso of ['2026-08-13', '2024-02-29', '2027-01-01', '2026-12-31']) {
      expect(parseDayFirst(dayFirstText(iso))).toBe(iso);
    }
  });
  it('take dots, dashes and one-digit day or month', () => {
    expect(parseDayFirst('13.8.2026')).toBe('2026-08-13');
    expect(parseDayFirst('1-2-2026')).toBe('2026-02-01');
    expect(parseDayFirst(' 13/08/2026 ')).toBe('2026-08-13');
  });
  it('take a pasted YYYY-MM-DD as it is', () => {
    expect(parseDayFirst('2026-08-13')).toBe('2026-08-13');
  });
  it('refuse half-typed, two-digit-year, month-first and impossible dates', () => {
    for (const text of ['', '13/08', '13/08/26', '13/08/202', '31/04/2026', '29/02/2026', '08/13/2026', '2026-13-01', 'soon']) {
      expect(parseDayFirst(text)).toBeNull();
    }
  });
  it('leave text that is not YYYY-MM-DD alone when showing it', () => {
    expect(dayFirstText('')).toBe('');
    expect(dayFirstText('13/08/2026')).toBe('13/08/2026');
  });
});
