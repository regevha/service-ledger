import type { Report } from '../../api';
import { ReportCompletion } from '../ReportCompletion';

export function DoneScreen({
  report,
  instrumentLabel,
  typeLabel,
  onReset,
  onOpenReport,
  onViewInstrument,
}: {
  report: Report;
  instrumentLabel?: string;
  typeLabel?: string;
  onReset: () => void;
  onOpenReport?: (reportId: string) => void;
  onViewInstrument?: (instrumentId: string) => void;
}) {
  return (
    <ReportCompletion
      report={report}
      instrumentLabel={instrumentLabel}
      typeLabel={typeLabel}
      onViewReport={onOpenReport && (() => onOpenReport(report.id))}
      onViewInstrument={onViewInstrument}
      onUploadMore={onReset}
      fromIntake
    />
  );
}
