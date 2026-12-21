import { formatDate } from '../../dates';
import { fieldLabel } from '../../fieldLabels';
import { sameValue } from '../../reviewMarks';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ApiError,
  PollAborted,
  acceptTranslation,
  applyRereadFields,
  cancelExtractionJob,
  discardTranslation,
  extractAttachment,
  getTranslation,
  pollExtractionJob,
  translateAttachment,
  type ExtractionJob,
  type ReportTemplate,
  type Translation,
} from '../../api';

/** Where a re-read is. `idle` is the normal Review screen. */
export type ReReadPhase =
  | { step: 'idle' }
  | { step: 'working'; what: 'translating' | 'reading' }
  | { step: 'translation'; translation: Translation; busy: boolean; error: string | null }
  | { step: 'compare'; job: ExtractionJob; applying: boolean; error: string | null }
  | { step: 'error'; message: string };

const IDLE: ReReadPhase = { step: 'idle' };

const messageOf = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

/**
 * The steps of "Re-read this document" on a saved report (#643): translate again (only when an accepted translation
 * is in force), the person reviews it, read the fields as a preview, compare, then apply only the fields chosen.
 * Nothing on the report changes until `apply`. Cancel stops a running job and drops a translation still waiting for
 * review; a translation the person already accepted stays (owner decision D-6).
 */
export function useReRead({
  attachmentId,
  onApplied,
}: {
  attachmentId: string | undefined;
  /** Called after the chosen fields were written, so the screen can load the report again. */
  onApplied: (count: number) => void;
}) {
  const [phase, setPhase] = useState<ReReadPhase>(IDLE);
  const abortRef = useRef<AbortController | null>(null);
  const jobIdRef = useRef<string | null>(null);
  const phaseRef = useRef<ReReadPhase>(IDLE);

  const show = useCallback((next: ReReadPhase) => {
    phaseRef.current = next;
    setPhase(next);
  }, []);

  // Leaving the screen stops the waiting (the job itself is left to finish; a later re-read picks up where it stands).
  useEffect(() => () => abortRef.current?.abort(), []);

  const fail = useCallback((e: unknown, fallback: string, signal: AbortSignal) => {
    // Cancelled meanwhile: the person is back on the report, so a late failure says nothing.
    if (e instanceof PollAborted || signal.aborted) return;
    show({ step: 'error', message: messageOf(e, fallback) });
  }, [show]);

  const runJob = useCallback(async (start: () => Promise<ExtractionJob>, signal: AbortSignal): Promise<ExtractionJob | null> => {
    const job = await start();
    // Cancel was pressed while the request was on its way: no one is waiting for this job, so stop it.
    if (signal.aborted) {
      void cancelExtractionJob(job.id).catch(() => undefined);
      throw new PollAborted();
    }
    jobIdRef.current = job.id;
    const done = await pollExtractionJob(job.id, { timeoutMs: Infinity, signal });
    jobIdRef.current = null;
    if (done.status === 'failed') {
      show({ step: 'error', message: done.error_message ?? 'Reading the document failed.' });
      return null;
    }
    return done;
  }, [show]);

  const readFields = useCallback(async (signal: AbortSignal) => {
    if (!attachmentId) return;
    show({ step: 'working', what: 'reading' });
    const done = await runJob(() => extractAttachment(attachmentId, { preview: true }), signal);
    if (!done) return;
    if (!done.preview) {
      show({ step: 'error', message: 'The new reading is missing. Try again.' });
      return;
    }
    show({ step: 'compare', job: done, applying: false, error: null });
  }, [attachmentId, runJob, show]);

  const start = useCallback(async () => {
    if (!attachmentId || phaseRef.current.step !== 'idle') return;
    abortRef.current?.abort();
    const ac = new AbortController();
    abortRef.current = ac;
    show({ step: 'working', what: 'translating' });
    try {
      const current = await getTranslation(attachmentId).catch((e: unknown) => {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      });
      if (ac.signal.aborted) return;
      // A new translation left waiting by an earlier re-read: review it first.
      if (current?.status === 'pending_review') {
        show({ step: 'translation', translation: current, busy: false, error: null });
        return;
      }
      if (current?.status === 'accepted') {
        const done = await runJob(() => translateAttachment(attachmentId, [], { reread: true }), ac.signal);
        if (!done) return;
        const next = await getTranslation(attachmentId);
        if (ac.signal.aborted) {
          // Cancelled while the new translation was being fetched: it is waiting for a review no one will do.
          if (next.status === 'pending_review') void discardTranslation(next.id).catch(() => undefined);
          return;
        }
        if (next.status === 'pending_review') {
          show({ step: 'translation', translation: next, busy: false, error: null });
          return;
        }
      }
      await readFields(ac.signal);
    } catch (e) {
      fail(e, 'Could not start the re-read.', ac.signal);
    }
  }, [attachmentId, fail, readFields, runJob, show]);

  const settleTranslation = useCallback(async (act: (t: Translation) => Promise<unknown>, fallback: string) => {
    const p = phaseRef.current;
    if (p.step !== 'translation' || p.busy) return;
    show({ ...p, busy: true, error: null });
    const ac = new AbortController();
    abortRef.current = ac;
    try {
      await act(p.translation);
    } catch (e) {
      // Stay on the translation: nothing typed is lost, and the person can try again or go back (which drops it).
      show({ ...p, busy: false, error: messageOf(e, fallback) });
      return;
    }
    try {
      await readFields(ac.signal);
    } catch (e) {
      fail(e, 'Could not read the document.', ac.signal);
    }
  }, [fail, readFields, show]);

  const acceptNewTranslation = useCallback(
    (editedText: string | undefined) => settleTranslation((t) => acceptTranslation(t.id, editedText), 'Could not accept the translation.'),
    [settleTranslation],
  );
  // Discarding the new translation keeps the earlier one in force; the document is then read with it.
  const discardNewTranslation = useCallback(
    () => settleTranslation((t) => discardTranslation(t.id), 'Could not discard the translation.'),
    [settleTranslation],
  );

  const apply = useCallback(async (names: string[]) => {
    const p = phaseRef.current;
    if (p.step !== 'compare' || p.applying || names.length === 0) return;
    show({ ...p, applying: true, error: null });
    try {
      await applyRereadFields(p.job.id, names);
    } catch (e) {
      show({ ...p, applying: false, error: messageOf(e, 'Could not apply the new reading.') });
      return;
    }
    show(IDLE);
    onApplied(names.length);
  }, [onApplied, show]);

  /** Back to the report. A running job is cancelled and a translation waiting for review is dropped; nothing else changes. */
  const cancel = useCallback(() => {
    const p = phaseRef.current;
    abortRef.current?.abort();
    const jobId = jobIdRef.current;
    jobIdRef.current = null;
    if (jobId) void cancelExtractionJob(jobId).catch(() => undefined);
    if (p.step === 'translation') void discardTranslation(p.translation.id).catch(() => undefined);
    show(IDLE);
  }, [show]);

  return { phase, start, acceptNewTranslation, discardNewTranslation, apply, cancel };
}

