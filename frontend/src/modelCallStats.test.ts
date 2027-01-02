import { describe, expect, it } from 'vitest';
import { formatCount, formatDuration, newestCallsFirst, nextOrder, sortByTokens } from './modelCallStats';

describe('formatCount', () => {
  it('shows reported counts with separators, including zero', () => {
    expect(formatCount(31250)).toBe('31,250');
    expect(formatCount(0)).toBe('0');
  });

  it('shows a dash, not zero, when the provider reported nothing', () => {
    expect(formatCount(null)).toBe('—');
    expect(formatCount(undefined)).toBe('—');
  });
});

describe('formatDuration', () => {
  it('uses milliseconds under a second and seconds from there', () => {
    expect(formatDuration(0)).toBe('0 ms');
    expect(formatDuration(999)).toBe('999 ms');
    expect(formatDuration(1000)).toBe('1.0 s');
    expect(formatDuration(14320)).toBe('14.3 s');
  });

  it('shows a dash when the duration was not recorded', () => {
    expect(formatDuration(null)).toBe('—');
    expect(formatDuration(undefined)).toBe('—');
  });
});

it('orders interleaved calls by their own completion, not the shared parent job time', () => {
  const job = { completed_at: '2026-12-19T12:05:00Z' };
  const rows = [
    { id: 'first', job, call: { completed_at: '2026-12-19T12:01:00Z' } },
    { id: 'last', job, call: { completed_at: '2026-12-19T12:04:01Z' } },
    { id: 'legacy', job: { completed_at: '2026-12-19T12:02:00Z' }, call: {} },
  ];
  expect(newestCallsFirst(rows).map(row => row.id)).toEqual(['last', 'legacy', 'first']);
  expect(rows[0].id).toBe('first');
});

describe('sorting by a token column', () => {
  const rows = [
    { id: 'a', call: { input_tokens: 500, cached_input_tokens: 0, output_tokens: 20 } },
    { id: 'b', call: { input_tokens: null, cached_input_tokens: null, output_tokens: null } },
    { id: 'c', call: { input_tokens: 13605, cached_input_tokens: 12000, output_tokens: 15 } },
    { id: 'd', call: { input_tokens: 900, cached_input_tokens: null, output_tokens: 300 } },
  ];
  const ids = (sorted: typeof rows) => sorted.map((row) => row.id).join('');

  it('keeps the server order when no column is chosen', () => {
    expect(ids(sortByTokens(rows, null))).toBe('abcd');
  });

  it('sorts largest or smallest first, with unreported counts always last', () => {
    expect(ids(sortByTokens(rows, { column: 'input_tokens', descending: true }))).toBe('cdab');
    expect(ids(sortByTokens(rows, { column: 'input_tokens', descending: false }))).toBe('adcb');
    expect(ids(sortByTokens(rows, { column: 'cached_input_tokens', descending: true }))).toBe('cabd');
    expect(ids(sortByTokens(rows, { column: 'output_tokens', descending: false }))).toBe('cadb');
  });

  it('does not change the rows it was given', () => {
    sortByTokens(rows, { column: 'output_tokens', descending: true });
    expect(ids(rows)).toBe('abcd');
  });

  it('cycles a column: largest first, smallest first, then the server order', () => {
    const first = nextOrder(null, 'output_tokens');
    expect(first).toEqual({ column: 'output_tokens', descending: true });
    const second = nextOrder(first, 'output_tokens');
    expect(second).toEqual({ column: 'output_tokens', descending: false });
    expect(nextOrder(second, 'output_tokens')).toBeNull();
    expect(nextOrder(second, 'input_tokens')).toEqual({ column: 'input_tokens', descending: true });
  });
});
