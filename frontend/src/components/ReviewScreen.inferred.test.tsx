// @vitest-environment jsdom
// Fields the model infers are accepted from their own level, with a "not sure" badge below the global one (#645).
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { ReviewScreen } from './ReviewScreen';
import type { ReportTemplate } from '../api';

afterEach(cleanup);
// jsdom has no scrolling; the finalize question scrolls itself into view.
Element.prototype.scrollIntoView = () => {};

const template: ReportTemplate = {
  id: 't1',
  instrument_type: 'flow_cytometer',
  report_type: 'repair',
  model: null,
  field_schema: {
    fields: [
      { name: 'fault_category', type: 'text', unit: null, notes: null, inferred_by_model: true, accept_level: 0.6 },
      { name: 'serial_number', type: 'text', unit: null, notes: null },
    ],
  },
};

function renderReview({
  confidences,
  fields = { fault_category: 'optics', serial_number: 'SN-TEST-1' },
  schema = template,
}: {
  confidences: Record<string, number>;
  fields?: Record<string, unknown>;
  schema?: ReportTemplate;
}) {
  const onFinalize = vi.fn();
  render(
    <ReviewScreen
      template={schema}
      fields={fields}
      reportDate="2026-12-01"
      onReportDateChange={() => {}}
      fieldConfidences={confidences}
      fieldConfidenceThreshold={0.7}
      onChange={() => {}}
      onSave={() => {}}
      onFinalize={onFinalize}
    />,
  );
  return { onFinalize };
}

const field = (name: string) => document.querySelector<HTMLElement>(`[data-field="${name}"]`)!;
const badge = (name: string) => field(name).querySelector('.badge')?.textContent;
const markButton = (name: string) => within(field(name)).queryByRole('button', { name: /Mark as checked/ });
const finalize = () => fireEvent.click(screen.getByRole('button', { name: 'Save & finalize report' }));

describe('ReviewScreen: an inferred field accepted from 60%', () => {
  it('below the accept level it is flagged and finalize asks first', () => {
    const { onFinalize } = renderReview({ confidences: { fault_category: 0.59, serial_number: 0.9 } });
    expect(field('fault_category').className).toContain('pending');
    expect(badge('fault_category')).toBe('59% confident · review');
    expect(markButton('fault_category')).not.toBeNull();
    finalize();
    expect(onFinalize).not.toHaveBeenCalled();
    expect(document.querySelector('#finalize-confirm')).not.toBeNull();
  });

  it.each([0.6, 0.69])('at %s it is accepted as "not sure" and finalize does not ask', (confidence) => {
    const { onFinalize } = renderReview({ confidences: { fault_category: confidence, serial_number: 0.9 } });
    expect(field('fault_category').className).not.toContain('pending');
    expect(badge('fault_category')).toBe(`${Math.round(confidence * 100)}% confident · not sure`);
    expect(markButton('fault_category')).toBeNull();
    finalize();
    expect(onFinalize).toHaveBeenCalledOnce();
  });

  it('from the global threshold up it is a normal confident reading', () => {
    renderReview({ confidences: { fault_category: 0.7, serial_number: 0.9 } });
    expect(badge('fault_category')).toBe('70% confident');
    expect(field('fault_category').querySelector('.badge-good')).not.toBeNull();
  });

  it('a known confidence with no value is flagged', () => {
    renderReview({ confidences: { fault_category: 0.95 }, fields: { fault_category: '' } });
    expect(field('fault_category').className).toContain('pending');
    expect(badge('fault_category')).toBe('95% confident · review');
  });

  it('with no confidence (a saved report) it is not flagged', () => {
    const { onFinalize } = renderReview({ confidences: {} });
    expect(document.querySelectorAll('.field.pending')).toHaveLength(0);
    finalize();
    expect(onFinalize).toHaveBeenCalledOnce();
  });

  it('without its own level it uses the global threshold', () => {
    const schema: ReportTemplate = {
      ...template,
      field_schema: { fields: [{ name: 'fault_category', type: 'text', unit: null, notes: null, inferred_by_model: true }] },
    };
    renderReview({ schema, confidences: { fault_category: 0.65 } });
    expect(badge('fault_category')).toBe('65% confident · review');
  });

  it('serial number stays strict', () => {
    renderReview({ confidences: { fault_category: 0.9, serial_number: 0.65 } });
    expect(field('serial_number').className).toContain('pending');
    expect(badge('serial_number')).toBe('65% confident · review');
  });
});
