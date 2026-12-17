import { downtimeOf, downtimePayload, type DowntimeEntry } from '../downtime';
import { useContext, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ApiError, finalizeReport, getReport, updateReportFields, type Report } from '../api';
import { NavigationGuardContext } from '../navigationGuard';
import { reviewSnapshot } from '../reviewSnapshot';
import type { DraftProgress } from '../components/review/DraftActions';

type Form = {
  report: Report | null;
  fields: Record<string, unknown>;
  reportDate: string | null;
  downtime?: DowntimeEntry;
  checkedFields: string[];
  setCheckedFields: (checks: string[]) => void;
  setReport: (report: Report) => void;
  onDone: (report: Report) => void;
};

function snapshot(report: Report) {
  return reviewSnapshot(report.extracted_fields ?? {}, report.report_date, report.applied_template?.report_type === 'repair' ? downtimeOf(report) : undefined, report.review_state?.checked_fields);
}

/** One write at a time. A response advances the saved baseline, never the editors. */
export function useReviewDraft({ report, fields, reportDate, downtime, checkedFields, setCheckedFields, setReport, onDone }: Form) {
  const { deciding } = useContext(NavigationGuardContext);
  const enabled = report?.status === 'extracted' || report?.status === 'in_review';
  const extraction = report?.review_state?.extraction_id ?? null;
  const key = enabled ? report.id + '/' + extraction : '';
  const [position, move] = useState<{ key: string; section: number }>();
  const savedSection = report?.review_state?.section ?? 0;
  // Moving the cursor in one tab must not invalidate another editor.
  const cursorKey = 'review-section/' + key;
  let section = savedSection;
  if (position?.key === key) section = position.section;
  else if (enabled) {
    try {
      const stored = sessionStorage.getItem(cursorKey);
      if (stored && /^\d+$/.test(stored)) section = Number(stored);
    } catch { /* Storage is optional. */ }
  }
  const [busy, setBusy] = useState<'save' | 'finalize' | null>(null);
  const [failure, fail] = useState<{ message: string; finish: boolean; sent: string; section: number } | null>(null);
  const current = reviewSnapshot(fields, reportDate, downtime, checkedFields);
  const changed = enabled && current !== snapshot(report);
  const flight = useRef<Promise<boolean> | null>(null);
  const latest = useRef(current);
  useLayoutEffect(() => { latest.current = current; }, [current]);
  useLayoutEffect(() => {
    setBusy(null);
    fail(null);
    move(undefined);
    return () => { flight.current = null; };
  }, [key]);

  function save(finish = false, checks = checkedFields): Promise<boolean> {
    if (!enabled) return Promise.resolve(false);
    if (flight.current) return flight.current;
    const sent = reviewSnapshot(fields, reportDate, downtime, checks);
    const revision = report.review_state?.revision ?? 0;
    if (finish) setCheckedFields(checks);
    setBusy(finish ? 'finalize' : 'save');
    fail(null);
    const request: Promise<boolean> = Promise.resolve().then(async () => {
      try {
        let updated = report;
        if (sent !== snapshot(report)) {
          updated = await updateReportFields(report.id, {
            ...(downtime ? downtimePayload(downtime) : {}),
            extracted_fields: fields, report_date: reportDate, checked_fields: checks,
            review_section: section, expected_extraction_id: extraction, expected_revision: revision,
          });
          if (flight.current !== request) return false;
          if (updated.review_state?.revision !== revision + 1 || updated.review_state.section !== section ||
              snapshot(updated) !== sent) {
            fail({ message: 'The saved report differs from your edits. Reopen the report to compare.', finish: false, sent, section });
            return false;
          }
          setReport(updated);
        }
        if (finish) {
          const result = await finalizeReport(report.id, extraction, updated.review_state?.revision ?? 0);
          if (flight.current !== request) return false;
          setReport(result);
          onDone(result);
        }
        return latest.current === sent;
      } catch (error) {
        if (flight.current !== request) return false;
        // A lost response can leave a successful write on the server. Only
        // accept the exact values we sent, from the same extraction.
        if (!(error instanceof ApiError) || error.status === 0 || error.status === 409) {
          const remote = await getReport(report.id).catch(() => null);
          if (flight.current !== request) return false;
          if (remote && (remote.review_state?.extraction_id ?? null) === extraction &&
              snapshot(remote) === sent && (remote.review_state?.section ?? 0) === section &&
              (remote.status === 'in_review' || (finish && remote.status === 'finalized'))) {
            setReport(remote);
            if (finish && remote.status === 'finalized') onDone(remote);
            if (!finish || remote.status === 'finalized') return latest.current === sent;
          }
        }
        fail({ message: error instanceof ApiError && error.status ? error.message : 'Could not save changes. Check your connection.', finish, sent, section });
        return false;
      } finally {
        if (flight.current === request) {
          flight.current = null;
          setBusy(null);
        }
      }
    });
    flight.current = request;
    return request;
  }

  const saveRef = useRef(save);
  useLayoutEffect(() => { saveRef.current = save; });
  useEffect(() => {
    if (!changed || busy || failure || deciding) return;
    const timer = window.setTimeout(() => void saveRef.current(), 450);
    return () => clearTimeout(timer);
  }, [key, changed, busy, failure, current, section, deciding]);

  const draft: DraftProgress | undefined = enabled ? {
    section, changeSection: index => {
      move({ key, section: index });
      try { sessionStorage.setItem(cursorKey, String(index)); } catch { /* In-memory only. */ }
    },
    status: failure ? 'failed' : busy || changed ? 'saving' : report.status === 'in_review' ? 'saved' : 'initial',
    retry: () => void save(Boolean(failure?.finish && failure.sent === current && failure.section === section)),
    finish: checks => void save(true, checks),
  } : undefined;
  return { draft, dirty: Boolean(changed || busy), busy, error: failure?.message, save };
}
