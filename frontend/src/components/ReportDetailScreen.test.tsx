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
