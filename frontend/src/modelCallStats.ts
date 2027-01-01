// How Recent model calls shows and sorts a call's numbers. A count the provider did not
// report is shown as a dash, never as zero, and sorts after every reported count.
export type CallStats = {
  input_tokens?: number | null;
  cached_input_tokens?: number | null;
  output_tokens?: number | null;
  duration_ms?: number | null;
};

export type TokenColumn = 'input_tokens' | 'cached_input_tokens' | 'output_tokens';
export type SortOrder = { column: TokenColumn; descending: boolean } | null;

export function formatCount(value: number | null | undefined) {
  return value == null ? '—' : value.toLocaleString('en-US');
}

export function formatDuration(ms: number | null | undefined) {
  if (ms == null) return '—';
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

// Job completion may be minutes later than an individual call; use it only for
// ordering legacy rows, never as their displayed call time.
export function newestCallsFirst<T extends {
  call: { completed_at?: string | null }; job: { completed_at: string | null }
}>(rows: T[]): T[] {
  const instant = (row: T) => Date.parse(row.call.completed_at ?? row.job.completed_at ?? '') || 0;
  return [...rows].sort((a, b) => instant(b) - instant(a));
}

// Rows in the order asked for; without one, as given (newest first from the server).
export function sortByTokens<T extends { call: CallStats }>(rows: T[], order: SortOrder): T[] {
  if (!order) return rows;
  const { column, descending } = order;
  return [...rows].sort((a, b) => {
    const x = a.call[column];
    const y = b.call[column];
    if (x == null || y == null) return x == null ? (y == null ? 0 : 1) : -1;
    return descending ? y - x : x - y;
  });
}

// Clicking a column: largest first, then smallest first, then back to the server's order.
export function nextOrder(order: SortOrder, column: TokenColumn): SortOrder {
  if (!order || order.column !== column) return { column, descending: true };
  return order.descending ? { column, descending: false } : null;
}
