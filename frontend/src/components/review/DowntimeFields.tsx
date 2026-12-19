import { DateInput } from '../DateInput';
import { formatDate } from '../../dates';
import { formatWorkingDays, type DowntimeEntry, type Half } from '../../downtime';

/**
 * Repair reports only: when the fault was first noticed and which half of the service day the
 * service ended in. Optional, never flagged. The number of working days comes from the server, so
 * it shows once the values are saved.
 */
export function DowntimeFields({
  value,
  onChange,
  days,
  saved,
  readOnly,
  serviceDate = null,
}: {
  value: DowntimeEntry;
  onChange: (value: DowntimeEntry) => void;
  /** Working days from the server; null when unknown (not zero). */
  days: number | null;
  /** False while the form holds values the server has not seen, so the number may be out of date. */
  saved: boolean;
  readOnly: boolean;
  /** The report's service date, shown as the day the service ended (it is set in the Service date field above). */
  serviceDate?: string | null;
}) {
  const hasFault = !!value.faultDate;
  const halfOptions = (
    <>
      <option value="am">Morning</option>
      <option value="pm">Afternoon</option>
    </>
  );
  return (
    <div className="field ok downtime-field" data-field="downtime" role="group" aria-labelledby="review-downtime-label">
      <div className="field-top">
        <span className="field-label" id="review-downtime-label">
          Downtime
        </span>
      </div>
      <div className="downtime-row">
        <div className="downtime-part">
          <label className="downtime-sub" htmlFor="review-fault-date">
            Fault first noticed on
          </label>
          <div className="downtime-inputs">
            <DateInput
              id="review-fault-date"
              value={value.faultDate ?? ''}
              onChange={(v) => onChange({ ...value, faultDate: v || null })}
            />
            <select
              aria-label="Fault noticed: morning or afternoon"
              value={value.faultHalf}
              disabled={readOnly || !hasFault}
              onChange={(e) => onChange({ ...value, faultHalf: e.target.value as Half })}
            >
              {halfOptions}
            </select>
          </div>
        </div>
        <div className="downtime-part">
          <label className="downtime-sub" htmlFor="review-service-end-half">
            Service ended
          </label>
          <div className="downtime-inputs">
            <span data-testid="downtime-end-date" title="The service date, set above">
              {formatDate(serviceDate)}
            </span>
            <select
              id="review-service-end-half"
              value={value.endHalf}
              disabled={readOnly || !hasFault}
              onChange={(e) => onChange({ ...value, endHalf: e.target.value as Half })}
            >
              {halfOptions}
            </select>
          </div>
        </div>
      </div>
      <div className="field-note" data-testid="downtime-result" aria-live="polite">
        {days !== null && saved
          ? `Downtime: ${formatWorkingDays(days)}`
          : hasFault && !saved
            ? 'The downtime is worked out when you save.'
            : 'Optional. Downtime counts to the service date; it stays unknown until that date is set.'}
      </div>
    </div>
  );
}
