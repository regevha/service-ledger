// @vitest-environment jsdom
// The first component test (issue #512): DowntimeFields rendered with Testing Library in jsdom.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { DowntimeFields } from './DowntimeFields';
import { EMPTY_DOWNTIME, type DowntimeEntry } from '../../downtime';

afterEach(cleanup);

function renderFields(value: DowntimeEntry, extra: { days?: number | null; saved?: boolean; readOnly?: boolean; serviceDate?: string | null } = {}) {
  const onChange = vi.fn();
  render(<DowntimeFields value={value} onChange={onChange} days={extra.days ?? null} saved={extra.saved ?? true} readOnly={extra.readOnly ?? false} serviceDate={extra.serviceDate} />);
  return onChange;
}

describe('DowntimeFields', () => {
  it('with no fault date: the halves are off and the note says the field is optional', () => {
    renderFields(EMPTY_DOWNTIME);
    expect((screen.getByLabelText('Fault noticed: morning or afternoon') as HTMLSelectElement).disabled).toBe(true);
    expect((screen.getByLabelText('Service ended') as HTMLSelectElement).disabled).toBe(true);
    expect(screen.getByTestId('downtime-result').textContent).toMatch(/^Optional\./);
  });

  it('service ended shows the report\'s service date next to the half', () => {
    renderFields({ ...EMPTY_DOWNTIME, faultDate: '2026-12-01' }, { serviceDate: '2026-12-04' });
    expect(screen.getByTestId('downtime-end-date').textContent).toBe('Dec 4, 2026');
  });

  it('service ended defaults to the afternoon', () => {
    renderFields({ ...EMPTY_DOWNTIME, faultDate: '2026-12-01' });
    expect((screen.getByLabelText('Service ended') as HTMLSelectElement).value).toBe('pm');
  });

  it('typing a whole date reports it; changing a half reports the new half', () => {
    const value = { ...EMPTY_DOWNTIME, faultDate: '2026-12-01' };
    const onChange = renderFields(value);
    fireEvent.change(screen.getByLabelText('Fault first noticed on'), { target: { value: '2026-12-03' } });
    expect(onChange).toHaveBeenLastCalledWith({ ...value, faultDate: '2026-12-03' });
    fireEvent.change(screen.getByLabelText('Service ended'), { target: { value: 'am' } });
    expect(onChange).toHaveBeenLastCalledWith({ ...value, endHalf: 'am' });
  });

  it('shows the working days once saved, and asks to save while edits are unsaved', () => {
    const value = { ...EMPTY_DOWNTIME, faultDate: '2026-12-01' };
    renderFields(value, { days: 2.5, saved: true });
    expect(screen.getByTestId('downtime-result').textContent).toBe('Downtime: 2.5 working days');
    cleanup();
    renderFields(value, { days: 2.5, saved: false });
    expect(screen.getByTestId('downtime-result').textContent).toBe('The downtime is worked out when you save.');
  });
});
