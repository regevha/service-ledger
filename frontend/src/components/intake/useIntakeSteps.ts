import { plainMessage } from '../../plainMessages';
import { deleteReport, ApiError, classifyAttachment, confirmTemplate, createReport, extractAttachment, findTemplate, getExtractionJob, listInstrumentTypes, getReport, getTranslation, PollAborted, cancelExtractionJob, translateAttachment, uploadAttachment, type ClassificationResult, type Instrument, type ReportType } from '../../api';
import type { BatchItem } from '../../batchState';
import { NOT_A_SERVICE_REPORT, REPORT_TYPE_LABEL } from '../../labels';
import { prepareUpload } from '../../imageUpload';
import type { TemplateRequest } from '../../templateRequest';
import type { useConfirmLeave } from '../../navigationGuard';
import { useRef, type Dispatch, type SetStateAction } from 'react';
import { describeSerialMatch, type SerialNotice } from './serialNotices';
import type { Phase, PhaseAction, WaitingForTemplate } from './phases';
import type { useIntakeJobs } from './useIntakeJobs';
import type { useReviewState } from './useReviewState';
import type { useTranslationReview } from './useTranslationReview';

/** Everything the intake steps read from or write to in the container; see IntakeFlow. */
export type IntakeStepsContext = Omit<ReturnType<typeof useIntakeJobs>, 'forgetJob'> &
  ReturnType<typeof useReviewState> &
  Pick<ReturnType<typeof useTranslationReview>, 'setTranslation'> & {
    phase: Phase;
    dispatchPhase: Dispatch<PhaseAction>;
    confirmLeave: ReturnType<typeof useConfirmLeave>;
    files: File[];
    instruments: Instrument[];
    classificationConfidenceThreshold: number;
    pickInstrumentId: string;
    pickReportType: ReportType | '';
    setPickInstrumentId: Dispatch<SetStateAction<string>>;
    setPickReportType: Dispatch<SetStateAction<ReportType | ''>>;
    setSerialNotice: Dispatch<SetStateAction<SerialNotice | null>>;
    setUnitChosen: Dispatch<SetStateAction<boolean>>;
    noteDuplicates: (ids: string[] | undefined) => void;
    chooseAnotherFile: () => void;
    requestTemplate: (waiting: WaitingForTemplate) => void;
    resetToIntake: () => void;
    onCancel?: () => void;
    preserveExisting?: boolean;
    onQueueUpdate?: (id: string, patch: Partial<BatchItem>) => void;
    onCreateTemplate?: (request: TemplateRequest) => void;
    onInstrumentAdded?: () => Promise<void> | void;
  };

/**
 * The intake wizard's steps (upload, classify, resolve a template, translate, extract) and the
 * handlers that start them. Each step shows a "working" phase, calls the API, and lands on the same
 * error phase on failure. Called on every render, so the steps close over that render's values exactly
 * as the functions inside IntakeFlow used to.
 */
