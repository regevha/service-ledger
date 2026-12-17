import { SourceLine } from './email/SourceLine';
import { formatDayFirst } from '../isoDay';
import { ReportCompletion } from './ReportCompletion';
import { useReviewDraft } from '../hooks/useReviewDraft';
import { showToast } from '../toast';
import { useContext, useEffect, useState } from 'react';
import { ReportCompletionContext } from '../reportCompletionContext';
import {
  ApiError,
  attachmentFileUrl,
  deleteReport,
  getReport,
  getReportDuplicates,
  reportPdfUrl,
  updateReportFields,
  type Instrument,
  type Report,
  type ReportDuplicate,
  type ReportListItem,
  type ReportTemplate,
} from '../api';
import { useAsyncEffect } from '../hooks/useAsyncEffect';
import { REPORT_TYPE_LABEL, STATUS_LABEL } from '../labels';
import { searchableSegments } from '../searchHighlight';
import { useMediaQuery } from '../hooks/useMediaQuery';
import { useUnsavedChangesGuard } from '../hooks/useUnsavedChangesGuard';
import { useConfirmLeave, useNavigationGuard } from '../navigationGuard';
import { reviewSnapshot } from '../reviewSnapshot';
import { downtimeOf, downtimePayload, EMPTY_DOWNTIME, sameDowntime, type DowntimeEntry } from '../downtime';
import { ReviewScreen } from './ReviewScreen';
import { RowMenu } from './RowMenu';
import { ReviewBackButton } from './review/ReviewBackButton';
import { SearchMatches } from './SearchMatches';

function describeDuplicate(d: ReportDuplicate): string {
  const article = /^[aeiou]/i.test(d.status) ? 'an' : 'a';
  const type = d.report_type ? `${REPORT_TYPE_LABEL[d.report_type].toLowerCase()} ` : '';
  const who = d.technician_name ? ` by ${d.technician_name}` : '';
  return `${article} ${d.status} ${type}report${who} from ${d.report_date ?? d.created_at.slice(0, 10)}`;
}

/**
 * One already-saved report, opened from ReportsListScreen.tsx's table (or
 * from InstrumentDetailScreen.tsx's report history). Reuses the same
 * ReviewScreen the live intake flow (IntakeFlow.tsx) uses to review a
 * freshly extracted report. This screen loads the saved extraction and opens
 * finalized reports in read-only mode.
 */