export interface CompareRow {
  name: string;
  label: string;
  current: unknown;
  reading: unknown;
  confidence: number | undefined;
  isDate: boolean;
}

/** The fields the new reading has a value for, in the report's order, the service date first. */
export function compareRows(
  template: ReportTemplate,
  fields: Record<string, unknown>,
  reportDate: string | null,
  job: ExtractionJob,
): { differ: CompareRow[]; same: CompareRow[] } {
  const preview = job.preview;
  const differ: CompareRow[] = [];
  const same: CompareRow[] = [];
  if (!preview) return { differ, same };
  const confidences = job.field_confidences ?? {};
  const all: CompareRow[] = [];
  if (preview.report_date) {
    all.push({ name: 'report_date', label: 'Service date', current: reportDate, reading: preview.report_date, confidence: confidences.report_date, isDate: true });
  }
  for (const f of template.field_schema.fields) {
    if (!(f.name in preview.fields)) continue;
    all.push({
      name: f.name,
      label: fieldLabel(f.name, f.unit),
      current: fields[f.name],
      reading: preview.fields[f.name],
      confidence: confidences[f.name],
      isDate: false,
    });
  }
  for (const row of all) (sameValue(row.current, row.reading) ? same : differ).push(row);
  return { differ, same };
}

/** A value as plain text: a list of rows (parts) becomes one line per row. */
export function showValue(value: unknown, isDate = false): string {
  if (value === null || value === undefined || value === '') return '';
  if (isDate && typeof value === 'string') return formatDate(value);
  if (Array.isArray(value)) {
    return value
      .map((item) =>
        item !== null && typeof item === 'object'
          ? Object.values(item as Record<string, unknown>).map((v) => String(v ?? '')).join(', ')
          : String(item),
      )
      .join('\n');
  }
  if (typeof value === 'object') return Object.entries(value as Record<string, unknown>).map(([k, v]) => `${k}: ${String(v)}`).join('\n');
  return String(value);
}

