// @vitest-environment jsdom
// SL-193: a report uploaded in the app and left before it was read offers Continue on its own page, as one
// received by email always did. Invented data only.
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { Attachment, Report, ReportListItem, ReportTemplate } from '../api';

const getReport = vi.fn<(id: string) => Promise<Report>>();
vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  getReport: (id: string) => getReport(id),
  getReportDuplicates: async () => [],
  useReportPhotosEnabled: () => false,
}));

const { ReportDetailScreen } = await import('./ReportDetailScreen');

beforeAll(() => {
  // jsdom has no matchMedia; the screen asks whether it is on a phone.
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia;
});
afterEach(() => {
  cleanup();
  getReport.mockReset();
});

const ITEM: ReportListItem = {
  id: 'rep-1',
  status: 'draft',
  instrument_model: null,
  instrument_serial_number: null,
  report_type: null,
  technician_name: null,
  report_date: null,
  created_at: '2026-12-01T09:00:00Z',
  finalized_at: null,
};

const SCAN: Attachment = { id: 'att-1', report_id: 'rep-1', file_path: 'x', original_filename: 'invented-visit.pdf', file_type: 'application/pdf', page_count: 1 };

const TEMPLATE = {
  id: 'tpl-1',
  instrument_type: 'flow_cytometer',
  report_type: 'preventive_maintenance',
  model: 'Model-X',
  field_schema: { fields: [{ name: 'notes', type: 'text', unit: null, notes: null }] },
} satisfies ReportTemplate;

function report(extra: Partial<Report>): Report {
  return {
    id: 'rep-1',
    instrument_id: null,
    template_id: null,
    applied_template: null,
    status: 'draft',
    extracted_fields: {},
    technician_name: null,
    service_actions: null,
    parts_replaced: null,
    next_service_due: null,
    report_date: null,
    created_at: '2026-12-01T09:00:00Z',
    finalized_at: null,
    attachments: [SCAN],
    source: null,
    ...extra,
  };
}

function renderScreen(r: Report, onContinue = vi.fn()) {
  getReport.mockResolvedValue(r);
  render(
    <ReportDetailScreen
      item={{ ...ITEM, status: r.status }}
      instruments={[]}
      onBack={() => {}}
      onDeleted={() => {}}
      onViewInstrument={() => {}}
      fieldConfidenceThreshold={0.7}
      onContinue={onContinue}
    />
  );
  return onContinue;
}

describe('ReportDetailScreen: a report uploaded in the app and not read yet', () => {
  it('a draft with its scan explains it and offers Continue, which continues this report', async () => {
    const onContinue = renderScreen(report({}));
    const button = await screen.findByTestId('report-continue');
    expect(screen.getByTestId('unread-panel').textContent).toMatch(/uploaded in the app/);
    expect(screen.queryByText(/No template could be resolved/)).toBeNull();
    fireEvent.click(button);
    expect(onContinue).toHaveBeenCalledWith('rep-1');
  });

  it('a web upload counts as the app too (source line with channel web)', async () => {
    renderScreen(report({ source: { channel: 'web', sender_address: null, sender_label: null, received_at: '2026-12-01T09:00:00Z', read_state: null, needs_report_type: false } }));
    expect(await screen.findByTestId('report-continue')).toBeTruthy();
  });

  it('a draft with no scan has nothing to continue: it keeps the plain hint and offers no Continue', async () => {
    renderScreen(report({ attachments: [] }));
    expect(await screen.findByText(/No template could be resolved/)).toBeTruthy();
    expect(screen.queryByTestId('unread-panel')).toBeNull();
    expect(screen.queryByTestId('report-continue')).toBeNull();
  });

  it('a classified report with a template keeps its form and adds a Continue note above it', async () => {
    const onContinue = renderScreen(report({ status: 'classified', template_id: 'tpl-1', applied_template: TEMPLATE }));
    const note = await screen.findByTestId('unread-note');
    expect(screen.queryByTestId('unread-panel')).toBeNull();
    fireEvent.click(screen.getByTestId('report-continue'));
    expect(onContinue).toHaveBeenCalledWith('rep-1');
    expect(note.textContent).toMatch(/Not read yet/);
  });

  it('a read report offers no Continue', async () => {
    renderScreen(report({ status: 'extracted', template_id: 'tpl-1', applied_template: TEMPLATE, extracted_fields: { notes: 'Invented note' } }));
    await screen.findByText(/Ready to check/);
    expect(screen.queryByTestId('report-continue')).toBeNull();
    expect(screen.queryByTestId('unread-panel')).toBeNull();
  });

  it('an email draft keeps its own panel and wording', async () => {
    renderScreen(
      report({ source: { channel: 'email', sender_address: null, sender_label: null, received_at: '2026-12-01T09:00:00Z', read_state: 'needs_person', needs_report_type: false } })
    );
    expect(await screen.findByText(/could not finish reading this report on its own/)).toBeTruthy();
    expect(screen.queryByTestId('unread-panel')).toBeNull();
    expect(screen.getByRole('button', { name: 'Continue' })).toBeTruthy();
  });
});

describe('ReportDetailScreen: Re-read this document', () => {
  beforeAll(() => {
    // jsdom has no ResizeObserver; text fields watch their width.
    window.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
  });
  const read = (extra: Partial<Report> = {}) =>
    report({ status: 'in_review', template_id: 'tpl-1', applied_template: TEMPLATE, extracted_fields: { notes: 'Invented note' }, ...extra });

  it('a report in review offers it, and it is on while nothing is unsaved', async () => {
    renderScreen(read());
    const button = (await screen.findByTestId('reread-start')) as HTMLButtonElement;
    expect(button.textContent).toBe('Re-read this document');
    expect(button.disabled).toBe(false);
  });

  it('unsaved edits switch it off and say why', async () => {
    renderScreen(read());
    const box = (await screen.findByTestId('field-list')).querySelector('[data-field="notes"] textarea, [data-field="notes"] input')!;
    fireEvent.change(box, { target: { value: 'Changed by hand' } });
    expect((screen.getByTestId('reread-start') as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText('Save your changes first.')).toBeTruthy();
  });

  it('a finalized report asks the Edit confirmation first, which names the re-read', async () => {
    renderScreen(read({ status: 'finalized' }));
    fireEvent.click(await screen.findByTestId('reread-start'));
    const confirm = await screen.findByRole('alertdialog', { name: 'Reopen a finalized report' });
    expect(confirm.textContent).toMatch(/Reopen this report to re-read it/);
    expect(screen.getByRole('button', { name: 'Reopen and re-read' })).toBeTruthy();
  });

  it('a report not read yet has no button', async () => {
    renderScreen(report({ status: 'classified', template_id: 'tpl-1', applied_template: TEMPLATE }));
    await screen.findByTestId('unread-note');
    expect(screen.queryByTestId('reread-start')).toBeNull();
  });
});
