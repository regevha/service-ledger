import { useEffect, useMemo, useRef, useState } from 'react';
import { getAttachmentPageWords, type PageWords } from '../api';
import { findScanMatches, normalizeScanText } from './scanText';

export function useScanText(attachmentId: string, pageCount: number | null, enabled: boolean) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const term = normalizeScanText(query);
  const [started, setStarted] = useState(false);
  const [retry, setRetry] = useState(0);
  const pageCache = useRef(new Map<number, PageWords>());
  const [result, setResult] = useState<{ attempt: number; pages: PageWords[]; incomplete: boolean }>();
  const [selected, setSelected] = useState(0);

  useEffect(() => {
    if (!enabled || !started || pageCount === null) return;
    const controller = new AbortController();
    const { signal } = controller;
    const cache = pageCache.current;
    // PDF rendering and text extraction share a backend lock. Search one page at a time.
    async function readPages(total: number) {
      let incomplete = false;
      for (let page = 1; page <= total && !signal.aborted; page++) {
        if (cache.has(page)) continue;
        try {
          const words = await getAttachmentPageWords(attachmentId, page);
          if (!signal.aborted) cache.set(page, words);
        } catch {
          incomplete = true;
        }
      }
      if (!signal.aborted) {
        setResult({
          attempt: retry,
          pages: [...cache.values()].sort((a, b) => a.page - b.page),
          incomplete,
        });
      }
    }
    void readPages(pageCount);
    return () => controller.abort();
  }, [attachmentId, enabled, pageCount, retry, started]);

  const matches = useMemo(() => open && result ? findScanMatches(result.pages, term) : [], [open, result, term]);
  const active = Math.min(selected, matches.length - 1);
  const loading = Boolean(term && result?.attempt !== retry);
  const incomplete = Boolean(term && result?.incomplete);
  let status = 'No matches found.';
  if (loading) status = 'Loading document text…';
  else if (matches.length) status = `${active + 1} of ${matches.length} matches${incomplete ? ' in loaded pages' : ''}`;
  else if (incomplete) status = 'Could not load all document text.';
  else if (!result?.pages.some(page => page.words.length)) status = 'This document has no searchable text.';
  return {
    open,
    setOpen,
    query,
    updateQuery(value: string) {
      setQuery(value);
      setSelected(0);
      if (normalizeScanText(value)) setStarted(true);
    },
    retry: () => setRetry(n => n + 1),
    loading,
    incomplete,
    status,
    hasQuery: Boolean(term),
    matches,
    active,
    move(direction: number) {
      if (matches.length) setSelected((active + direction + matches.length) % matches.length);
    },
  };
}
