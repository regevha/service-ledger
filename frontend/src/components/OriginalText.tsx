import { useEffect, useMemo, useRef, useState } from 'react';
import { attachmentFileUrl } from '../api';
import './scanText.css';

export function OriginalText({ attachmentId, onExpand }: { attachmentId: string; onExpand?: () => void }) {
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState(false);
  const [retry, setRetry] = useState(0);
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const match = useRef<HTMLElement>(null);
  const matches = useMemo(() => {
    const term = query.trim();
    if (!text || !term) return [];
    const literal = term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    return Array.from(text.matchAll(new RegExp(literal, 'giu')));
  }, [query, text]);

  useEffect(() => {
    const controller = new AbortController();
    fetch(attachmentFileUrl(attachmentId, { inline: true }), { signal: controller.signal })
      .then(response => {
        if (!response.ok) throw new Error('Could not load original text');
        return response.text();
      })
      .then(value => { if (!controller.signal.aborted) setText(value); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [attachmentId, retry]);

  useEffect(() => { match.current?.scrollIntoView({ block: 'nearest' }); }, [active, matches]);

  function move(offset: number) {
    if (matches.length) setActive(index => (index + offset + matches.length) % matches.length);
  }

  if (error) return (
    <div role="alert" className="banner banner-warn">Could not load original text.
      <button type="button" className="btn" onClick={() => { setError(false); setRetry(n => n + 1); }}>Retry</button>
    </div>
  );
  if (text === null) return <div className="working-panel" role="status">Loading original text…</div>;
  const last = matches.at(-1);
  const end = last ? last.index + last[0].length : 0;

  return (
    <div className="scan-pages original-text">
      <div className="scan-text-controls">
        <input type="search" className="scan-text-query" aria-label="Search document text"
          placeholder="Find in document" dir="auto" value={query}
          onChange={event => { setQuery(event.target.value); setActive(0); }}
          onKeyDown={event => {
            if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
              event.preventDefault();
              move(event.shiftKey ? -1 : 1);
            } else if (event.key === 'Escape' && query) {
              event.preventDefault();
              event.stopPropagation();
              setQuery('');
              setActive(0);
            }
          }} />
        <button type="button" className="btn small" aria-label="Previous match"
          disabled={matches.length < 2} onClick={() => move(-1)}>↑</button>
        <button type="button" className="btn small" aria-label="Next match"
          disabled={matches.length < 2} onClick={() => move(1)}>↓</button>
        {onExpand && <button type="button" className="btn small" aria-label="Expand original scan" onClick={onExpand}>Full screen</button>}
        {query.trim() && <span className="scan-text-status" role="status">
          {matches.length ? `${active + 1} of ${matches.length} matches` : 'No matches'}
        </span>}
      </div>
      <pre className="scan-pane original-text-body" role="region" tabIndex={0} aria-label="Original document text" dir="auto">
        {matches.map((item, index) => {
          const prior = matches[index - 1];
          const start = prior ? prior.index + prior[0].length : 0;
          return <span key={item.index}>{text.slice(start, item.index)}
            <mark ref={index === active ? match : undefined} className={index === active ? 'active' : undefined}>{item[0]}</mark>
          </span>;
        })}
        {text.slice(end)}
      </pre>
    </div>
  );
}
