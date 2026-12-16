// The one way a date is written on screen: "Nov 20, 2026" (short month, day, year), whatever the
// browser's language, so every screen reads the same. Dates in date inputs, CSV exports, file names
// and API calls stay YYYY-MM-DD; only what the person reads goes through here.

const DAY_ONLY = /^\d{4}-\d{2}-\d{2}$/;

const DATE = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
const DATE_TIME = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' });

/** A YYYY-MM-DD day is that calendar day (local midnight, not UTC); a full timestamp is read as it is. */
function toDate(value: string | Date): Date {
  if (value instanceof Date) return value;
  return new Date(DAY_ONLY.test(value) ? `${value}T00:00:00` : value);
}

/** "Nov 20, 2026". A missing value is "—"; text that is not a date is returned unchanged. */
export function formatDate(value: string | Date | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  const d = toDate(value);
  return Number.isNaN(d.getTime()) ? String(value) : DATE.format(d);
}

/** "Nov 20, 2026, 2:05 PM": a moment, when the time of day matters (a mail received, a mailbox check). */
export function formatDateTime(value: string | Date): string {
  const d = toDate(value);
  return Number.isNaN(d.getTime()) ? String(value) : DATE_TIME.format(d);
}

