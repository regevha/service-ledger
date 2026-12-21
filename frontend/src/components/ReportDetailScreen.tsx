import { formatDate } from '../dates';
import { SourceLine } from './email/SourceLine';
import { showToast } from '../toast';
import { useEffect, useState } from 'react';
import {
  ApiError,
  attachmentFileUrl,
  deleteReport,
  finalizeReport,
  getReport,
  getReportDuplicates,
  reopenReport,
  reportPdfUrl,
  updateReportFields,
  useReportPhotosEnabled,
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
import { TranslationReview } from './TranslationReview';
import { ReReadCompare, ReReadStatus } from './review/ReReadCompare';
import { useReRead } from './review/useReRead';
import { RowMenu } from './RowMenu';
import { PhotoStrip } from './photos/PhotoStrip';
import { reportDeleteText } from '../photoStrip';
import { SearchMatches } from './SearchMatches';
import { LoadError } from './LoadError';
import { useScrollIntoViewOnMount } from './useScrollIntoViewOnMount';

function describeDuplicate(d: ReportDuplicate): string {
  const type = d.report_type ? `${REPORT_TYPE_LABEL[d.report_type].toLowerCase()} ` : '';
  const article = /^[aeiou]/i.test(type) ? 'an' : 'a';
  const who = d.technician_name ? `, lab manager ${d.technician_name}` : '';
  return `${article} ${type}report from ${formatDate(d.report_date ?? d.created_at)} (${STATUS_LABEL[d.status]}${who})`;
}

/**
 * One already-saved report, opened from ReportsListScreen.tsx's table (or
 * from InstrumentDetailScreen.tsx's report history). Reuses the same
 * ReviewScreen the live intake flow (IntakeFlow.tsx) uses to review a
 * freshly-extracted report — the two differ only in what they pass it: this
 * screen has no fresh extraction confidences to flag fields with, and only
 * offers "finalize" when the report's current status still allows it.
 */
export function ReportDetailScreen({
  item,
  instruments,
  onBack,
  backLabel = 'Back to reports',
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
  /** Where Back goes, in words: the Reports list, the instrument page, Home or Instruments. */
  backLabel?: string;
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
  const scrollIntoView = useScrollIntoViewOnMount();
  const [reload, setReload] = useState(0);
  const [report, setReport] = useState<Report | null>(null);
  const [template, setTemplate] = useState<ReportTemplate | null>(null);
  const [fields, setFields] = useState<Record<string, unknown>>({});
  const [reportDate, setReportDate] = useState<string | null>(null);
  const [downtime, setDowntime] = useState<DowntimeEntry>(EMPTY_DOWNTIME);
  const [busyLabel, setBusyLabel] = useState<string | null>(null);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const phone = useMediaQuery('(max-width: 620px)');
  // Other saved reports that probably record the same visit as this one.
  // Advisory only: if the check fails the screen simply shows no banner.
  const [duplicates, setDuplicates] = useState<ReportDuplicate[]>([]);
  const [duplicatesNonce, setDuplicatesNonce] = useState(0);
  const [highlightOn, setHighlightOn] = useState(true);
  // What the form held when it was loaded or last saved; the form differs from it exactly when there
  // are unsaved edits (see reviewSnapshot).
  const [savedSnapshot, setSavedSnapshot] = useState<string | null>(null);
  // A save, finalize or reopen request in flight, and why the last one failed. Both are shown on the review
  // screen itself, so a failure keeps the form and the scan view where they were.
  const [saving, setSaving] = useState<'save' | 'finalize' | 'reopen' | null>(null);
  const [saveError, setSaveError] = useState<{ message: string; retry: 'save' | 'finalize' | 'reopen' } | null>(null);
  // Report photos (AC-07, AC-27a): the switch, and the count as the strip last saw it (the delete confirm names the photos).
  const photosEnabled = useReportPhotosEnabled();
  const [photoCount, setPhotoCount] = useState<{ reportId: string; count: number } | null>(null);
  const isRepair = template?.report_type === 'repair';
  const dirty = savedSnapshot !== null && reviewSnapshot(fields, reportDate, isRepair ? downtime : undefined) !== savedSnapshot;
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

  // A failed load shows the plain notice with Try again. A failed delete has its own banner (deleteError
  // below), and a failed save is shown on the review screen instead.
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const { loading, error, retry } = useAsyncEffect(
    async (isCancelled) => {
      const r = await getReport(item.id);
      if (isCancelled()) return;
      setReport(r);
      setFields(r.extracted_fields ?? {});
      setReportDate(r.report_date);
      setDowntime(downtimeOf(r));
      const repair = r.applied_template?.report_type === 'repair';
      setSavedSnapshot(reviewSnapshot(r.extracted_fields ?? {}, r.report_date, repair ? downtimeOf(r) : undefined));
      setTemplate(r.applied_template ?? null);
    },
    [item, reload],
    'Could not load report.'
  );

  async function handleSave(finalize: boolean): Promise<boolean> {
    if (!report || saving) return false;
    setSaving(finalize ? 'finalize' : 'save');
    setSaveError(null);
    // What is being saved is what the form holds now. Edits made while the request runs stay unsaved.
    const sent = reviewSnapshot(fields, reportDate, isRepair ? downtime : undefined);
    try {
      // Finalizing with nothing changed since the last load or save skips the field save: the server already
      // holds these values, and a page left open on a report that someone else finalized meanwhile then
      // finalizes quietly (finalize is idempotent) instead of meeting the finalized lock (issue #504).
      // A page with changes still saves first, so changes to a finalized report are refused.
      const unchanged = savedSnapshot !== null && sent === savedSnapshot;
      const updated =
        finalize && unchanged
          ? report
          : await updateReportFields(report.id, {
              extracted_fields: fields,
              report_date: reportDate,
              ...(isRepair ? downtimePayload(downtime) : {}),
            });
      setSavedSnapshot(sent);
      const final = finalize ? await finalizeReport(report.id) : updated;
      setReport(final);
      setDuplicatesNonce((n) => n + 1); // a save can change what matches
      showToast(finalize ? 'Saved and finalized' : 'Saved');
      return true;
    } catch (e) {
      setSaveError({ message: e instanceof ApiError ? e.message : 'Saving failed unexpectedly.', retry: finalize ? 'finalize' : 'save' });
      return false;
    } finally {
      setSaving(null);
    }
  }

  // A finalized report is never changed in place (issue #504): Edit moves it back to in review first, and it
  // stays there until it is finalized again. A failure leaves it finalized and says why.
  async function handleReopen(): Promise<boolean> {
    if (!report || saving) return false;
    setSaving('reopen');
    setSaveError(null);
    try {
      setReport(await reopenReport(report.id));
      return true;
    } catch (e) {
      setSaveError({ message: e instanceof ApiError ? e.message : 'Reopening failed unexpectedly.', retry: 'reopen' });
      return false;
    } finally {
      setSaving(null);
    }
  }

  // Re-read this document (#643): translate and read the scan again, compare, and take only the fields chosen.
  const reread = useReRead({
    attachmentId: report?.attachments[0]?.id,
    onApplied: (count) => {
      showToast(count === 1 ? 'Applied 1 new reading' : `Applied ${count} new readings`);
      setReload((n) => n + 1);
      setDuplicatesNonce((n) => n + 1);
    },
  });

  // The app asks before a tab, the Back button or one of this screen's own links would throw unsaved edits away.
  useNavigationGuard('reports', dirty, () => handleSave(false));

  async function handleDelete() {
    if (!report) return;
    setBusyLabel('Deleting report…');
    setDeleteError(null);
    try {
      // A finalized report is service history; the confirm text below says so,
      // and confirming sends force.
      await deleteReport(report.id, report.status === 'finalized');
      onDeleted();
    } catch (e) {
      setConfirmingDelete(false);
      setDeleteError(e instanceof ApiError ? e.message : 'Could not delete this report.');
      setBusyLabel(null);
    }
  }

  // Not read to the end yet: a draft or a classified report with no fields. One received by email is always
  // shown as such. One uploaded in the app (SL-193) is too when it has no template to show its form with;
  // with a template its empty form stays (fields can be typed in) and a note above it offers Continue.
  // Continue needs the scan.
  const unread =
    !!report && (report.status === 'draft' || report.status === 'classified') && Object.keys(report.extracted_fields ?? {}).length === 0;
  const fromEmail = report?.source?.channel === 'email';
  const hasScan = !!report?.attachments[0];
  const canReread = hasScan && !unread && !!report && ['extracted', 'in_review', 'finalized'].includes(report.status);
  const continueReport = onContinue && report && hasScan ? () => confirmLeave(() => onContinue(report.id)) : undefined;

  // report.instrument_id (raw ReportOut, §9) rather than item's own
  // instrument_model/instrument_serial_number — those are already resolved
  // display strings (§7), not the id this screen needs to navigate with.
  const instrument = report?.instrument_id ? instruments.find((i) => i.id === report.instrument_id) : undefined;

  return (
    <div className="section">
      {report && <SourceLine report={report} />}
      <div className="detail-nav-row">
        <div className="detail-nav-links">
          <button className="btn small back-link" onClick={() => confirmLeave(onBack)}>
            ← {backLabel}
          </button>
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
        {report && !confirmingDelete && phone && (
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
      </div>

      {report && confirmingDelete && (
        <div ref={scrollIntoView} className="banner banner-crit" role="alertdialog" aria-label="Confirm delete">
          <div>
            {reportDeleteText(
              report.status === 'finalized',
              photoCount?.reportId === report.id ? photoCount.count : report.photo_count,
              photosEnabled === true,
            )}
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

      {error && <LoadError message={error} onRetry={retry} />}
      {deleteError && <div className="banner banner-warn">{deleteError}</div>}

      {loading || busyLabel ? (
        <div className="working-panel">
          <div className="spinner" />
          <div>{busyLabel ?? 'Loading report…'}</div>
        </div>
      ) : error ? null : report && unread && !fromEmail && !template && hasScan ? (
        // A draft with no scan has nothing to continue: it keeps the plain hint below, as before (owner's
        // decision covers drafts that have a document).
        <div className="unread-panel" data-testid="unread-panel">
          <h2 className="section-title">Not read yet</h2>
          <div id="unread-explanation" className="banner banner-info">
            <strong>Not finished.</strong> This report was uploaded in the app, but reading it stopped before it was done. Choose Continue to read it now.
          </div>
          <div className="ei-actions">
            {continueReport && <button className="btn primary" data-testid="report-continue" aria-describedby="unread-explanation" onClick={continueReport}>Continue</button>}
            <a className="btn small" href={attachmentFileUrl(report.attachments[0].id)} target="_blank" rel="noopener noreferrer">View original scan</a>
          </div>
        </div>
      ) : report && unread && fromEmail ? (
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
      ) : report && template && reread.phase.step !== 'idle' ? (
        reread.phase.step === 'translation' ? (
          <>
          {reread.phase.error && (
            <div className="banner banner-crit" role="alert">
              {reread.phase.error}
            </div>
          )}
          <TranslationReview
            reread
            translation={reread.phase.translation}
            originalUrl={attachmentFileUrl(report.attachments[0].id, { inline: true })}
            busy={reread.phase.busy}
            onAccept={(text) => void reread.acceptNewTranslation(text)}
            onDiscard={() => void reread.discardNewTranslation()}
            onTranslateAgain={() => undefined}
            onCancel={reread.cancel}
          />
          </>
        ) : reread.phase.step === 'compare' ? (
          <ReReadCompare
            template={template}
            fields={fields}
            reportDate={reportDate}
            job={reread.phase.job}
            threshold={fieldConfidenceThreshold}
            applying={reread.phase.applying}
            error={reread.phase.error}
            onApply={(names) => void reread.apply(names)}
            onCancel={reread.cancel}
          />
        ) : (
          <ReReadStatus phase={reread.phase} onCancel={reread.cancel} />
        )
      ) : report && template ? (
        <>
          {unread && continueReport && (
            <div className="banner banner-info" data-testid="unread-note">
              <span id="unread-note-text"><strong>Not read yet.</strong> Reading this report stopped before its fields were read. Choose Continue to read them now, or type them in below.</span>{' '}
              <button className="btn small" data-testid="report-continue" aria-describedby="unread-note-text" onClick={continueReport}>Continue</button>
            </div>
          )}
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
          fieldConfidences={{}}
          labManager={report.technician_name}
          fieldConfidenceThreshold={fieldConfidenceThreshold}
          onChange={(name, value) => setFields((prev) => ({ ...prev, [name]: value }))}
          onSave={() => void handleSave(false)}
          onFinalize={
            report.status === 'extracted' || report.status === 'in_review' ? () => void handleSave(true) : undefined
          }
          title={`${REPORT_TYPE_LABEL[template.report_type]}${instrument ? ` · ${instrument.name}` : ''}`}
          titleMeta={
            <>
              {`${report.report_date ? formatDate(report.report_date) : 'No report date'} · ${STATUS_LABEL[report.status]}`}
              {instrument && phone && (
                <>
                  {' · '}
                  <button type="button" className="link-button" onClick={() => confirmLeave(() => onViewInstrument(instrument.id))}>
                    {`${instrument.model} (${instrument.serial_number}) →`}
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
          readOnly={report.status === 'finalized'}
          busy={saving}
          saveError={saveError?.message ?? null}
          onRetrySave={
            saveError
              ? () => void (saveError.retry === 'reopen' ? handleReopen() : handleSave(saveError.retry === 'finalize'))
              : undefined
          }
          onEdit={handleReopen}
          onReread={canReread ? () => void reread.start() : undefined}
          rereadBlocked={dirty ? 'Save your changes first.' : null}
          photos={
            photosEnabled === true ? (
              <PhotoStrip
                key={report.id}
                reportId={report.id}
                photoCount={report.photo_count}
                locked={report.status === 'finalized'}
                onCountChange={(count) => setPhotoCount({ reportId: report.id, count })}
              />
            ) : undefined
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
