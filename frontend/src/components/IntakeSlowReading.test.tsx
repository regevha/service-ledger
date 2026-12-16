// @vitest-environment jsdom
// Issue #555 item 1 (SL-204): a slow reading says it is still reading and moves on by itself; a failed reading
// gives its reason; a missing template has its own message; a reading no reader has picked up says so; a reading
// that runs on for five minutes stops promising to move on by itself and says whom to ask.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { IntakeFlow } from './IntakeFlow';
import type { Instrument } from '../api';

vi.mock('../api/http', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./../api/http')>();
  return { ...actual, apiFetch: vi.fn() };
});
import * as http from '../api/http';
const apiFetch = vi.mocked(http.apiFetch);

const INSTRUMENT: Instrument = {
  id: 'i-1',
  name: 'Bench analyser',
  instrument_type: 'analyser',
  model: 'Model X',
  manufacturer: null,
  distributor: null,
  lab_manager: null,
  institution: null,
  serial_number: 'SN-1001',
  location: null,
} as unknown as Instrument;

const TEMPLATE = { id: 't-1', instrument_type: 'analyser', report_type: 'preventive_maintenance', model: 'Model X', field_schema: { fields: [] } };

const REPORT = {
  id: 'r-1',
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
  created_at: '2026-12-01T10:00:00Z',
  finalized_at: null,
  attachments: [],
};

function classification(resolved: boolean) {
  return {
    instrument: { value: 'Model X', confidence: 0.95 },
    report_type: { value: 'preventive_maintenance', confidence: 0.95 },
    serial_match: 'matched',
    suggested_instrument_id: 'i-1',
    resolved_template_id: resolved ? 't-1' : null,
    resolved_instrument_id: resolved ? 'i-1' : null,
    recognized: true,
  };
}

/** What each job reports: its status as a function of the seconds since it was submitted. */
type JobScript = (seconds: number) => { status: string; error_message?: string | null };

let scripts: Record<string, JobScript>;
let submittedAt: Record<string, number>;
let templates: unknown[];

function job(id: string) {
  const { status, error_message = null } = scripts[id]((Date.now() - submittedAt[id]) / 1000);
  return {
    id,
    attachment_id: 'a-1',
    kind: id,
    status,
    classification: id === 'classify' && status === 'succeeded' ? classification(templates.length > 0) : null,
    field_confidences: status === 'succeeded' ? {} : null,
    error_message,
    started_at: null,
    completed_at: null,
  };
}

function submit(id: string) {
  submittedAt[id] = Date.now();
  return job(id);
}

function fakeApi(path: string, init?: RequestInit): unknown {
  const method = init?.method ?? 'GET';
  if (path === '/reports' && method === 'POST') return REPORT;
  if (path === '/reports/r-1/attachments') return { id: 'a-1', duplicate_report_ids: [] };
  if (path === '/attachments/a-1/translate') return submit('translate');
  if (path === '/attachments/a-1/translation') return { id: 'tr-1', status: 'not_needed' };
  if (path === '/attachments/a-1/classify') return submit('classify');
  if (path === '/attachments/a-1/extract') return submit('extract');
  const jobMatch = path.match(/^\/extraction-jobs\/(\w+)$/);
  if (jobMatch) return job(jobMatch[1]);
  if (path === '/reports/r-1' && method === 'GET') {
    return templates.length > 0 ? { ...REPORT, instrument_id: 'i-1', template_id: 't-1', applied_template: TEMPLATE } : REPORT;
  }
  if (path.startsWith('/report-templates?')) return templates;
  if (path === '/instrument-types') return [{ key: 'analyser', display_name: 'Analyser' }];
  if (path === '/reports/r-1/template') return { ...REPORT, instrument_id: 'i-1', template_id: 't-1', applied_template: TEMPLATE };
  // Anything else the screens load on the side (the scan viewer, duplicates): never answers.
  return new Promise(() => undefined);
}

const quick: JobScript = (s) => ({ status: s < 1 ? 'pending' : 'succeeded' });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] });
  scripts = { translate: quick, classify: quick, extract: quick };
  submittedAt = {};
  templates = [TEMPLATE];
  apiFetch.mockImplementation((path, init) => {
    const result = fakeApi(path, init);
    return result instanceof Promise ? result : Promise.resolve(result);
  });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
});

async function startUpload() {
  render(
    <IntakeFlow instruments={[INSTRUMENT]} instrumentsError={null} fieldConfidenceThreshold={0.8} classificationConfidenceThreshold={0.7} />
  );
  const file = new File(['%PDF-1.4'], 'scan.pdf', { type: 'application/pdf' });
  fireEvent.change(screen.getByTestId('intake-file-input'), { target: { files: [file] } });
  fireEvent.click(screen.getByRole('button', { name: /Upload & classify/ }));
}

/** Moves the fake clock on in small steps, so every poll and its answer run. */
async function wait(seconds: number) {
  for (let i = 0; i < seconds * 2; i++) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
    });
  }
}

