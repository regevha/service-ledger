import { formatDayFirst } from '../isoDay';
import { useContext, useEffect, useId, useLayoutEffect, useRef } from 'react';
import type { Report } from '../api';
import { batchCompletion } from '../batchCompletion';
import { ReportCompletionContext } from '../reportCompletionContext';
import './reportCompletion.css';

interface Action {
  label: string;
  run: () => void;
  testId?: string;
}

function reportCount(count: number) {
  return `${count} ${count === 1 ? 'report' : 'reports'}`;
}

/** The calendar day in the viewer's own time zone. */
function localDay(value: string): string {
  const date = new Date(value);
  const pad = (number: number) => String(number).padStart(2, '0');
  return `${pad(date.getDate())}/${pad(date.getMonth() + 1)}/${date.getFullYear()}`;
}

export function ReportCompletion({
  report,
  instrumentLabel,
  typeLabel,
  onViewReport,
  onViewInstrument,
  onUploadMore,
  fromIntake = false,
}: {
  report: Report;
  instrumentLabel?: string;
  typeLabel?: string;
  onViewReport?: () => void;
  onViewInstrument?: (instrumentId: string) => void;
  onUploadMore?: () => void;
  fromIntake?: boolean;
}) {
  const context = useContext(ReportCompletionContext);
  const heading = useRef<HTMLHeadingElement>(null);
  const headingId = useId();
  const batch = context ? batchCompletion(context.batchItems, report.id) : null;
  const markFinalized = context?.markFinalized;
  const inBatch = batch !== null;
  const complete = batch?.remaining === 0;

  useEffect(() => {
    if (inBatch) markFinalized?.(report.id);
  }, [inBatch, markFinalized, report.id]);

  useLayoutEffect(() => {
    heading.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, []);

  const instrumentId = report.instrument_id;
  const openInstrument = onViewInstrument ?? context?.openInstrument;
  const instrument: Action | undefined = instrumentId && openInstrument
    ? { label: 'View instrument', run: () => openInstrument(instrumentId), testId: fromIntake ? 'intake-view-instrument' : undefined }
    : undefined;
  const openReport: Action | undefined = onViewReport
    ? { label: 'View report', run: onViewReport, testId: fromIntake ? 'intake-open-report' : undefined }
    : undefined;
  const uploadMore: Action | undefined = onUploadMore || context
    ? { label: 'Upload more reports', run: inBatch ? () => context?.uploadMore(complete) : onUploadMore ?? (() => context?.uploadMore(false)) }
    : undefined;
  const home: Action | undefined = context && complete ? { label: 'Back to home', run: context.goHome } : undefined;
  const backToBatch: Action | undefined = context && inBatch && !complete
    ? { label: 'Back to queue', run: context.openBatch }
    : undefined;
  const nextId = batch?.nextReportId;
  const next: Action | undefined = context && nextId
    ? { label: 'Review next report', run: () => context.openReport(nextId) }
    : undefined;
  const primary = next ?? home ?? backToBatch ?? openReport ?? uploadMore;
  const links = (batch && !complete ? [backToBatch] : [uploadMore]).filter((action): action is Action => Boolean(action) && action !== primary);

  const status = batch
    ? complete
      ? `${reportCount(batch.finalized)} finalized.`
      : `Saved. ${reportCount(batch.remaining)} left in this batch.`
    : report.finalized_at
      ? `Saved on ${localDay(report.finalized_at)}.`
      : 'Saved.';
  const pending = batch && [
    batch.working > 0 ? `${batch.working} waiting or processing` : null,
    batch.needsAttention > 0 ? `${batch.needsAttention} ${batch.needsAttention === 1 ? 'needs' : 'need'} attention` : null,
    batch.duplicates > 0 ? `${batch.duplicates} already on file` : null,
  ].filter(Boolean).join(' · ');

  return (
    <section className="section success-panel review-completion" aria-labelledby={headingId} data-testid={fromIntake ? 'intake-success' : 'report-completion'}>
      <div className="completion-check" aria-hidden="true">
        <svg width="29" height="29" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
          <path d="m5 12 4 4L19 6" />
        </svg>
      </div>
      <h2 id={headingId} tabIndex={-1} ref={heading}>{complete ? 'Batch complete' : 'Report finalized'}</h2>
      <div aria-live="polite">
        <p>{status}</p>
        {pending && <p className="completion-pending">{pending}</p>}
      </div>
      <div className="completion-report" data-testid={fromIntake ? 'intake-success-summary' : undefined}>
        {instrument ? <button type="button" className="link-button" data-testid={instrument.testId} onClick={instrument.run}>
          {instrumentLabel ?? instrument.label}
        </button> : <strong>{instrumentLabel ?? 'Instrument'}</strong>}
        <span>{[typeLabel, report.report_date && formatDayFirst(report.report_date)].filter(Boolean).join(' · ') || 'Service report'}</span>
      </div>
      {primary && <button type="button" className="btn primary" data-testid={primary.testId} onClick={primary.run}>{primary.label}</button>}
      {links.length > 0 && (
        <div className="completion-links">
          {links.map((action) => (
            <button key={action.label} type="button" className="link-button" data-testid={action.testId} onClick={action.run}>
              {action.label}
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
