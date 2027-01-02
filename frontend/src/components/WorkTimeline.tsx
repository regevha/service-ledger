import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import { useElementWidth } from '../hooks/useElementWidth';
import { useMediaQuery } from '../hooks/useMediaQuery';
import type { ReportListItem } from '../api';
import { REPORT_TYPE_LABEL, STATUS_LABEL } from '../labels';
import { formatDate } from '../dates';
import { reportTypeColor } from '../reportTypeColor';
import { barExtent, formatWorkingDays, hasDowntimeBar } from '../downtime';
import { photoCountPill } from '../photoStrip';

/**
 * The "Work dates" choice of the instrument page's Trend section: every report that has a date, as a
 * marker on one time axis, colored by report type. It needs no numeric field, so an instrument whose
 * reports hold only text still gets a picture of when it was worked on. Like the numeric trend it opens
 * as a table (date, type, downtime, lab manager, status) with the timeline one click away. A repair with
 * downtime is a bar from the day the fault was noticed to the service day; any other report is a dot.
 * The table lists every report, those with no work date too (at the end, not on the timeline), and each row
 * opens its report, so it replaces the page's old Report history list (issue #677).
 */

const MARGIN = { left: 24, right: 24, top: 18 };
const AXIS_GAP = 30; // from the lowest marker row to the axis
const ROW_H = 16; // reports on the same day stack upwards
const DOT_R = 6;
const PHONE_ROW_H = 12;
const PHONE_DOT_R = 4.5;
const MIN_W = 320;
const TICK_LABEL_W = 96;
const DAY_MS = 86_400_000;

type Dated = ReportListItem & { report_date: string };

const hasDate = (r: ReportListItem): r is Dated => !!r.report_date;

function dayNumber(iso: string): number {
  return Math.round(new Date(`${iso}T00:00:00Z`).getTime() / DAY_MS);
}

function isoOf(day: number): string {
  return new Date(day * DAY_MS).toISOString().slice(0, 10);
}

const MIN_SPAN_DAYS = 14; // the closest zoom: two weeks across the plot
const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
// Month steps tried in turn; below a month the steps are in days (weeks start on a Monday).
const MONTH_STEPS = [1, 2, 3, 6, 12, 24, 60, 120];
const DAY_STEPS = [1, 2, 7, 14];

interface Tick {
  day: number;
  label: string;
}

/** Round-date ticks for the window [from, to]: the smallest regular step that still fits `maxTicks` labels. */
function axisTicks(from: number, to: number, maxTicks: number): Tick[] {
  const span = to - from;
  for (const step of DAY_STEPS) {
    if (span / step <= maxTicks) {
      // Aligned to Monday for weeks (day 4 of the epoch week), to multiples of the step otherwise.
      const offset = step === 7 || step === 14 ? 4 : 0;
      const first = Math.ceil((from - offset) / step) * step + offset;
      const out: Tick[] = [];
      for (let d = first; d <= to; d += step) out.push({ day: d, label: formatDate(isoOf(d)) });
      return out;
    }
  }
  // Month starts on multiples of `step` counted from January (a year step is January 1st each year).
  const monthTicks = (step: number): Tick[] => {
    const start = new Date(from * DAY_MS);
    let monthIndex = start.getUTCFullYear() * 12 + start.getUTCMonth();
    if (Date.UTC(start.getUTCFullYear(), start.getUTCMonth(), 1) / DAY_MS < from) monthIndex += 1;
    monthIndex = Math.ceil(monthIndex / step) * step;
    const out: Tick[] = [];
    for (; ; monthIndex += step) {
      const year = Math.floor(monthIndex / 12);
      const month = monthIndex % 12;
      const day = Date.UTC(year, month, 1) / DAY_MS;
      if (day > to) break;
      out.push({ day, label: step >= 12 ? String(year) : `${MONTH_NAMES[month]} ${year}` });
    }
    return out;
  };
  // The first step that fits, but never fewer than two ticks: a step that would leave one falls back to the finer one.
  let previous: Tick[] = [];
  for (const step of MONTH_STEPS) {
    const ticks = monthTicks(step);
    if (ticks.length <= maxTicks) return ticks.length >= 2 || previous.length === 0 ? ticks : previous;
    previous = ticks;
  }
  return previous;
}

