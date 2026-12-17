export type ReviewSection = { title: string; names: string[]; useOriginal?: boolean };

const groupNames: Record<string, string> = {
  report_date: 'Visit', request_date: 'Visit', service_date: 'Visit', visit_type: 'Visit',
  instrument: 'Visit', model: 'Visit', serial_number: 'Visit', room: 'Visit', work_order_number: 'Visit',
  fault_description: 'Reported issue', service_description: 'Service details', root_cause: 'Reported issue',
  work_performed: 'Work performed', components_replaced: 'Work performed', parts_replaced: 'Work performed',
  labor_hours: 'Time sheet', travel_hours: 'Time sheet', start_time: 'Time sheet', end_time: 'Time sheet',
  fault_category: 'Outcome', follow_up: 'Outcome', returned_to_service: 'Outcome', outcome: 'Outcome',
};

/** Keep the template's reading order. Never separate a table from its editor. */
export function reviewSections(names: string[], hasSource?: (name: string) => boolean, dateWithHours = false): ReviewSection[] {
  const groups: ReviewSection[] = [];
  const ordered = [...names];
  const hours = ordered.findIndex(name => name === 'labor_hours' || name === 'travel_hours');
  const moveDate = dateWithHours && hours >= 0;
  ordered.splice(moveDate ? hours : 0, 0, 'report_date');
  for (const name of ordered) {
    const title = moveDate && name === 'report_date' ? 'Time sheet' : groupNames[name] ?? 'Details';
    const last = groups.at(-1);
    if (last && last.title === title && last.names.length < 3) last.names.push(name);
    else groups.push({ title, names: [name] });
  }
  // Most repair templates start with just the date and a description.
  if (!moveDate && groups[0].names.length === 1 && groups[1] && ['fault_description', 'service_description'].includes(groups[1].names[0])) {
    groups[0].names.push(groups[1].names.shift()!);
    if (!groups[1].names.length) groups.splice(1, 1);
    else groups[1].title = 'Diagnosis';
  }
  if (!hasSource) return groups;
  const unmatched: string[] = [];
  for (const group of groups) {
    group.names = group.names.filter(name => {
      if (hasSource(name)) return true;
      unmatched.push(name);
      return false;
    });
  }
  if (unmatched.length) groups.push({ title: 'Check against original', names: unmatched, useOriginal: true });
  return groups.filter(group => group.names.length);
}
