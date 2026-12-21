// @vitest-environment jsdom
// Re-read this document (#643): the comparison view. Invented data only.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { ReReadCompare } from './ReReadCompare';
import type { ExtractionJob, ReportTemplate } from '../../api';

afterEach(cleanup);

const TEMPLATE = {
  id: 'tpl-1',
  instrument_type: 'flow_cytometer',
  report_type: 'preventive_maintenance',
  model: 'Model-X',
  field_schema: {
    fields: [
      { name: 'work_performed', type: 'text', unit: null, notes: null },
      { name: 'laser_hours', type: 'number', unit: 'h', notes: null },
      { name: 'engineer_notes', type: 'text', unit: null, notes: null },
      { name: 'parts', type: 'object_array', unit: null, notes: null },
    ],
  },
} as unknown as ReportTemplate;

function job(preview: ExtractionJob['preview'], confidences: Record<string, number> = {}): ExtractionJob {
  return {
    id: 'job-1',
    attachment_id: 'att-1',
    kind: 'extract',
    status: 'succeeded',
    classification: null,
    field_confidences: confidences,
    error_message: null,
    started_at: null,
    completed_at: null,
    preview,
  } as ExtractionJob;
}

const FIELDS = { work_performed: 'Cleaned the flow cell', laser_hours: 120, engineer_notes: 'All good', parts: [{ name: 'Filter', qty: 1 }] };

function renderCompare(j: ExtractionJob, over: { applying?: boolean; error?: string | null } = {}) {
  const onApply = vi.fn();
  const onCancel = vi.fn();
  render(
    <ReReadCompare
      template={TEMPLATE}
      fields={FIELDS}
      reportDate="2026-12-01"
      job={j}
      threshold={0.8}
      applying={over.applying ?? false}
      error={over.error ?? null}
      onApply={onApply}
      onCancel={onCancel}
    />,
  );
  return { onApply, onCancel };
}

const PREVIEW = {
  fields: { work_performed: 'Replaced the flow cell', laser_hours: 120, engineer_notes: 'All good', parts: [{ name: 'Filter', qty: 1 }] },
  report_date: '2026-12-02',
};

describe('ReReadCompare', () => {
  it('lists only the fields that differ, with both values and the confidence; the rest are folded away', () => {
    renderCompare(job(PREVIEW, { work_performed: 0.62, report_date: 0.95 }));
    expect(screen.getByText('Service date')).toBeTruthy();
    expect(screen.getByText('Replaced the flow cell')).toBeTruthy();
    expect(screen.getByText('Cleaned the flow cell')).toBeTruthy();
    expect(screen.getByText(/62% confident/)).toBeTruthy();
    expect(screen.getAllByRole('group').length).toBeGreaterThan(0);
    const same = screen.getByTestId('reread-same');
    expect(same.textContent).toMatch(/3 fields agree/);
  });

  it('keeps the person\'s value by default: Apply is off until a field is switched to the new reading', () => {
    const { onApply } = renderCompare(job(PREVIEW));
    const keep = screen.getAllByLabelText('Keep mine') as HTMLInputElement[];
    expect(keep.every((k) => k.checked)).toBe(true);
    const apply = screen.getByRole('button', { name: 'Apply' }) as HTMLButtonElement;
    expect(apply.disabled).toBe(true);
    fireEvent.click(apply);
    expect(onApply).not.toHaveBeenCalled();
  });

  it('applies only the fields set to Use new reading', () => {
    const { onApply } = renderCompare(job(PREVIEW));
    const useNew = screen.getAllByLabelText('Use new reading');
    // The service date is first, work performed second: take only the second.
    fireEvent.click(useNew[1]);
    fireEvent.click(screen.getByRole('button', { name: 'Apply 1 new reading' }));
    expect(onApply).toHaveBeenCalledWith(['work_performed']);
  });

  it('can take the service date on its own', () => {
    const { onApply } = renderCompare(job(PREVIEW));
    fireEvent.click(screen.getAllByLabelText('Use new reading')[0]);
    fireEvent.click(screen.getByRole('button', { name: 'Apply 1 new reading' }));
    expect(onApply).toHaveBeenCalledWith(['report_date']);
  });

  it('a list of rows is compared as a whole and shown one line per row', () => {
    renderCompare(job({ ...PREVIEW, fields: { ...PREVIEW.fields, parts: [{ name: 'Filter', qty: 2 }] } }));
    expect(screen.getByText('Filter, 2')).toBeTruthy();
    expect(screen.getByText('Filter, 1')).toBeTruthy();
  });

  it('when the reading agrees with every field it says so and offers only the way back', () => {
    const { onCancel } = renderCompare(job({ fields: FIELDS, report_date: '2026-12-01' }));
    expect(screen.getByTestId('reread-agrees').textContent).toMatch(/agrees with every field/);
    expect(screen.queryByRole('button', { name: /Apply/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Back to the report' }));
    expect(onCancel).toHaveBeenCalled();
  });

  it('a field the new reading has no value for is left out', () => {
    renderCompare(job({ fields: { work_performed: 'Cleaned the flow cell' }, report_date: null }));
    expect(screen.getByTestId('reread-agrees')).toBeTruthy();
  });

  it('shows an apply error and Cancel goes back', () => {
    const { onCancel } = renderCompare(job(PREVIEW), { error: 'This re-read was already applied.' });
    expect(screen.getByRole('alert').textContent).toMatch(/already applied/);
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(onCancel).toHaveBeenCalled();
  });

  it('while applying, the choices and Cancel are off', () => {
    renderCompare(job(PREVIEW), { applying: true });
    expect((screen.getByRole('button', { name: 'Cancel' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getAllByLabelText('Use new reading')[0].matches(':disabled')).toBe(true);
  });
});
