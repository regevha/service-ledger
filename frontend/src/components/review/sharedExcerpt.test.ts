import { expect, test } from 'vitest';
import type { FieldExcerpt } from '../../api';
import { sharedExcerpt } from './sharedExcerpt';

const date: FieldExcerpt = { kind: 'label', page: 1, crop: { x: .1, y: .1, w: .6, h: .09 } };
const serial = { ...date, crop: { ...date.crop, y: .15 } };
const names = ['date', 'serial'];

test('nearby labels share a crop that includes both original lines', () => {
  const result = sharedExcerpt(names, { date, serial });
  expect(result?.excerpt.crop.h).toBeCloseTo(.14);
  expect(result?.items).toEqual([date, serial]);
});

test('missing, uncertain, distant and different-page evidence stays separate', () => {
  expect(sharedExcerpt(names, { date })).toBeUndefined();
  for (const change of [
    { page: 2 }, { kind: 'model' as const }, { crop: { ...serial.crop, y: .6 } },
    { crop: { ...serial.crop, w: .2 } },
  ]) {
    expect(sharedExcerpt(names, { date, serial: { ...serial, ...change } })).toBeUndefined();
  }
});

test('printed hours keep page order while field associations keep editor order', () => {
  const labor = { ...serial, pairs: [{ title: serial.crop, cell: serial.crop }] };
  const travel = { ...date, pairs: [{ title: date.crop, cell: date.crop }] };
  const result = sharedExcerpt(['labor_hours', 'travel_hours'], { labor_hours: labor, travel_hours: travel });
  expect(result?.excerpt.pairs).toEqual([...travel.pairs, ...labor.pairs]);
  expect(result?.items[0]).toBe(labor);
  expect(sharedExcerpt(names, { date, serial: labor })).toBeUndefined();
});

test('only the same time sheet shares a date with one or both hours fields', () => {
  const report_date: FieldExcerpt = { ...date, kind: 'timesheet' };
  const labor_hours = { ...report_date, pairs: [{ title: date.crop, cell: date.crop }] };
  const travel_hours = { ...labor_hours, pairs: [{ title: serial.crop, cell: serial.crop }] };
  const fields = { report_date, labor_hours, travel_hours };
  expect(sharedExcerpt(Object.keys(fields), fields)?.excerpt.pairs).toHaveLength(2);
  expect(sharedExcerpt(['report_date', 'labor_hours'], fields)?.excerpt.pairs).toHaveLength(1);
  expect(sharedExcerpt(Object.keys(fields), { ...fields, report_date: date })).toBeUndefined();
  expect(sharedExcerpt(Object.keys(fields), { ...fields, report_date: { ...report_date, page: 2 } })).toBeUndefined();
});
