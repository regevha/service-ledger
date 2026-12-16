import { formatDate } from '../dates';
import { useState } from 'react';
import { listReports, useReportPhotosEnabled, type Instrument, type ReportListItem } from '../api';
import { useAsyncEffect } from '../hooks/useAsyncEffect';
import { LoadError } from './LoadError';
import { MaintenanceBadge } from './MaintenanceBadge';
import { INSTRUMENT_STATUS_LABEL, REPORT_TYPE_LABEL, STATUS_LABEL } from '../labels';
import { InstrumentTrendSection } from './InstrumentTrendChart';
import { photoCountPill } from '../photoStrip';

/**
 * One instrument's detail page — its header/status, the trend chart
 * (InstrumentTrendChart.tsx), and its full report history. Reached from
 * ReportsListScreen.tsx's nav stack (either the filter row's "View
 * instrument details" shortcut or a report's own "View instrument" link),
 * which is also how a report opened from here returns to this same page
 * instead of all the way out to the plain reports list.
 */
export function InstrumentDetailScreen({
  instrumentId,
  instruments,
  focusTrend = false,
  onBack,
  backLabel = 'Back to reports',
  onOpenReport,
}: {
  instrumentId: string;
  instruments: Instrument[];
  /** Opened from a "Trend" link: the Trend section is open and scrolled into view. */
  focusTrend?: boolean;
  onBack: () => void;
  /** Where Back goes, in words: the Reports list unless the page was opened from Home or Instruments. */
  backLabel?: string;
  onOpenReport: (item: ReportListItem) => void;
}) {
  // The fleet is small and already fully loaded by App's own useEffect
  // (§1: a fixed instrument list) — no need for a GET /instruments/{id}
  // endpoint just to look one row up.
  const instrument = instruments.find((i) => i.id === instrumentId);
  const photosEnabled = useReportPhotosEnabled() === true;

  const [items, setItems] = useState<ReportListItem[]>([]);
  const { loading, error, retry } = useAsyncEffect(
    async (isCancelled) => {
      const list = await listReports({ instrument_id: instrumentId });
      if (!isCancelled()) setItems(list);
    },
    [instrumentId],
    "Could not load this instrument's reports."
  );

  // The tile shows the report's own date (falling back to the day it was
  // uploaded), so "most recent" has to be picked by that same date. The list
  // comes back ordered by upload time, which is not the same thing: reports
  // are often uploaded out of order, or in one batch, and then items[0] shows
  // an old service date. A draft someone just started still counts as recent
  // activity (it falls back to its upload day); ties go to the later upload.
  const activityDate = (r: ReportListItem) => r.report_date ?? r.created_at.slice(0, 10);
  const mostRecent = items.reduce<ReportListItem | undefined>((best, r) => {
    if (!best) return r;
    const a = activityDate(r);
    const b = activityDate(best);
    return a > b || (a === b && r.created_at > best.created_at) ? r : best;
  }, undefined);
  const finalizedCount = items.filter((r) => r.status === 'finalized').length;

  return (
    <div className="section">
      <button className="btn small back-link" onClick={onBack}>
        ← {backLabel}
      </button>

      {error && <LoadError message={error} onRetry={retry} />}

      {!instrument ? (
        // After a failed load the error above is the whole story; "could not be found" would be a guess.
        !error && <div className="empty-hint">This instrument could not be found.</div>
      ) : (
        <>
          <div className="instrument-header">
            <div>
              <div className="section-title report-heading">{instrument.name}</div>
              <div className="instrument-meta">
                {instrument.manufacturer ? `${instrument.manufacturer} ` : ''}{instrument.model} · S/N {instrument.serial_number}
                {instrument.institution ? ` · ${instrument.institution}` : ''}
                {instrument.location ? ` · ${instrument.location}` : ''}
                {instrument.distributor ? ` · Distributor: ${instrument.distributor}` : ''}
                {instrument.lab_manager ? ` · Lab manager: ${instrument.lab_manager}` : ''}
              </div>
            </div>
            <span className="instrument-header-pills">
              <MaintenanceBadge state={instrument.maintenance_state} dueDate={instrument.maintenance_due_date} />
              <span className={`status-pill instrument-status-${instrument.status}`}>
                {INSTRUMENT_STATUS_LABEL[instrument.status]}
              </span>
            </span>
          </div>

          <InstrumentTrendSection instrumentId={instrumentId} reports={items} focus={focusTrend} />

          {/* While the reports failed to load, no counts or "No reports on file": the error above says what happened. */}
          {!error && (
          <>
          <div className="stat-row">
            <div className="stat-tile">
              <span className="stat-value">{items.length}</span>
              <span className="stat-label">Reports on file ({finalizedCount} finalized)</span>
            </div>
            <div className="stat-tile">
              <span className="stat-value">
                {mostRecent ? formatDate(mostRecent.report_date ?? mostRecent.created_at) : '—'}
              </span>
              <span className="stat-label">
                {mostRecent
                  ? `Most recent activity${mostRecent.report_date ? '' : ' (uploaded)'} — ${mostRecent.report_type ? REPORT_TYPE_LABEL[mostRecent.report_type] : 'report'}`
                  : 'No reports on file yet'}
              </span>
            </div>
          </div>

          <div className="section-title" style={{ marginTop: 18 }}>
            Report history
          </div>

          {loading ? (
            <div className="working-panel">
              <div className="spinner" />
              <div>Loading report history…</div>
            </div>
          ) : items.length === 0 ? (
            <div className="empty-hint">No reports on file for this instrument yet.</div>
          ) : (
            <div className="instrument-report-table">
              <div className="instrument-report-row instrument-report-row-head">
                <span>Type</span>
                <span>Lab manager</span>
                <span>Report date</span>
                <span>Status</span>
              </div>
              {items.map((r) => (
                <button className="instrument-report-row instrument-report-row-body" key={r.id} onClick={() => onOpenReport(r)}>
                  <span data-label="Type">{r.report_type ? REPORT_TYPE_LABEL[r.report_type] : '—'}</span>
                  <span data-label="Lab manager">{r.technician_name ?? '—'}</span>
                  <span data-label="Report date">{formatDate(r.report_date)}</span>
                  <span data-label="Status">
                    <span className={`status-pill status-${r.status}`}>{STATUS_LABEL[r.status]}</span>
                    {photoCountPill(r.photo_count, photosEnabled) && (
                      <span className="status-pill photo-count-pill" data-testid="photo-count-pill">{photoCountPill(r.photo_count, photosEnabled)}</span>
                    )}
                  </span>
                </button>
              ))}
            </div>
          )}
          </>
          )}
        </>
      )}
    </div>
  );
}
