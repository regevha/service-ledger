import { useState, type ReactNode } from 'react';
import type { ReportCountByInstrument, ReportCountByModel } from '../api';
import { HorizontalBarChart } from './HorizontalBarChart';
import { TrendViewSwitch } from './InstrumentTrendChart';

/**
 * Number of reports per instrument and per instrument model, most reports first: a table, with the bar
 * chart one click away. Instruments and models with no matching report are listed with 0.
 */

const count = (n: number) => String(n);
const reportsText = (n: number) => `${n} report${n === 1 ? '' : 's'}`;
const unitsText = (n: number) => `${n} unit${n === 1 ? '' : 's'}`;
const total = (rows: { report_count: number }[]) => rows.reduce((sum, r) => sum + r.report_count, 0);

function TableOrChart({ label, unassigned, table, chart }: { label: string; unassigned: number; table: ReactNode; chart: ReactNode }) {
  const [showTable, setShowTable] = useState(true);
  return (
    <div className="count-view">
      {unassigned > 0 && (
        <p className="chart-note">
          {unassigned === 1 ? '1 report has no instrument and is' : `${unassigned} reports have no instrument and are`} not counted here.
        </p>
      )}
      <TrendViewSwitch showTable={showTable} onChange={setShowTable} pictureLabel="Chart" label={`Show ${label.toLowerCase()} as`} />
      {showTable ? (
        <div className="trend-table-wrap" tabIndex={0} role="region" aria-label={`${label}, as a table`}>
          {table}
        </div>
      ) : (
        chart
      )}
    </div>
  );
}

/**
 * `countLabel` is the count column's heading: "Finalized reports", or "Reports" with another status filter.
 * `matching` is how many reports passed the filters, including those with no instrument, which no row holds.
 */
export function ReportsPerInstrument({ rows, countLabel, matching }: { rows: ReportCountByInstrument[]; countLabel: string; matching: number }) {
  const sorted = [...rows].sort((a, b) => b.report_count - a.report_count || a.name.localeCompare(b.name));
  return (
    <TableOrChart
      label="Reports per instrument"
      unassigned={matching - total(sorted)}
      table={
        <table className="trend-table count-table" data-testid="reports-per-instrument-table">
          <caption className="sr-only">Reports per instrument, most first</caption>
          <thead>
            <tr>
              <th scope="col">Instrument</th>
              <th scope="col" className="count-wide">Model</th>
              <th scope="col" className="count-wide">Institution</th>
              <th scope="col" className="count-wide">Serial number</th>
              <th scope="col" className="count-num">{countLabel}</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((r) => (
              <tr key={r.instrument_id}>
                <th scope="row">
                  {r.name}
                  <span className="count-sub">{[r.model !== r.name ? r.model : '', r.institution, r.serial_number].filter(Boolean).join(' · ')}</span>
                </th>
                <td className="count-wide">{r.model}</td>
                <td className="count-wide">{r.institution || '—'}</td>
                <td className="count-wide">{r.serial_number}</td>
                <td className="count-num">{r.report_count}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row">Total</th>
              <td className="count-wide" />
              <td className="count-wide" />
              <td className="count-wide" />
              <td className="count-num">{total(sorted)}</td>
            </tr>
          </tfoot>
        </table>
      }
      chart={
        <HorizontalBarChart
          testId="reports-per-instrument-chart"
          barClass="count-bar"
          format={count}
          ariaLabel="Reports per instrument"
          items={sorted.map((r) => ({
            key: r.instrument_id,
            label: r.name,
            sub: [r.model !== r.name ? r.model : '', r.institution, r.serial_number].filter(Boolean).join(' · '),
            value: r.report_count,
            title: `${r.name}${r.institution ? ` · ${r.institution}` : ''} · ${r.model} · ${r.serial_number}: ${reportsText(r.report_count)}`,
          }))}
        />
      }
    />
  );
}

export function ReportsPerModel({ rows, countLabel, matching }: { rows: ReportCountByModel[]; countLabel: string; matching: number }) {
  const sorted = [...rows].sort((a, b) => b.report_count - a.report_count || a.model.localeCompare(b.model));
  return (
    <TableOrChart
      label="Reports per instrument model"
      unassigned={matching - total(sorted)}
      table={
        <table className="trend-table count-table" data-testid="reports-per-model-table">
          <caption className="sr-only">Reports per instrument model, most first</caption>
          <thead>
            <tr>
              <th scope="col">Model</th>
              <th scope="col" className="count-num">Units</th>
              <th scope="col" className="count-num">{countLabel}</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((r) => (
              <tr key={r.model_id ?? r.model}>
                <th scope="row">{r.model}</th>
                <td className="count-num">{r.unit_count}</td>
                <td className="count-num">{r.report_count}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row">Total</th>
              <td className="count-num">{sorted.reduce((sum, r) => sum + r.unit_count, 0)}</td>
              <td className="count-num">{total(sorted)}</td>
            </tr>
          </tfoot>
        </table>
      }
      chart={
        <HorizontalBarChart
          testId="reports-per-model-chart"
          barClass="count-bar"
          format={count}
          ariaLabel="Reports per instrument model"
          items={sorted.map((r) => ({
            key: r.model_id ?? r.model,
            label: r.model,
            sub: unitsText(r.unit_count),
            value: r.report_count,
            title: `${r.model} (${unitsText(r.unit_count)}): ${reportsText(r.report_count)}`,
          }))}
        />
      }
    />
  );
}
