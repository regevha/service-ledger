import { useRef, useState } from 'react';
import type { ModelReliability } from '../api';
import { useElementWidth } from '../hooks/useElementWidth';
import { MAX_DOWNTIME_MONTHS, capDowntimeMonths, formatMonth } from '../downtime';
import { TrendViewSwitch } from './InstrumentTrendChart';
import { reportTypeColor } from '../reportTypeColor';

const MARGIN = { left: 36, right: 12, top: 12, bottom: 30 };
const CHART_H = 200;
const MIN_W = 300;
const LABEL_W = 70;

/** A round top for the y axis and its ticks (0 to the top, in steps of 1, 2, 5 or 10 times a power of ten). */
function niceTicks(max: number): number[] {
  const rough = Math.max(max, 1) / 4;
  const pow = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((m) => m * pow).find((s) => s >= rough) ?? pow * 10;
  const out: number[] = [];
  for (let v = 0; v <= max + step * 0.999; v += step) {
    out.push(Math.round(v * 100) / 100);
    if (v >= max) break;
  }
  return out;
}

/**
 * Downtime of a model, all its instruments together: working days per month. It says how many of the
 * repairs it could count, so repairs without a fault date are visible as missing, never as zero.
 * Opens as a table, with the bar chart one click away.
 */
export function ModelDowntime({ data }: { data: Pick<ModelReliability, 'repair_count' | 'repairs_with_downtime' | 'downtime_months'> }) {
  const [showTable, setShowTable] = useState(true);
  const cardRef = useRef<HTMLDivElement>(null);
  const width = Math.max(MIN_W, useElementWidth(cardRef, 640));

  const { shown, cut } = capDowntimeMonths(data.downtime_months);
  const counted = `From ${data.repairs_with_downtime} of ${data.repair_count} repair${data.repair_count === 1 ? '' : 's'}.`;

  if (shown.length === 0) {
    return (
      <div id="model-downtime">
        <div className="section-title">Downtime</div>
        <p className="muted" data-testid="downtime-counted">{counted}</p>
        <div className="empty-hint">
          No downtime entered yet. The lab manager enters the fault date on repair reports at review.
        </div>
      </div>
    );
  }

  const max = Math.max(...shown.map((m) => m.working_days));
  const ticks = niceTicks(max);
  const top = ticks[ticks.length - 1] || 1;
  const plotW = width - MARGIN.left - MARGIN.right;
  const plotH = CHART_H - MARGIN.top - MARGIN.bottom;
  const slot = plotW / shown.length;
  const barW = Math.max(1, Math.min(28, slot * 0.7));
  const yAt = (v: number) => MARGIN.top + plotH - (v / top) * plotH;
  const labelEvery = Math.max(1, Math.ceil(LABEL_W / slot));
  const total = shown.reduce((sum, m) => sum + m.working_days, 0);

  return (
    <div id="model-downtime">
      <div className="section-title">Downtime</div>
      <p className="muted" data-testid="downtime-counted">
        {counted}
        {data.repairs_with_downtime < data.repair_count && ' The others have no fault date.'}
        {cut && ` Showing the last ${MAX_DOWNTIME_MONTHS / 12} years.`}
      </p>
      <div className="trend-chart-card" ref={cardRef}>
        <div className="trend-chart-head">
          <div className="legend-row">
            {!showTable && (
              <span className="legend-item">
                <span className="legend-swatch" style={{ background: reportTypeColor('repair') }} />
                Working days down, per month
              </span>
            )}
          </div>
          <TrendViewSwitch showTable={showTable} onChange={setShowTable} pictureLabel="Chart" label="Show downtime as" />
        </div>

        {!showTable && (
          <div className="trend-chart-wrap">
            <svg
              viewBox={`0 0 ${width} ${CHART_H}`}
              role="img"
              aria-label={`Downtime per month, ${formatMonth(shown[0].month)} to ${formatMonth(shown[shown.length - 1].month)}: ${total} working days in total`}
              data-testid="downtime-chart"
            >
              {ticks.map((t) => (
                <g key={t}>
                  <line x1={MARGIN.left} x2={width - MARGIN.right} y1={yAt(t)} y2={yAt(t)} className="trend-grid" />
                  <text x={MARGIN.left - 6} y={yAt(t) + 4} textAnchor="end" className="trend-tick-label">
                    {t}
                  </text>
                </g>
              ))}
              {shown.map((m, i) => {
                const cx = MARGIN.left + slot * i + slot / 2;
                return (
                  <g key={m.month}>
                    {m.working_days > 0 && (
                      <rect
                        data-testid="downtime-bar"
                        x={cx - barW / 2}
                        y={yAt(m.working_days)}
                        width={barW}
                        height={yAt(0) - yAt(m.working_days)}
                        fill={reportTypeColor('repair')}
                      >
                        <title>{`${formatMonth(m.month)}: ${m.working_days} working days`}</title>
                      </rect>
                    )}
                    {i % labelEvery === 0 && (
                      <text x={cx} y={CHART_H - 10} textAnchor="middle" className="trend-tick-label">
                        {formatMonth(m.month)}
                      </text>
                    )}
                  </g>
                );
              })}
            </svg>
          </div>
        )}

        {showTable && (
          <div className="trend-table-wrap model-downtime-table" tabIndex={0} role="region" aria-label="Downtime per month, as a table">
            <table className="trend-table work-dates-table">
              <thead>
                <tr>
                  <th>Month</th>
                  <th>Working days</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((m) => (
                  <tr key={m.month} data-testid="downtime-month-row">
                    <td>{formatMonth(m.month)}</td>
                    <td>{m.working_days}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