describe('a slow reading on New report', () => {
  it('says it is still reading, shows no failure, and goes on to Review by itself when the reading ends', async () => {
    scripts.extract = (s) => ({ status: s < 1 ? 'pending' : s < 150 ? 'extracting' : 'succeeded' });
    await startUpload();
    await wait(10);
    expect(screen.getByTestId('intake-working')).toHaveProperty('textContent', expect.stringContaining('Reading the fields'));
    expect(screen.queryByTestId('intake-still-reading')).toBeNull();

    await wait(95);
    expect(screen.getByTestId('intake-still-reading').textContent).toMatch(/Still reading/);
    expect(screen.getByTestId('intake-still-reading').textContent).toMatch(/moves on by itself/);
    expect(screen.queryByTestId('intake-error')).toBeNull();
    expect(screen.queryByTestId('intake-reader-not-started')).toBeNull();

    await wait(60);
    expect(screen.queryByTestId('intake-working')).toBeNull();
    expect(screen.queryByTestId('intake-error')).toBeNull();
    expect(document.querySelector('.steps .step.active')?.textContent).toMatch(/Review & finalize/);
  });
});

describe('a reading that never ends', () => {
  it('stops saying it moves on by itself after five minutes and says whom to ask, keeping Cancel', async () => {
    // A run that died with no reader left: the job stays "extracting" on the server.
    scripts.extract = (s) => ({ status: s < 1 ? 'pending' : 'extracting' });
    await startUpload();
    await wait(100);
    expect(screen.getByTestId('intake-still-reading').textContent).toMatch(/moves on by itself/);
    expect(screen.queryByTestId('intake-reading-long')).toBeNull();

    await wait(210);
    const notice = screen.getByTestId('intake-reading-long');
    expect(notice.textContent).toMatch(/Still reading/);
    expect(notice.textContent).not.toMatch(/moves on by itself/);
    expect(notice.textContent).toMatch(/If nothing changes in a few minutes, ask whoever looks after ServiceLedger\./);
    expect(screen.queryByTestId('intake-still-reading')).toBeNull();
    expect(screen.queryByTestId('intake-error')).toBeNull();
    expect(screen.getByTestId('intake-working')).toBeTruthy();
    expect(screen.getByTestId('intake-cancel')).toBeTruthy();
  });
});

describe('a reading that failed', () => {
  it('shows the reason the server gave', async () => {
    scripts.extract = (s) => ({
      status: s < 2 ? 'extracting' : 'failed',
      error_message: s < 2 ? null : 'The scan is too blurred to read. Upload a sharper copy.',
    });
    await startUpload();
    await wait(10);
    const card = screen.getByTestId('intake-error');
    expect(card.textContent).toMatch(/Reading the document failed/);
    expect(card.textContent).toMatch(/The scan is too blurred to read\. Upload a sharper copy\./);
    expect(card.className).toMatch(/state-crit/);
  });
});

describe('no template for the report', () => {
  it('says the template is missing, not that reading the document failed', async () => {
    templates = [];
    await startUpload();
    await wait(5);
    fireEvent.click(screen.getByRole('button', { name: /Confirm & continue to extraction/ }));
    await wait(2);
    const card = screen.getByTestId('intake-error');
    expect(card.textContent).toMatch(/No template for this report yet/);
    expect(card.textContent).toMatch(/There is no Preventive maintenance template for Analyser \/ Model X yet/);
    expect(card.textContent).not.toMatch(/Reading the document failed/);
    expect(card.className).toMatch(/state-info/);
    expect(card.getAttribute('role')).toBe('status');
    expect(document.querySelector('.steps .step.failed')).toBeNull();
  });
});

describe('a reading no reader has picked up', () => {
  it('says the reader has not started and may not be running, then goes on once it starts', async () => {
    scripts.classify = (s) => ({ status: s < 50 ? 'pending' : s < 80 ? 'classifying' : 'succeeded' });
    await startUpload();
    await wait(10);
    expect(screen.queryByTestId('intake-reader-not-started')).toBeNull();

    await wait(25);
    const notice = screen.getByTestId('intake-reader-not-started');
    expect(notice.textContent).toMatch(/The reader has not started on this report yet/);
    expect(notice.textContent).toMatch(/may not be running/);
    expect(notice.textContent).toMatch(/ask whoever looks after ServiceLedger/);
    expect(notice.textContent).not.toMatch(/job|worker/i);
    expect(screen.queryByTestId('intake-error')).toBeNull();

    // The reader has started but not finished: the notice is gone while the working screen is still up.
    await wait(20);
    expect(screen.queryByTestId('intake-reader-not-started')).toBeNull();
    expect(screen.getByTestId('intake-working')).toBeTruthy();
    expect(screen.queryByTestId('intake-error')).toBeNull();

    await wait(40);
    expect(screen.queryByTestId('intake-working')).toBeNull();
    expect(screen.queryByTestId('intake-error')).toBeNull();
    expect(document.querySelector('.steps .step.active')?.textContent).toMatch(/Review & finalize/);
  });
});
