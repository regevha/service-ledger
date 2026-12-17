import { expect, test } from 'vitest';
import { reviewSections } from './reviewSections';

test('unmatched fields share one original after the sourced groups, preserving their order', () => {
  const names = ['serial_number', 'root_cause', 'labor_hours', 'travel_hours', 'fault_category'];
  const groups = reviewSections(names, name => ['serial_number', 'labor_hours', 'travel_hours'].includes(name));
  expect(groups.map(group => group.names)).toEqual([
    ['serial_number'], ['labor_hours', 'travel_hours'], ['report_date', 'root_cause', 'fault_category'],
  ]);
  expect(groups.filter(group => group.useOriginal)).toEqual([groups.at(-1)]);
  expect(reviewSections(names, () => true)).toEqual(reviewSections(names));
  expect(reviewSections(names, () => false)).toEqual([
    { title: 'Check against original', names: ['report_date', ...names], useOriginal: true },
  ]);
});

test('a short visit keeps its description with the date', () => {
  expect(reviewSections(['fault_description', 'root_cause', 'work_performed', 'components_replaced', 'labor_hours'])).toEqual([
    { title: 'Visit', names: ['report_date', 'fault_description'] },
    { title: 'Diagnosis', names: ['root_cause'] },
    { title: 'Work performed', names: ['work_performed', 'components_replaced'] },
    { title: 'Time sheet', names: ['labor_hours'] },
  ]);
});

test('custom fields keep their order and all fields appear once', () => {
  const fields = ['serial_number', 'fault_description', 'a', 'b', 'c', 'd', 'labor_hours', 'travel_hours'];
  const groups = reviewSections(fields);
  expect(groups.flatMap(group => group.names)).toEqual(['report_date', ...fields]);
  expect(groups.every(group => group.names.length > 0 && group.names.length <= 3)).toBe(true);
  expect(groups.at(-1)?.names).toEqual(['labor_hours', 'travel_hours']);
  expect(reviewSections([])).toEqual([{ title: 'Visit', names: ['report_date'] }]);
});

test('a date read from the time sheet moves there exactly once', () => {
  const result = reviewSections(['fault_description', 'work_performed', 'labor_hours', 'travel_hours'], () => true, true);
  expect(result.map(group => group.names)).toEqual([
    ['fault_description'], ['work_performed'], ['report_date', 'labor_hours', 'travel_hours'],
  ]);
});
