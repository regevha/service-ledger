const ISO_DAY = /^(\d{4})-(\d{2})-(\d{2})$/;
const DAY_FIRST = /^(\d{2})\/(\d{2})\/(\d{4})$/;

/** True for a real calendar day written as YYYY-MM-DD. */
export function isIsoDay(text: string): boolean {
  const m = ISO_DAY.exec(text);
  if (!m) return false;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return d.getUTCFullYear() === Number(m[1]) && d.getUTCMonth() === Number(m[2]) - 1 && d.getUTCDate() === Number(m[3]);
}

/** Format an ISO date for day-first entry without changing the calendar day. */
export function formatDayFirst(iso: string): string {
  const parts = ISO_DAY.exec(iso);
  return parts ? `${parts[3]}/${parts[2]}/${parts[1]}` : iso;
}

/** Convert complete day-first entry to a valid ISO day. Also accept a pasted ISO day. */
export function parseDayFirst(text: string): string | null {
  const parts = DAY_FIRST.exec(text);
  const iso = parts ? `${parts[3]}-${parts[2]}-${parts[1]}` : text;
  return isIsoDay(iso) ? iso : null;
}
