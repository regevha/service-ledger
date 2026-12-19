import { formatDateTime } from '../../dates';
import type { Report } from '../../api/types';
import './emailIntake.css';

export function ReceivedTime({ value }: { value: string }) {
  return <time dateTime={value}>{formatDateTime(value)}</time>;
}
/**
 * A file name that mixes Hebrew and English. The name part follows its own direction (`bdi`), and
 * the extension is pinned left-to-right after it, so ".pdf" stays at the end instead of jumping to
 * the front when the name starts in Hebrew.
 */
export function FileName({ name }: { name: string }) {
  const ext = /\.[A-Za-z0-9]{1,8}$/.exec(name);
  const dot = ext ? ext.index : -1;
  const hasExt = dot > 0;
  return <span dir="ltr" className="file-name">
    <bdi>{hasExt ? name.slice(0, dot) : name}</bdi>{hasExt && <span dir="ltr">{name.slice(dot)}</span>}
  </span>;
}

export function SourceLine({ report }: { report: Report }) {
  const source = report.source;
  return <p className="source-line" data-testid="source-line">
    {source?.channel === 'email' ? <>Received by email{source.sender_label ? ` · ${source.sender_label}` : ''} · <ReceivedTime value={source.received_at} />
      {source.sender_address && <span className="ei-sub ei-addr">Sent from {source.sender_address}</span>}
      {source.original_filename && <span className="ei-sub ei-addr">Email attachment <FileName name={source.original_filename} /></span>}</>
      : <>Uploaded in the app · <ReceivedTime value={report.created_at} /></>}
  </p>;
}