/** The work dates as a timeline, with the same reports as a table just below it (issue #449: no switch). */
export function WorkTimeline({
  reports,
  onOpenReport,
  photosEnabled = false,
}: {
  reports: ReportListItem[];
  /** Opens a report from its table row (the instrument page's in-app route, so Back returns here). */
  onOpenReport?: (item: ReportListItem) => void;
  /** Photo counts show in the Status cell only while report photos are on (the rule the old Report history used). */
  photosEnabled?: boolean;
}) {
  const cardRef = useRef<HTMLDivElement>(null);
  const measured = useElementWidth(cardRef, 640);
  const width = Math.max(MIN_W, measured);
  // Smaller markers and rows on a phone, so the timeline stays a thin strip.
  const phone = useMediaQuery('(max-width: 620px)');
  const dotR = phone ? PHONE_DOT_R : DOT_R;
  const rowH = phone ? PHONE_ROW_H : ROW_H;

  const dated = useMemo(
    () => reports.filter(hasDate).sort((a, b) => a.report_date.localeCompare(b.report_date)),
    [reports],
  );
  // Reports with no work date go after the dated ones, oldest upload first (issue #677).
  const undatedRows = useMemo(
    () => reports.filter((r) => !hasDate(r)).sort((a, b) => a.created_at.localeCompare(b.created_at)),
    [reports],
  );
  const undated = undatedRows.length;

  // A finalized repair with downtime spans the days from the fault to the service; the rest sit on their one day.
  const startDay = (r: Dated) => (hasDowntimeBar(r) ? Math.min(dayNumber(r.fault_noticed_date), dayNumber(r.report_date)) : dayNumber(r.report_date));
  const endDay = (r: Dated) => dayNumber(r.report_date);

  // Colors follow the report type, in a fixed order, so a type never changes color as the data does.
  const typeKeys = Object.keys(REPORT_TYPE_LABEL);
  const colorOf = reportTypeColor;
  const hasBars = dated.some(hasDowntimeBar);
  const typesPresent = typeKeys.filter((k) => dated.some((r) => r.report_type === k));

  // The whole range: from a few days before the first report to a few days after the last one.
  const hasData = dated.length > 0;
  // A bar can begin before the first service date, so the range starts at the earliest bar start.
  const first = hasData ? Math.min(...dated.map(startDay)) : 0;
  const last = hasData ? dayNumber(dated[dated.length - 1].report_date) : 0;
  const pad = Math.max(3, Math.round((last - first) * 0.04));
  const fullFrom = first - pad;
  const fullTo = last + pad;
  const fullSpan = fullTo - fullFrom;

  // The window shown. null is the whole range; plus/minus and dragging narrow, widen and move it.
  const [view, setView] = useState<{ from: number; to: number } | null>(null);
  const from = view ? Math.max(fullFrom, view.from) : fullFrom;
  const to = view ? Math.min(fullTo, view.to) : fullTo;
  const span = to - from;
  const zoomed = span < fullSpan - 0.5;
  const canZoomIn = span > MIN_SPAN_DAYS + 0.5;

  const zoomTo = (factor: number) => {
    const centre = (from + to) / 2;
    const nextSpan = Math.min(fullSpan, Math.max(MIN_SPAN_DAYS, span * factor));
    if (nextSpan >= fullSpan - 0.5) return setView(null);
    const nextFrom = Math.min(Math.max(fullFrom, centre - nextSpan / 2), fullTo - nextSpan);
    setView({ from: nextFrom, to: nextFrom + nextSpan });
  };

  // The marker whose card is open (date, type and an Open link).
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const drag = useRef<{ x: number; from: number; moved: boolean } | null>(null);
  const justDragged = useRef(false);

  useEffect(() => {
    if (!selectedId) return;
    const close = (e: globalThis.KeyboardEvent) => e.key === 'Escape' && setSelectedId(null);
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [selectedId]);

  if (reports.length === 0) {
    return <div className="empty-hint">No reports on file for this instrument yet.</div>;
  }

  const open = (r: ReportListItem) => onOpenReport?.(r);
  const onRowKey = (e: KeyboardEvent<HTMLTableRowElement>, r: ReportListItem) => {
    if (e.target !== e.currentTarget) return;
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      open(r);
    }
  };
  const row = (r: ReportListItem) => {
    const pill = photoCountPill(r.photo_count, photosEnabled);
    return (
      <tr
        key={r.id}
        data-testid="work-dates-row"
        className={onOpenReport ? 'work-dates-row-open' : undefined}
        tabIndex={onOpenReport ? 0 : undefined}
        title={onOpenReport ? 'Open this report' : undefined}
        onClick={onOpenReport ? () => open(r) : undefined}
        onKeyDown={onOpenReport ? (e) => onRowKey(e, r) : undefined}
      >
        <td data-label="Report date">{r.report_date ? formatDate(r.report_date) : <span className="muted">No date</span>}</td>
        <td data-label="Type">
          <span className="type-cell">
            <span className="timeline-chip" style={{ background: colorOf(r.report_type) }} />
            {r.report_type ? REPORT_TYPE_LABEL[r.report_type] : '—'}
          </span>
        </td>
        <td data-label="Summary" className="work-dates-summary" data-testid="summary-cell">
          {r.summary ? <span title={r.summary}>{r.summary}</span> : <span className="muted">—</span>}
        </td>
        <td data-label="Downtime" data-testid="downtime-cell">{r.status === 'finalized' ? (r.downtime_working_days ?? '') : ''}</td>
        <td data-label="Lab manager">{r.technician_name ?? '—'}</td>
        <td data-label="Status">
          {STATUS_LABEL[r.status]}
          {pill && (
            <span className="status-pill photo-count-pill" data-testid="photo-count-pill">
              {pill}
            </span>
          )}
        </td>
      </tr>
    );
  };

  const table = (
    <div className="trend-table-wrap" tabIndex={0} role="region" aria-label="Work dates, as a table">
      <table className="trend-table work-dates-table">
        <thead>
          <tr>
            <th>Date</th>
            <th>Type</th>
            <th>Summary</th>
            <th>Downtime (working days)</th>
            <th>Lab manager</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {dated.map(row)}
          {undatedRows.map(row)}
        </tbody>
      </table>
    </div>
  );
  const undatedNote = undated > 0 && (
    <div className="stat-label" data-testid="work-dates-undated-note">
      {undated} report{undated === 1 ? ' has' : 's have'} no work date: listed at the end of the table, not on the timeline.
    </div>
  );

  if (!hasData) {
    return (
      <div className="trend-chart-card" ref={cardRef}>
        <div className="empty-hint">No report has a work date yet, so there is no timeline.</div>
        {table}
        {undatedNote}
      </div>
    );
  }

  const plotW = width - MARGIN.left - MARGIN.right;
  const xAt = (day: number) => MARGIN.left + ((day - from) / span) * plotW;


  // Only the markers that touch the window are drawn.
  const visible = dated
    .filter((r) => endDay(r) >= from - 0.5 && startDay(r) <= to + 0.5)
    .sort((a, b) => startDay(a) - startDay(b));
  const selected = visible.find((r) => r.id === selectedId) ?? null;

  // Where each marker sits, clipped to the plot. A bar is never narrower than a dot.
  const extentOf = (r: Dated) => {
    if (!hasDowntimeBar(r)) {
      const cx = xAt(endDay(r));
      return { x: cx - dotR, width: dotR * 2, bar: false };
    }
    const x0 = Math.max(MARGIN.left, xAt(startDay(r)));
    const x1 = Math.min(width - MARGIN.right, xAt(endDay(r)) + dotR);
    return { ...barExtent(x0, x1, dotR * 2), bar: true };
  };

  // Markers that would touch (the same day, or days close together at this width) stack upwards
  // instead of covering each other: each goes in the lowest row whose last marker ends far enough left.
  const rowOf = new Map<string, number>();
  const lastEndInRow: number[] = [];
  for (const r of visible) {
    const { x, width: w } = extentOf(r);
    let row = lastEndInRow.findIndex((lastEnd) => x - lastEnd >= 3);
    if (row < 0) row = lastEndInRow.length;
    lastEndInRow[row] = x + w;
    rowOf.set(r.id, row);
  }
  const rows = Math.max(1, lastEndInRow.length);
  const axisY = MARGIN.top + (rows - 1) * rowH + AXIS_GAP;
  const height = axisY + 30;

  // Regular ticks on round dates (years, months, weeks or days, by how far in the window is).
  const ticks = axisTicks(from, to, Math.max(2, Math.floor(plotW / TICK_LABEL_W)));

  const onPointerDown = (e: PointerEvent<SVGSVGElement>) => {
    if (!zoomed) return;
    drag.current = { x: e.clientX, from, moved: false };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };
  const onPointerMove = (e: PointerEvent<SVGSVGElement>) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.x;
    if (Math.abs(dx) > 4) d.moved = true;
    if (!d.moved) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const daysPerPx = span / ((plotW / width) * (rect.width || width));
    const nextFrom = Math.min(Math.max(fullFrom, d.from - dx * daysPerPx), fullTo - span);
    setView({ from: nextFrom, to: nextFrom + span });
  };
  const onPointerUp = () => {
    justDragged.current = !!drag.current?.moved;
    drag.current = null;
    if (justDragged.current) setTimeout(() => (justDragged.current = false), 0);
  };
  const toggle = (id: string) => {
    if (justDragged.current) return;
    setSelectedId((cur) => (cur === id ? null : id));
  };
  const onDotKey = (e: KeyboardEvent<SVGElement>, id: string) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      toggle(id);
    }
  };

  const labelOf = (r: Dated) =>
    [
      formatDate(r.report_date),
      r.report_type ? REPORT_TYPE_LABEL[r.report_type] : null,
      r.technician_name,
      hasDowntimeBar(r) ? `down ${formatWorkingDays(r.downtime_working_days)} from ${formatDate(r.fault_noticed_date)}` : null,
    ]
      .filter(Boolean)
      .join(' · ');

  return (
    <div className="trend-chart-card" ref={cardRef}>
      <div className="trend-chart-head">
        {/* The legend is for the timeline; the table below carries each type's color beside its name too. */}
        <div className="legend-row">
          {typesPresent.map((k) => (
            <span className="legend-item" key={k}>
              <span className="legend-key" style={{ background: colorOf(k) }} />
              {REPORT_TYPE_LABEL[k as keyof typeof REPORT_TYPE_LABEL]}
            </span>
          ))}
          {hasBars && <span className="legend-item muted">Bar: fault noticed to service</span>}
        </div>
      </div>
      <div className="timeline-zoom" role="group" aria-label="Zoom the timeline">
        <button type="button" className="btn small" aria-label="Zoom in" disabled={!canZoomIn} onClick={() => zoomTo(0.5)}>
          +
        </button>
        <button type="button" className="btn small" aria-label="Zoom out" disabled={!zoomed} onClick={() => zoomTo(2)}>
          −
        </button>
        <button type="button" className="btn small" disabled={!zoomed} onClick={() => setView(null)}>
          Reset
        </button>
        {zoomed && <span className="muted">Drag the timeline to move</span>}
      </div>

      <div className="trend-chart-wrap timeline-wrap">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          role="group"
          aria-label={`Work dates: ${dated.length} report${dated.length === 1 ? '' : 's'}, ${formatDate(dated[0].report_date)} to ${formatDate(dated[dated.length - 1].report_date)}`}
          className={`timeline-svg${zoomed ? ' timeline-pannable' : ''}`}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
          onClick={(e) => e.target === e.currentTarget && setSelectedId(null)}
        >
          <line x1={MARGIN.left} x2={width - MARGIN.right} y1={axisY} y2={axisY} className="trend-grid" />
          {ticks.map((t) => (
            <g key={t.day}>
              <line x1={xAt(t.day)} x2={xAt(t.day)} y1={axisY} y2={axisY + 5} className="trend-grid" />
              <text x={xAt(t.day)} y={axisY + 20} textAnchor="middle" className="trend-tick-label" data-testid="timeline-tick">
                {t.label}
              </text>
            </g>
          ))}
          {visible.map((r) => {
            const e = extentOf(r);
            const cy = axisY - 14 - (rowOf.get(r.id) ?? 0) * rowH;
            const isSel = r.id === selectedId;
            const common = {
              'data-testid': e.bar ? 'timeline-bar' : 'timeline-dot',
              fill: colorOf(r.report_type),
              tabIndex: 0,
              role: 'button',
              'aria-label': labelOf(r),
              'aria-expanded': isSel,
              onClick: () => toggle(r.id),
              onKeyDown: (ev: KeyboardEvent<SVGElement>) => onDotKey(ev, r.id),
            };
            return (
              <g key={r.id} onPointerDown={(ev) => ev.stopPropagation()}>
                {e.bar ? (
                  <>
                    <rect x={e.x - 4} y={cy - Math.max(dotR + 6, 12)} width={e.width + 8} height={Math.max(dotR + 6, 12) * 2} fill="transparent" className="timeline-hit" onClick={() => toggle(r.id)} />
                    <rect
                      {...common}
                      className={`timeline-bar${isSel ? ' timeline-dot-selected' : ''}`}
                      x={e.x}
                      y={cy - dotR}
                      width={e.width}
                      height={dotR * 2}
                      rx={dotR}
                    >
                      <title>{labelOf(r)}</title>
                    </rect>
                  </>
                ) : (
                  <>
                    {/* A larger invisible target, so a dot is easy to hit with a finger. */}
                    <circle cx={e.x + dotR} cy={cy} r={Math.max(dotR + 6, 12)} fill="transparent" className="timeline-hit" onClick={() => toggle(r.id)} />
                    <circle {...common} className={`timeline-dot${isSel ? ' timeline-dot-selected' : ''}`} cx={e.x + dotR} cy={cy} r={dotR}>
                      <title>{labelOf(r)}</title>
                    </circle>
                  </>
                )}
              </g>
            );
          })}
        </svg>
        {selected && (
          <div
            className="timeline-card"
            data-testid="timeline-card"
            role="dialog"
            aria-label="Report"
            style={{ left: `${Math.min(85, Math.max(15, (xAt(dayNumber(selected.report_date)) / width) * 100))}%` }}
          >
            <div className="timeline-card-date">{formatDate(selected.report_date)}</div>
            <div className="timeline-card-type">
              <span className="timeline-chip" style={{ background: colorOf(selected.report_type) }} />
              {selected.report_type ? REPORT_TYPE_LABEL[selected.report_type] : 'Report'}
            </div>
            {selected.technician_name && <div className="stat-label">{selected.technician_name}</div>}
            {hasDowntimeBar(selected) && (
              <div className="stat-label">
                Down {formatWorkingDays(selected.downtime_working_days)}, from {formatDate(selected.fault_noticed_date)}
              </div>
            )}
            <div className="timeline-card-actions">
              <a className="btn small primary" data-testid="timeline-open" href={`#/reports/${selected.id}`}>
                Open
              </a>
              <button type="button" className="btn small" onClick={() => setSelectedId(null)}>
                Close
              </button>
            </div>
          </div>
        )}
      </div>

      {table}
      {undatedNote}
    </div>
  );
}
