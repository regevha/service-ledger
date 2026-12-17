import { useState } from 'react';
import { type ClassificationResult, type Report, type ReportTemplate } from '../../api';
import { downtimeOf, EMPTY_DOWNTIME, type DowntimeEntry } from '../../downtime';

/**
 * The report being taken in and what has been read from it: the draft report, its classification,
 * scan, template, and extracted fields. It resets the form on a new upload and loads the saved values after extraction.
 */
export function useReviewState() {
  const [report, setReport] = useState<Report | null>(null);
  const [classification, setClassification] = useState<ClassificationResult | null>(null);
  const [attachmentId, setAttachmentId] = useState<string | null>(null);
  const [template, setTemplate] = useState<ReportTemplate | null>(null);
  const [checkedFields, setCheckedFields] = useState<string[]>([]);
  // Measured in the browser, from submitting the extraction to the job finishing; shown on Review & finalize only.
  const [extractionSeconds, setExtractionSeconds] = useState<number | null>(null);
  const [fields, setFields] = useState<Record<string, unknown>>({});
  const [reportDate, setReportDate] = useState<string | null>(null);
  const [downtime, setDowntime] = useState<DowntimeEntry>(EMPTY_DOWNTIME);

  /** Forget everything about the current report (back to a clean upload screen). */
  function resetReview() {
    setReport(null);
    setClassification(null);
    setAttachmentId(null);
    setTemplate(null);
    setCheckedFields([]);
    setExtractionSeconds(null);
    setFields({});
    setReportDate(null);
    setDowntime(EMPTY_DOWNTIME);
  }

  /** Show a freshly extracted report on the review screen. */
  function loadExtraction(refreshed: Report, seconds: number | null) {
    setReport(refreshed);
    const checks = refreshed.review_state?.checked_fields ?? [];
    setCheckedFields(checks);
    setExtractionSeconds(seconds);
    setFields(refreshed.extracted_fields ?? {});
    setReportDate(refreshed.report_date);
    setDowntime(downtimeOf(refreshed));
  }

  return {
    report, setReport,
    classification, setClassification,
    attachmentId, setAttachmentId,
    template, setTemplate,
    checkedFields, setCheckedFields,
    extractionSeconds,
    fields, setFields,
    reportDate, setReportDate,
    downtime, setDowntime,
    resetReview,
    loadExtraction,
  };
}
