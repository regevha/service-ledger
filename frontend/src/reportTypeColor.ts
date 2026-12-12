import { REPORT_TYPE_LABEL } from './labels';
import { SERIES_COLORS } from './components/InstrumentTrendChart';

/** The color of a report type, fixed by the type's place in the list so it never changes with the data. */
export function reportTypeColor(type: string | null): string {
  const i = type ? Object.keys(REPORT_TYPE_LABEL).indexOf(type) : -1;
  return i < 0 ? 'var(--muted, #888)' : SERIES_COLORS[i % SERIES_COLORS.length];
}
