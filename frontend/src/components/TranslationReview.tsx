import { useEffect, useMemo, useState } from 'react';
import type { Translation } from '../api';
import { findDurations } from '../durations';
import { TranslationTablePreview } from './TranslationTablePreview';

/**
 * The corrected English that "Translate again" or "Include page N" replaced, per attachment, so the next
 * translation of the same document can offer Undo (SL-198). The review screen is unmounted while the new
 * translation is made, so this lives outside it. Memory only: never written to disk or browser storage.
 */
const replacedEdits = new Map<string, { text: string; pages: number[]; translationId: string }>();

/**
 * The review checkpoint for a translated document (docs: proposal-hebrew-
 * translation.md). The original sits beside the English text; nothing is
 * classified or extracted until a person accepts (or discards) it. The English
 * is shown here only — there is no way to download it.
 */

export function TranslationReview({
  translation,
  originalUrl,
  busy,
  onAccept,
  onDiscard,
  onTranslateAgain,
  reread = false,
  onCancel,
}: {
  translation: Translation;
  originalUrl: string;
  busy: boolean;
  /** `editedText` is undefined when the text was not changed. */
  onAccept: (editedText: string | undefined) => void;
  onDiscard: () => void;
  onTranslateAgain: (includePages: number[]) => void;
  /** A re-read of a saved report: the earlier translation stays in force until this one is accepted, and Translate again is not offered. */
  reread?: boolean;
  /** Re-read only: stop the re-read and go back to the report, dropping this translation. */
  onCancel?: () => void;
}) {
  const original = translation.model_text ?? '';
  const [text, setText] = useState(original);
  const edited = text !== original;
  // Corrections a new translation of this document replaced, offered back (SL-198). Undo swaps the two texts,
  // so nothing is lost either way: the person can go back to the new translation too.
  const [kept] = useState(() => {
    const k = replacedEdits.get(translation.attachment_id);
    // Only a new translation replaced them: the same one shown again (after a failed retry) keeps the entry.
    return k !== undefined && k.translationId !== translation.id && k.text !== original ? k : null;
  });
  const [other, setOther] = useState<string | null>(kept?.text ?? null);
  const [undone, setUndone] = useState(false);
  const pagesAdded = !!kept && translation.included_pages.some((p) => !kept.pages.includes(p));
  // Read once: a later translation keeps only what is replaced then.
  useEffect(() => {
    if (kept) replacedEdits.delete(translation.attachment_id);
  }, [kept, translation.attachment_id]);
  // A new translation replaces the text in the box: keep the person's corrections so Undo can bring them back.
  function translateAgain(includePages: number[]) {
    const corrected = edited ? text : undone ? null : other;
    if (corrected !== null) replacedEdits.set(translation.attachment_id, { text: corrected, pages: translation.included_pages, translationId: translation.id });
    onTranslateAgain(includePages);
  }
  function swapTexts() {
    if (other === null) return;
    setOther(text);
    setText(other);
    setUndone((u) => !u);
  }
  const missing = translation.identifier_check.missing ?? [];
  const checked = translation.identifier_check.checked ?? 0;
  const durations = useMemo(() => findDurations(text), [text]);
  const blank = text.trim() === '';

  return (
    <div className="section" id="translation-review">
      <div className="section-title">{reread ? 'Re-read: check the new English translation' : 'Check the English translation'}</div>
      <p className="hint-text">
        This document was in {translation.source_language === 'he' ? 'Hebrew' : 'another language'} (about{' '}
        {Math.round((translation.hebrew_share ?? 0) * 100)}% Hebrew letters). Read it against the original, fix anything wrong, then accept:{' '}
        {reread
          ? 'the fields are read again from the accepted English. Until you accept it, the earlier translation stays in use. The English is shown here only and is not saved as a file.'
          : 'the instrument, report type and fields are read from the accepted English. The English is shown here only and is not saved as a file.'}
      </p>

      {other !== null && (
        <div className="banner banner-info" role="status" data-testid="translation-replaced">
          <span id="translation-replaced-text">
            {undone
              ? 'Your corrected text is back.'
              : `Your corrections were replaced by the new translation.${pagesAdded ? ' Undo puts your corrected text back, without the pages you just included.' : ''}`}
          </span>{' '}
          <button className="btn small" disabled={busy} aria-describedby="translation-replaced-text" onClick={swapTexts}>
            {undone ? 'Use the new translation' : 'Undo'}
          </button>
        </div>
      )}

      {translation.ignored_pages.length > 0 && (
        <div className="banner banner-info" id="ignored-pages">
          <div>
            Left out of the translation (instrument QC printouts): page{translation.ignored_pages.length > 1 ? 's' : ''}{' '}
            {translation.ignored_pages.map((p) => p.page).join(', ')}. They stay in the original file.
          </div>
          {!reread && <div className="cta-row" style={{ marginTop: 8 }}>
            {translation.ignored_pages.map((p) => (
              <button
                key={p.page}
                className="btn small"
                disabled={busy}
                title={p.reason}
                onClick={() => translateAgain([...translation.included_pages, p.page])}
              >
                Include page {p.page}
              </button>
            ))}
          </div>}
        </div>
      )}

      {translation.included_pages.length > 0 && (
        <div className="banner banner-info" id="included-pages">
          Page{translation.included_pages.length > 1 ? 's' : ''} {translation.included_pages.join(', ')} included at your request.
        </div>
      )}

      {missing.length > 0 ? (
        <div className="banner banner-warn" id="identifier-check">
          These identifiers were expected but are not in the English text exactly as printed: <b>{missing.join(', ')}</b>. Check them against the
          original{checked > 0 ? ` (${checked} identifiers checked)` : ''}.
        </div>
      ) : (
        checked > 0 && (
          <div className="banner banner-info" id="identifier-check">
            All {checked} identifiers (serial, order and part numbers, dates) appear in the English exactly as listed.
          </div>
        )
      )}

      {translation.notes.length > 0 && (
        <ul className="hint-text" id="translation-notes">
          {translation.notes.map((n, i) => (
            <li key={i}>{n}</li>
          ))}
        </ul>
      )}

      <div className="translation-panes">
        <div className="translation-pane">
          <div className="clabel">Original</div>
          <iframe className="translation-original" src={originalUrl} title="Original document" />
        </div>
        <div className="translation-pane">
          <div className="clabel">English {edited && <span className="field-note">(edited)</span>}</div>
          <textarea
            className="translation-text"
            dir="ltr"
            value={text}
            onChange={(e) => setText(e.target.value)}
            aria-label="English translation"
          />
          <TranslationTablePreview text={text} />
        </div>
      </div>

      {durations.length > 0 && (
        <div className="field-note" id="translation-durations">
          Durations in the text: {durations.map((d) => `${d.printed} = ${d.hours} h`).join('; ')}. The reading uses decimal hours.
        </div>
      )}

      <div className="cta-row">
        <button
          className="btn"
          disabled={busy}
          onClick={onDiscard}
          title={reread ? 'Keep the earlier translation and read the document with it' : 'Go on with the original document, without a translation'}
        >
          {reread ? 'Discard and keep the earlier one' : 'Discard and use the original'}
        </button>
        {!reread && (
          <button className="btn" disabled={busy} onClick={() => translateAgain(translation.included_pages)}>
            Translate again
          </button>
        )}
        {reread && onCancel && (
          <button className="btn" disabled={busy} onClick={onCancel} data-testid="reread-cancel">
            Cancel re-read
          </button>
        )}
        <button className="btn primary" disabled={busy || blank} onClick={() => onAccept(edited ? text : undefined)}>
          {edited ? 'Accept my edits & continue →' : 'Accept & continue →'}
        </button>
      </div>
    </div>
  );
}