export function useIntakeSteps(ctx: IntakeStepsContext) {
  const {
    abortRef,
    attachmentId,
    cancelledRef,
    chooseAnotherFile,
    classification,
    classificationConfidenceThreshold,
    confirmLeave,
    discardDraft,
    discardDraftRef,
    dispatchPhase,
    draftIdRef,
    files,
    instruments,
    jobIdRef,
    loadExtraction,
    noteDuplicates,
    onCancel,
    onCreateTemplate,
    onInstrumentAdded,
    phase,
    preserveExisting,
    pickInstrumentId,
    pickReportType,
    pollJob,
    report,
    requestTemplate,
    resetToIntake,
    setAttachmentId,
    setClassification,
    setPickInstrumentId,
    setPickReportType,
    setReport,
    setSerialNotice,
    setTemplate,
    setTranslation,
    setUnitChosen,
    submitOrResume,
    submittedJobs,
    template,
  } = ctx;
  // The fleet as the in-flight steps below should see it: the prop, plus any
  // instrument added during this intake (the prop only catches up after the
  // app reloads its list, and these async steps hold an older render's copy).
  const instrumentsRef = useRef(instruments);
  instrumentsRef.current = instruments;

  // Every step below (upload, classify, resolve-template, extract)
  // follows the same shape: show a "working" phase, run some API calls, and
  // on any failure land on the *same* error phase — a banner with the
  // ApiError's own message (or a step-specific fallback for a network/
  // unexpected failure) and a "Try again" button that just re-runs that same
  // step with its original arguments. `failPhase` is that landing (also used
  // directly for a job that finished with status 'failed', which isn't a
  // thrown exception); `attempt` wraps a step's body so each step below only
  // states its fallback message, its retry, and what it actually does.
  function failPhase(message: string, retry: () => void, action?: { label: string; run: () => void }, retryLabel?: string) {
    if (cancelledRef.current) return;
    // The step that was running stays the one the step bar shows, and names what failed.
    const plain = plainMessage(message);
    dispatchPhase({
      type: 'fail',
      message: plain,
      detail: plain === message ? undefined : message,
      retry,
      retryLabel,
      action,
    });
  }

  async function attempt(fallbackMessage: string, retry: () => void, fn: () => Promise<void>) {
    if (cancelledRef.current) return;
    try {
      await fn();
    } catch (e) {
      // Cancelled: the person is not waiting for this step any more, so there is nothing to report.
      if (cancelledRef.current || e instanceof PollAborted) {
        // A step that was cut off by Cancel may have left the draft behind (its delete raced the step).
        if (discardDraftRef.current && draftIdRef.current) void discardDraft(draftIdRef.current);
        return;
      }
      failPhase(e instanceof ApiError ? e.message : fallbackMessage, retry);
    }
  }

  // Cancel on the working screen: stop the job, remove the draft this attempt created (nothing in
  // it is the person's work yet), then return to a clean upload screen.
  async function handleCancel() {
    if (cancelledRef.current) return; // already cancelling
    cancelledRef.current = true;
    abortRef.current.abort();
    submittedJobs.current.clear();
    const jobId = jobIdRef.current;
    discardDraftRef.current = !preserveExisting;
    const draftId = !preserveExisting && phase.name !== 'review' && phase.name !== 'done' ? draftIdRef.current : null;
    // Stop the job first: deleting a report whose scan is still being read is refused.
    if (jobId && !preserveExisting) await cancelExtractionJob(jobId).catch(() => undefined);
    if (draftId) await discardDraft(draftId);
    if (onCancel) {
      onCancel();
    } else {
      resetToIntake();
      cancelledRef.current = false;
      discardDraftRef.current = false;
      abortRef.current = new AbortController();
    }
  }

  function waitForJob(jobId: string, timeoutMs?: number) {
    return pollJob(jobId, {
      timeoutMs,
      onStatusChange: (status) => dispatchPhase({ type: 'job-status', status }),
    });
  }

  async function runExtraction(attId: string, reportId: string) {
    dispatchPhase({ type: 'working', label: 'Reading the fields from the document…' });
    await attempt('Extraction failed unexpectedly.', () => void runExtraction(attId, reportId), async () => {
      // §3/§9: this only enqueues the job — app/worker.py is what actually
      // runs it — so wait for it to leave pending/extracting before reading
      // the result back.
      const startedAt = performance.now();
      const submitted = await submitOrResume(`extract:${attId}`, () => extractAttachment(attId));
      const job = await waitForJob(submitted.id);
      const elapsedSeconds = (performance.now() - startedAt) / 1000;
      if (job.status === 'failed') {
        failPhase(job.error_message || 'Extraction failed for an unknown reason.', () => void runExtraction(attId, reportId));
        return;
      }
      const refreshed = await getReport(reportId);
      if (cancelledRef.current) return;
      if (!refreshed.applied_template) throw new Error("The report's selected template is missing.");
      setTemplate(refreshed.applied_template);
      loadExtraction(refreshed, elapsedSeconds);
      ctx.onQueueUpdate?.(reportId, { state: 'ready', message: undefined, resume: undefined, classificationJobId: undefined });
      dispatchPhase({ type: 'show', name: 'review' });
    });
  }

  async function resolveAndExtract(
    reportId: string,
    attId: string,
    model: string,
    reportType: ReportType,
    instrumentId: string,
    instrumentType: string
  ) {
    dispatchPhase({ type: 'working', label: 'Finding the right form…' });
    await attempt(
      'Could not resolve a template.',
      () => void resolveAndExtract(reportId, attId, model, reportType, instrumentId, instrumentType),
      async () => {
        const tpl = await findTemplate(model, reportType, instrumentType);
        if (!tpl) {
          // Common for a new kind of instrument: it has no generic template yet.
          const kind = await listInstrumentTypes()
            .then((types) => types.find((t) => t.key === instrumentType)?.display_name ?? instrumentType)
            .catch(() => instrumentType);
          const instrument = instrumentsRef.current.find((inst) => inst.id === instrumentId);
          failPhase(
            `There is no ${REPORT_TYPE_LABEL[reportType]} template for ${kind} / ${model} yet. ` +
              (onCreateTemplate
                ? 'Create one now and this report is read again with it.'
                : 'Create one on the Templates tab (choose this instrument type), then upload the report again.'),
            () => void resolveAndExtract(reportId, attId, model, reportType, instrumentId, instrumentType),
            instrument && onCreateTemplate
              ? {
                  label: `Create a ${REPORT_TYPE_LABEL[reportType]} template for ${model}`,
                  run: () => requestTemplate({ reportId, attachmentId: attId, instrument, reportType }),
                }
              : undefined
          );
          return;
        }
        const updated = await confirmTemplate(reportId, instrumentId, tpl.id);
        const pinned = updated.applied_template;
        if (!pinned) throw new Error("The report's selected template is missing.");
        setReport(updated);
        setTemplate(pinned);
        await runExtraction(attId, reportId);
      }
    );
  }

  // Every upload is checked for language first (a cheap local check for a PDF
  // with text, one model call for a scan). Translations awaiting review stop
  // at the review screen. Other uploads continue to classification.
  async function runTranslation(attId: string, reportId: string, includePages: number[] = []) {
    dispatchPhase({
      type: 'working',
      label: includePages.length ? 'Translating again…' : 'Checking the language of the document…',
    });
    await attempt('Translation failed unexpectedly.', () => void runTranslation(attId, reportId, includePages), async () => {
      const submitted = await submitOrResume(`translate:${attId}:${includePages.join(',')}`, () =>
        translateAttachment(attId, includePages)
      );
      const job = await waitForJob(submitted.id, 300_000);
      if (job.status === 'failed') {
        failPhase(job.error_message || 'Translation failed for an unknown reason.', () => void runTranslation(attId, reportId, includePages));
        return;
      }
      const current = await getTranslation(attId);
      if (cancelledRef.current) return;
      if (current.status === 'pending_review') {
        setTranslation(current);
        dispatchPhase({ type: 'show', name: 'review-translation' });
        return;
      }
      await runClassification(attId, reportId);
    });
  }

  async function handleInstrumentAdded() {
    if (!attachmentId || !report) return;
    // Wait for the app to reload the fleet, then classify the same document
    // again against it.
    await onInstrumentAdded?.();
    await runClassification(attachmentId, report.id);
  }

  async function resumeQueued(reportId: string, jobId?: string) {
    dispatchPhase({ type: 'working', label: 'Opening report…' });
    await attempt('Could not open the queued report.', () => void resumeQueued(reportId, jobId), async () => {
      const saved = await getReport(reportId);
      if (cancelledRef.current) return;
      const attId = saved.attachments[0]?.id;
      if (!attId) throw new Error('Missing attachment');
      setAttachmentId(attId);
      setReport(saved);
      // Never re-read a report that progressed while the queue was closed.
      if (saved.status === 'extracted' || saved.status === 'in_review' || saved.status === 'finalized') {
        ctx.onQueueUpdate?.(reportId, { state: saved.status === 'finalized' ? 'approved' : 'ready', resume: undefined, message: undefined });
        ctx.onCancel?.();
        return;
      }
      const translation = await getTranslation(attId);
      if (cancelledRef.current) return;
      if (translation.status === 'pending_review') {
        setTranslation(translation);
        dispatchPhase({ type: 'show', name: 'review-translation' });
      } else if (saved.applied_template && saved.instrument_id) {
        setTemplate(saved.applied_template);
        await runExtraction(attId, reportId);
      } else {
        await runClassification(attId, reportId, jobId);
      }
    });
  }

  async function runClassification(attId: string, reportId: string, previousJobId?: string) {
    setUnitChosen(false);
    dispatchPhase({ type: 'working', label: 'Reading the instrument and visit type…' });
    await attempt('Classification failed unexpectedly.', () => void runClassification(attId, reportId, previousJobId), async () => {
      // §3/§9: submit returns a pending job immediately; app/worker.py picks
      // it up in the background and this polls until it's done.
      const job = previousJobId ? await getExtractionJob(previousJobId)
        : await waitForJob((await submitOrResume(`classify:${attId}`, () => classifyAttachment(attId))).id);
      if (cancelledRef.current) return;
      if (previousJobId && (job.attachment_id !== attId || !job.classification)) {
        failPhase('Could not restore the classification.', () => void runClassification(attId, reportId));
        return;
      }
      if (job.status === 'failed') {
        failPhase(
          job.error_message || 'Classification failed for an unknown reason.',
          () => void runClassification(attId, reportId)
        );
        return;
      }
      const result = job.classification as unknown as ClassificationResult;
      if (result.recognized === false && !preserveExisting) {
        // Not a service report: nothing to pick or add. Remove the draft made for it
        // and offer another file, instead of the fleet form.
        await discardDraft(reportId);
        setReport(null);
        failPhase(NOT_A_SERVICE_REPORT, chooseAnotherFile, undefined, 'Choose another file');
        return;
      }
      setClassification(result);
      noteDuplicates(result.duplicate_report_ids);
      setSerialNotice(
        describeSerialMatch(
          result,
          instrumentsRef.current,
          result.resolved_instrument_id
            ? instrumentsRef.current.find((inst) => inst.id === result.resolved_instrument_id)
            : undefined,
          classificationConfidenceThreshold
        )
      );
      if (result.resolved_template_id && result.resolved_instrument_id) {
        const refreshed = await getReport(reportId);
        if (cancelledRef.current) return;
        const tpl = refreshed.applied_template;
        if (!tpl) throw new Error("The report's selected template is missing.");
        setTemplate(tpl);
        setReport(refreshed);
        await runExtraction(attId, reportId);
      } else {
        ctx.onQueueUpdate?.(reportId, { state: 'attention', resume: 'classification', classificationJobId: job.id,
          message: 'Choose the instrument and report type.' });
        // Pre-select the guessed model's instrument by id — pickInstrumentId
        // (not model) is what the confirm screen's <select> and
        // handleConfirmClassification below actually use, since model alone
        // can't tell two same-model instruments apart. Only pre-select when
        // exactly one instrument has that model: with none, or with several
        // (which is also why the backend didn't auto-resolve it), leave it
        // on the "Select instrument…" placeholder so the technician has to
        // choose the unit themselves rather than confirm an arbitrary one.
        // The backend's suggested_instrument_id already folds in the serial
        // number read off the document (and falls back to "the only unit of
        // that model"); older results without it get the model-only rule.
        const guessed = instrumentsRef.current.filter((inst) => inst.model === result.instrument.value);
        setPickInstrumentId(result.suggested_instrument_id ?? (guessed.length === 1 ? guessed[0].id : ''));
        // Only a clear reading is pre-selected; an uncertain one has to be chosen.
        setPickReportType(
          result.report_type.confidence >= classificationConfidenceThreshold ? ((result.report_type.value as ReportType) ?? '') : ''
        );
        dispatchPhase({ type: 'show', name: 'confirm-classification' });
      }
    });
  }

  // Creating the report and uploading its scan are two steps with separate
  // retries. They used to share one, so a "Try again" after a failed upload
  // re-ran createReport too — leaving the first report behind as an empty
  // draft in the reports list and instrument history, with no way to delete
  // it (§10). Now a retry after the report exists re-runs only the upload.
  async function handleStart() {
    if (files.length === 0) return;
    dispatchPhase({ type: 'working', label: 'Creating report…' });
    await attempt('Could not create the report.', () => void handleStart(), async () => {
      const newReport = await createReport({});
      draftIdRef.current = newReport.id;
      if (cancelledRef.current) {
        if (discardDraftRef.current) await discardDraft(newReport.id);
        return;
      }
      setReport(newReport);
      await uploadScan(newReport.id, await prepareUpload(files));
    });
  }

  async function uploadScan(reportId: string, scan: File) {
    dispatchPhase({ type: 'working', label: 'Uploading scan…' });
    await attempt('Upload failed unexpectedly.', () => void uploadScan(reportId, scan), async () => {
      let attachment;
      try {
        attachment = await uploadAttachment(reportId, scan);
      } catch (e) {
        if (e instanceof ApiError && e.status === 409 && e.existingReportId) {
          // This exact file was already read under another report. The draft
          // created for this attempt is empty and would only clutter the list,
          // so remove it (best effort), then point at the existing report.
          await deleteReport(reportId).catch(() => undefined);
          draftIdRef.current = null;
          setReport(null);
          dispatchPhase({ type: 'already-on-file', existingReportId: e.existingReportId });
          return;
        }
        if (e instanceof ApiError && [413, 415, 422].includes(e.status)) {
          // The file itself was refused, so trying the same one again would fail the same way.
          // The draft made for it holds nothing: remove it and offer another file.
          await deleteReport(reportId).catch(() => undefined);
          draftIdRef.current = null;
          setReport(null);
          failPhase(e.message, chooseAnotherFile, undefined, 'Choose another file');
          return;
        }
        throw e;
      }
      if (cancelledRef.current) {
        if (discardDraftRef.current) await discardDraft(reportId);
        return;
      }
      setAttachmentId(attachment.id);
      noteDuplicates(attachment.duplicate_report_ids);
      await runTranslation(attachment.id, reportId);
    });
  }

  async function handleConfirmClassification() {
    if (!report || !attachmentId) return;
    const instrument = instruments.find((inst) => inst.id === pickInstrumentId);
    if (!instrument || !pickReportType) return;
    setUnitChosen(true);
    await resolveAndExtract(report.id, attachmentId, instrument.model, pickReportType, instrument.id, instrument.instrument_type);
  }

  // Back from Review & finalize to Classify. Picking the instrument and type
  // again re-reads the document, which replaces any edits made on the review
  // screen, so the button says so.
  function backToClassification() {
    if (!classification) return;
    confirmLeave(() => {
      if (!pickInstrumentId && report?.instrument_id) setPickInstrumentId(report.instrument_id);
      if (template?.report_type) setPickReportType(template.report_type);
      dispatchPhase({ type: 'show', name: 'confirm-classification' });
    }, 'Reading the report again will replace any unsaved edits.');
  }

  return { failPhase, handleCancel, resumeQueued, runExtraction, resolveAndExtract, runTranslation, handleInstrumentAdded, runClassification, handleStart, handleConfirmClassification, backToClassification };
}
