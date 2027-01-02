// The one way a date is written on screen: day first, "13/08/2026" (issue #360: the Israeli order),
// whatever the browser's language, so every screen reads the same. A moment adds the 24-hour time,
// "13/08/2026, 14:05". The API, CSV exports, file names and filters stay YYYY-MM-DD; only what the
// person reads or types goes through here.

const DAY_ONLY = /^\d{4}-\d{2}-\d{2}$/;

const DATE = new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: '2-digit', year: 'numeric' });
const DATE_TIME = new Intl.DateTimeFormat('en-GB', {
  day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
const DATE_TIME_SECONDS = new Intl.DateTimeFormat('en-GB', {
  day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
});

/** A YYYY-MM-DD day is that calendar day (local midnight, not UTC); a full timestamp is read as it is. */
function toDate(value: string | Date): Date {
  if (value instanceof Date) return value;
  return new Date(DAY_ONLY.test(value) ? `${value}T00:00:00` : value);
}

/** "13/08/2026". A missing value is "—"; text that is not a date is returned unchanged. */
export function formatDate(value: string | Date | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  const d = toDate(value);
  return Number.isNaN(d.getTime()) ? String(value) : DATE.format(d);
}

/** "13/08/2026, 14:05": a moment, when the time of day matters (a mail received, a mailbox check).
 *  With `seconds`, "13/08/2026, 14:05:09", for a log of calls a few seconds apart. */
export function formatDateTime(value: string | Date, { seconds = false }: { seconds?: boolean } = {}): string {
  const d = toDate(value);
  return Number.isNaN(d.getTime()) ? String(value) : (seconds ? DATE_TIME_SECONDS : DATE_TIME).format(d);
}

/** The text a date field shows for a YYYY-MM-DD day: "13/08/2026". Anything else is shown as it is. */
export function dayFirstText(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  return m ? `${m[3]}/${m[2]}/${m[1]}` : iso;
}

/**
 * The YYYY-MM-DD day a person typed or pasted day first: "13/08/2026", "13.8.2026" or "13-08-2026".
 * A pasted YYYY-MM-DD is taken as it is. Returns null for anything that is not one whole real day
 * (a two-digit year, a half-typed date, 31/04).
 */
export function parseDayFirst(text: string): string | null {
  const t = text.trim();
  const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec(t);
  const dmy = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/.exec(t);
  const [y, mo, d] = iso ? [iso[1], iso[2], iso[3]] : dmy ? [dmy[3], dmy[2], dmy[1]] : [];
  if (!y) return null;
  const year = Number(y), month = Number(mo), day = Number(d);
  const check = new Date(Date.UTC(year, month - 1, day));
  if (check.getUTCFullYear() !== year || check.getUTCMonth() !== month - 1 || check.getUTCDate() !== day) return null;
  return `${y}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}
