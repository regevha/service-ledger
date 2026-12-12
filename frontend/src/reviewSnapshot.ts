// A comparable picture of what the review form holds: the extracted fields, the service date and
// (on a repair) the fault date with its two halves.
// Two snapshots are equal exactly when nothing the user could save differs, whatever order the
// keys were added in. The review screens compare the current form against the snapshot taken when
// the values were last extracted or saved, to know whether there are unsaved edits.

import { normalizeDowntime, type DowntimeEntry } from './downtime';

function stable(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(stable);
  if (value && typeof value === 'object') {
    const source = value as Record<string, unknown>;
    return Object.fromEntries(
      Object.keys(source)
        .sort()
        .map((key) => [key, stable(source[key])])
    );
  }
  return value;
}

export function reviewSnapshot(
  fields: Record<string, unknown>,
  reportDate: string | null,
  downtime?: DowntimeEntry
): string {
  // JSON.stringify leaves out keys whose value is undefined, so {a: undefined} equals {}.
  // Without a downtime entry (not a repair) the snapshot is the same as before, so the two forms
  // of the call agree when the entry is empty.
  const entry = downtime ? normalizeDowntime(downtime) : null;
  const tail = entry && entry.faultDate ? [entry.faultDate, entry.faultHalf, entry.endHalf] : [];
  return JSON.stringify([stable(fields), reportDate ?? null, ...tail]);
}
