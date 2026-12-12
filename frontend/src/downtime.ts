// What a repair report records about downtime: the day the fault was first noticed, which half of
// that day, and which half of the service day the service ended in. The number of working days is
// worked out by the server; nothing here counts days.

export type Half = 'am' | 'pm';

export interface DowntimeEntry {
  faultDate: string | null;
  faultHalf: Half;
  endHalf: Half;
}

export const DEFAULT_FAULT_HALF: Half = 'am';
export const DEFAULT_END_HALF: Half = 'pm';

export const EMPTY_DOWNTIME: DowntimeEntry = { faultDate: null, faultHalf: DEFAULT_FAULT_HALF, endHalf: DEFAULT_END_HALF };

/** The entry a saved report holds; a missing half reads as its default. */
export function downtimeOf(report: {
  fault_noticed_date?: string | null;
  fault_noticed_half?: Half | null;
  service_end_half?: Half | null;
}): DowntimeEntry {
  return {
    faultDate: report.fault_noticed_date ?? null,
    faultHalf: report.fault_noticed_half ?? DEFAULT_FAULT_HALF,
    endHalf: report.service_end_half ?? DEFAULT_END_HALF,
  };
}

/** Without a fault date the halves mean nothing, so they count as the defaults. */
export function normalizeDowntime(entry: DowntimeEntry): DowntimeEntry {
  return entry.faultDate ? entry : EMPTY_DOWNTIME;
}

export function sameDowntime(a: DowntimeEntry, b: DowntimeEntry): boolean {
  const x = normalizeDowntime(a);
  const y = normalizeDowntime(b);
  return x.faultDate === y.faultDate && x.faultHalf === y.faultHalf && x.endHalf === y.endHalf;
}

/** The three values as the fields endpoint takes them. Clearing the date clears both halves (nulls). */
export function downtimePayload(entry: DowntimeEntry) {
  if (!entry.faultDate) return { fault_noticed_date: null, fault_noticed_half: null, service_end_half: null };
  return { fault_noticed_date: entry.faultDate, fault_noticed_half: entry.faultHalf, service_end_half: entry.endHalf };
}

/** "1 working day", "2.5 working days", "0.5 working days". */
export function formatWorkingDays(days: number): string {
  return `${days} working ${days === 1 ? 'day' : 'days'}`;
}

/** A repair shows a downtime bar only when it is finalized and has both the number and the day the fault was noticed. */
export function hasDowntimeBar(r: {
  status?: string;
  fault_noticed_date?: string | null;
  downtime_working_days?: number | null;
}): r is { status: 'finalized'; fault_noticed_date: string; downtime_working_days: number } {
  return r.status === 'finalized' && !!r.fault_noticed_date && r.downtime_working_days !== null && r.downtime_working_days !== undefined;
}

/** The longest run of months the model chart shows (ten years). */
export const MAX_DOWNTIME_MONTHS = 120;

export interface DowntimeMonth {
  month: string;
  working_days: number;
}

/** The most recent `max` months, and whether older ones were left out. */
export function capDowntimeMonths(months: DowntimeMonth[], max: number = MAX_DOWNTIME_MONTHS) {
  return months.length > max ? { shown: months.slice(months.length - max), cut: true } : { shown: months, cut: false };
}

const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "2026-03" becomes "Mar 2026". */
export function formatMonth(month: string): string {
  const [y, m] = month.split('-');
  return `${MONTH_NAMES[Number(m) - 1] ?? m} ${y}`;
}

/** Bar geometry on a day axis: the bar runs from the fault day to the service day, never narrower than `minWidth`. */
export function barExtent(startX: number, endX: number, minWidth: number): { x: number; width: number } {
  const width = Math.max(minWidth, endX - startX);
  return { x: startX, width };
}
