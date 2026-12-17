import type { FieldExcerpt } from '../../api';

/** Only join nearby printed labels. Never merge guesses, different pages or distant blocks. */
export function sharedExcerpt(names: string[], excerpts?: Record<string, FieldExcerpt>) {
  const items = names.map(name => excerpts?.[name]);
  const first = items[0];
  const time = names.includes('report_date') && names.every(name => ['report_date', 'labor_hours', 'travel_hours'].includes(name));
  if (items.length < 2 || !first || !items.every((item): item is FieldExcerpt =>
    item?.kind === (time && first.kind === 'timesheet' ? 'timesheet' : 'label') && !item.continuation?.length && item.page === first.page)) return;

  const boxes = items.map(item => item.crop);
  const x = Math.min(...boxes.map(b => b.x));
  const y = Math.min(...boxes.map(b => b.y));
  const w = Math.max(...boxes.map(b => b.x + b.w)) - x;
  const h = Math.max(...boxes.map(b => b.y + b.h)) - y;
  const pairs = items.flatMap(item => item.pairs ?? []);
  if (pairs.length) {
    // Keep the page's printed row order even if the editors are in a different order.
    if (h > .3) return;
    if (time && first.kind === 'timesheet') {
      const date = items[names.indexOf('report_date')].crop;
      if (pairs.length !== names.length - 1 || !pairs.some(({ title }) =>
        title.y < date.y + date.h && title.y + title.h > date.y)) return;
    } else if (!items.every(item => item.pairs?.length === 1)) return;
    pairs.sort((a, b) => a.cell.y - b.cell.y);
  } else if (h > .17 || boxes.some(b => w > b.w * 1.25)) return;

  const excerpt: FieldExcerpt = { kind: first.kind, page: first.page, crop: { x, y, w, h }, pairs };
  return { excerpt, items };
}