export function ReportDetailScreen({
  item,
  instruments,
  onBack,
  onDeleted,
  onOpenReport,
  onViewInstrument,
  fieldConfidenceThreshold,
  highlight,
  onContinue,
}: {
  item: ReportListItem;
  instruments: Instrument[];
  onBack: () => void;
  /** Called after the report has been deleted, instead of onBack, so the caller can refresh its list. */
  onDeleted: () => void;
  /** Open another report (the duplicate banner's "Open" button). */
  onOpenReport?: (item: ReportListItem) => void;
  onViewInstrument: (instrumentId: string) => void;
  fieldConfidenceThreshold: number;
  /** The free-text search this report was opened from; its matches are shown highlighted above the fields. */
  highlight?: string;
  onContinue?: (reportId: string) => void;
}) {
  const [reload, setReload] = useState(0);
  const [report, setReport] = useState<Report | null>(null);
  const [template, setTemplate] = useState<ReportTemplate | null>(null);
  const [fields, setFields] = useState<Record<string, unknown>>({});
  const [reportDate, setReportDate] = useState<string | null>(null);
  const [downtime, setDowntime] = useState<DowntimeEntry>(EMPTY_DOWNTIME);
  const [checkedFields, setCheckedFields] = useState<string[]>([]);
  const [busyLabel, setBusyLabel] = useState<string | null>(null);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const phone = useMediaQuery('(max-width: 620px)');
  const queue = useContext(ReportCompletionContext);
  const returnToQueue = queue?.batchItems.some(entry => entry.reportId === item.id && entry.state !== 'approved') && queue.openBatch;
  // Other saved reports that probably record the same visit as this one.
  // Advisory only: if the check fails the screen simply shows no banner.
  const [duplicates, setDuplicates] = useState<ReportDuplicate[]>([]);
  const [duplicatesNonce, setDuplicatesNonce] = useState(0);
  const [highlightOn, setHighlightOn] = useState(true);
  // A finalized report opens read-only; Edit unlocks it, and saving locks it again.
  const [editing, setEditing] = useState(false);
  // What the form held when it was loaded or last saved; the form differs from it exactly when there
  // are unsaved edits (see reviewSnapshot).
  const [savedSnapshot, setSavedSnapshot] = useState<string | null>(null);
  // A save or finalize request in flight, and why the last one failed. Both are shown on the review
  // screen itself, so a failure keeps the form and the scan view where they were.
  const [saving, setSaving] = useState<'save' | null>(null);
  const isRepair = template?.report_type === 'repair';
  const [saveError, setSaveError] = useState<string | null>(null);
  const [completed, setCompleted] = useState<Report | null>(null);
  const review = useReviewDraft({
    report: report?.id === item.id && template ? report : null, fields, reportDate, downtime: isRepair ? downtime : undefined, checkedFields, setCheckedFields, setReport,
    onDone: result => {
      setSavedSnapshot(reviewSnapshot(result.extracted_fields, result.report_date, isRepair ? downtimeOf(result) : undefined, result.review_state?.checked_fields));
      setCompleted(result);
      setDuplicatesNonce(n => n + 1);
    },
  });
  const dirty = review.draft ? review.dirty : savedSnapshot !== null && reviewSnapshot(fields, reportDate, isRepair ? downtime : undefined, checkedFields) !== savedSnapshot;
  useUnsavedChangesGuard(dirty);
  const confirmLeave = useConfirmLeave();

  useEffect(() => {
    let cancelled = false;
    getReportDuplicates(item.id)
      .then((found) => {
        if (!cancelled) setDuplicates(found);
      })
      .catch(() => {
        if (!cancelled) setDuplicates([]);
      });
    return () => {
      cancelled = true;
    };
  }, [item.id, duplicatesNonce]);

  // `setError` is reused below by handleDelete — a failure deleting lands in
  // this same banner. A failed save is shown on the review screen instead.
  const { loading, error, setError } = useAsyncEffect(
    async (isCancelled) => {
      const r = await getReport(item.id);
      if (isCancelled()) return;
      setReport(r);
      setFields(r.extracted_fields ?? {});
      setReportDate(r.report_date);
      const checks = r.review_state?.checked_fields ?? [];
      const savedDowntime = downtimeOf(r);
      setCheckedFields(checks);
      setDowntime(savedDowntime);
      setSavedSnapshot(reviewSnapshot(r.extracted_fields ?? {}, r.report_date, r.applied_template?.report_type === 'repair' ? savedDowntime : undefined, checks));
      setTemplate(r.applied_template ?? null);
    },
    [item, reload],
    'Could not load report.'
  );

  async function handleSave(): Promise<boolean> {
    if (!report || saving) return false;
    setSaving('save');
    setSaveError(null);
    // What is being saved is what the form holds now. Edits made while the request runs stay unsaved.
    const extractionId = report.review_state?.extraction_id ?? null;
    try {
      const updated = await updateReportFields(report.id, {
        extracted_fields: fields, report_date: reportDate,
        ...(isRepair ? downtimePayload(downtime) : {}),
        expected_extraction_id: extractionId,
      });
      const checks = updated.review_state?.checked_fields ?? [];
      setSavedSnapshot(reviewSnapshot(fields, reportDate, isRepair ? downtime : undefined, checks));
      setCheckedFields(checks);
      setReport(updated);
      setEditing(false);
      setDuplicatesNonce((n) => n + 1); // a save can change what matches
      showToast('Saved');
      return true;
    } catch (e) {
      setSaveError(e instanceof ApiError ? e.message : 'Saving failed unexpectedly.');
      return false;
    } finally {
      setSaving(null);
    }
  }

  // The app asks before a tab, the Back button or one of this screen's own links would throw unsaved edits away.
  useNavigationGuard('reports', dirty, review.draft ? review.save : handleSave);

  async function handleDelete() {
    if (!report) return;
    setBusyLabel('Deleting report…');
    try {
      // A finalized report is service history; the confirm text below says so,
      // and confirming sends force.
      await deleteReport(report.id, report.status === 'finalized');
      onDeleted();
    } catch (e) {
      setConfirmingDelete(false);
      setError(e instanceof ApiError ? e.message : 'Could not delete this report.');
      setBusyLabel(null);
    }
  }

  // report.instrument_id (raw ReportOut, §9) rather than item's own
  // instrument_model/instrument_serial_number — those are already resolved
  // display strings (§7), not the id this screen needs to navigate with.
  const instrument = report?.instrument_id ? instruments.find((i) => i.id === report.instrument_id) : undefined;

  if (completed?.id === item.id && template) return (
    <ReportCompletion report={completed} typeLabel={REPORT_TYPE_LABEL[template.report_type]}
      instrumentLabel={instrument ? `${instrument.model} · ${instrument.serial_number}` : undefined}
      onViewReport={() => setCompleted(null)} />
  );

  const showReview = Boolean(report && template && !loading && !busyLabel);
  const backLabel = returnToQueue ? 'Back to queue' : 'Back to reports';
  const goBack = () => confirmLeave(returnToQueue || onBack);
  return (
    <div className="section">
      {report && <SourceLine report={report} />}
      {(!showReview || (!review.draft && !phone)) && <div className="detail-nav-row review-detail-nav">
        <div className="detail-nav-links">
          {!showReview && <ReviewBackButton label={backLabel} onClick={goBack} />}
          {instrument && !phone && (
            <button className="btn small" onClick={() => confirmLeave(() => onViewInstrument(instrument.id))}>
              View instrument: {instrument.model} ({instrument.serial_number}) →
            </button>
          )}
        </div>
        {report && !confirmingDelete && !phone && (
          <button className="btn small danger" onClick={() => setConfirmingDelete(true)}>
            Delete report
          </button>
        )}
        {report && !confirmingDelete && phone && !showReview && (
          <RowMenu
            label="Report actions"
            items={[
              { label: 'Download PDF', onSelect: () => window.location.assign(reportPdfUrl(report.id)), disabled: !template, title: template ? undefined : 'No template for this report' },
              ...(report.attachments[0]
                ? [{ label: 'View original scan', onSelect: () => window.open(attachmentFileUrl(report.attachments[0].id), '_blank', 'noopener') }]
                : []),
              { label: 'Delete report', danger: true, onSelect: () => setConfirmingDelete(true) },
            ]}
          />
        )}
      </div>}

      {report && confirmingDelete && (
        <div className="banner banner-crit" role="alertdialog" aria-label="Confirm delete">
          <div>
            {report.status === 'finalized'
              ? 'This report is finalized. Deleting it permanently removes it and its scan from the service history.'
              : 'Delete this report and its scan permanently?'}{' '}
            This cannot be undone.
          </div>
          <button className="btn small danger solid" onClick={() => void handleDelete()}>
            Confirm delete
          </button>{' '}
          <button className="btn small" onClick={() => setConfirmingDelete(false)}>
            Cancel
          </button>
        </div>
      )}

      {duplicates.length > 0 && !busyLabel && (
        <div className="banner banner-warn" id="saved-duplicate-notice">
          <div>
            Possible duplicate — {duplicates.length === 1 ? 'another report seems' : `${duplicates.length} other reports seem`} to
            record the same visit as this one. Two reports for one work order usually mean the visit was loaded twice:
            compare them, keep the better record and delete the other.
          </div>
          <ul className="duplicate-list">
            {duplicates.map((d) => (
              <li key={d.id}>
                {describeDuplicate(d)} — {d.reason === 'same_file' ? 'the same scan file' : `same work order${d.work_order_number ? ` (${d.work_order_number})` : ''} on this instrument`}
                {onOpenReport && (
                  <>
                    {' '}
                    <button type="button" className="btn small" onClick={() => confirmLeave(() => onOpenReport(d))}>
                      Open that report
                    </button>
                  </>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {error && <div className="banner banner-warn">{error}</div>}

      {loading || busyLabel ? (
        <div className="working-panel">
          <div className="spinner" />
          <div>{busyLabel ?? 'Loading report…'}</div>
        </div>
      ) : report?.source?.channel === 'email' && (report.status === 'draft' || report.status === 'classified') && Object.keys(report.extracted_fields ?? {}).length === 0 ? (
        <div className="unread-panel">
          <h2 className="section-title">Not read yet</h2>
          <div id="unread-explanation" className="banner banner-info">
            {report.source?.read_state === 'waiting_for_limit' ? <><strong>Waiting for the daily limit.</strong> The app has read as many reports today as it may. This report will be read after the limit resets. Nothing for you to do.</>
              : report.source?.read_state === 'queued' ? <><strong>Being read now.</strong> This usually takes under a minute. <button className="btn small" onClick={() => setReload((value) => value + 1)}>Check again</button></>
              : report.source?.needs_report_type ? <><strong>Needs a report type.</strong> The app did not recognise this kind of report, so it has not read it. Choose Continue to pick the instrument and report type. If there is no form for it yet, you can make one from this report.</>
              : <><strong>Not read yet.</strong> The app could not finish reading this report on its own. Choose Continue to check the instrument and report type, then read it.</>}
          </div>
          <div className="ei-actions">
            {onContinue && !['waiting_for_limit', 'queued'].includes(report.source?.read_state ?? '') && <button className="btn primary" aria-describedby="unread-explanation" onClick={() => confirmLeave(() => onContinue(report.id))}>Continue</button>}
            {report.attachments[0] && <a className="btn small" href={attachmentFileUrl(report.attachments[0].id)} target="_blank" rel="noopener noreferrer">View original scan</a>}
          </div>
        </div>
      ) : report && template ? (
        <>
          {highlight && highlightOn && (
            <SearchMatches
              query={highlight}
              segments={searchableSegments(template, fields, item)}
              onClear={() => setHighlightOn(false)}
            />
          )}
        <ReviewScreen
          template={template}
          fields={fields}
          reportDate={reportDate}
          onReportDateChange={setReportDate}
          downtime={isRepair ? downtime : undefined}
          onDowntimeChange={setDowntime}
          downtimeDays={report.downtime_working_days ?? null}
          downtimeSaved={report.report_date === reportDate && sameDowntime(downtimeOf(report), downtime)}
          fieldConfidences={report.review_state?.field_confidences ?? {}}
          checkedFields={checkedFields}
          onCheckedFieldsChange={setCheckedFields}
          placeholderValues={report.review_state?.placeholder_values}
          fieldConfidenceThreshold={fieldConfidenceThreshold}
          onChange={(name, value) => setFields((prev) => ({ ...prev, [name]: value }))}
          draft={review.draft}
          onSave={() => void handleSave()}
          headerActions={confirmingDelete ? [] : [{ label: 'Delete report', danger: true, onSelect: () => setConfirmingDelete(true) }]}
          onBack={goBack}
          backLabel={backLabel}
          title={REPORT_TYPE_LABEL[template.report_type]}
          titleMeta={
            <>
              {!review.draft && `${report.report_date ? formatDayFirst(report.report_date) : 'No report date'} · ${STATUS_LABEL[report.status]}`}
              {!review.draft && instrument && !phone && ` · ${instrument.name}`}
              {instrument && (phone || review.draft) && (
                <>
                  {!review.draft && ' · '}
                  <button type="button" className="link-button" onClick={() => confirmLeave(() => onViewInstrument(instrument.id))}>
                    {review.draft ? `${instrument.model} · ${instrument.serial_number}` : instrument.name}
                  </button>
                </>
              )}
            </>
          }
          // §4: "one file per report" for MVP, so the first (only) attachment
          // is the original this report's fields came from.
          originalScanUrl={report.attachments[0] ? attachmentFileUrl(report.attachments[0].id) : undefined}
          scanInlineUrl={report.attachments[0] ? attachmentFileUrl(report.attachments[0].id, { inline: true }) : undefined}
          pdfUrl={reportPdfUrl(report.id)}
          scanAttachmentId={report.attachments[0]?.id}
          linksInMenu
          readOnly={report.status === 'finalized' && !editing}
          busy={review.busy ?? saving}
          saveError={review.error ?? saveError}
          onRetrySave={saveError ? () => void handleSave() : undefined}
          onEdit={() => setEditing(true)}
          onCancelEdit={
            report.status === 'finalized' && editing
              ? () => {
                  setFields(report.extracted_fields ?? {});
                  setReportDate(report.report_date);
                  setDowntime(downtimeOf(report));
                  setCheckedFields(report.review_state?.checked_fields ?? []);
                  setEditing(false);
                }
              : undefined
          }
        />
        </>
      ) : report ? (
        <div className="empty-hint">
          No template could be resolved for this report (its instrument or report type isn't set), so its fields
          can't be shown here.
        </div>
      ) : null}
    </div>
  );
}
