import { useRef, useState } from 'react';
import { formatDayFirst, isIsoDay, parseDayFirst } from '../isoDay';

/**
 * An ISO-valued date field with an optional day-first display. The text can be typed or pasted,
 * and the calendar button opens the native picker. A partial or impossible date stays in the
 * local draft until it is corrected or the user leaves the box.
 */
export function DateInput({
  value,
  onChange,
  id,
  ariaLabel,
  className,
  dayFirst = false,
}: {
  value: string;
  onChange: (value: string) => void;
  id?: string;
  ariaLabel?: string;
  className?: string;
  dayFirst?: boolean;
}) {
  // What is being typed; follows `value` whenever the outside changes it.
  const display = dayFirst ? formatDayFirst(value) : value;
  const [draft, setDraft] = useState(display);
  const [seen, setSeen] = useState(display);
  if (display !== seen) {
    setSeen(display);
    setDraft(display);
  }
  const picker = useRef<HTMLInputElement>(null);
  const parse = dayFirst ? parseDayFirst : (text: string) => isIsoDay(text) ? text : null;
  const invalid = draft !== '' && parse(draft) === null;

  function type(text: string) {
    const iso = parse(text);
    setDraft(dayFirst && iso !== null ? formatDayFirst(iso) : text);
    if (text === '' || iso !== null) onChange(iso ?? '');
  }

  function openPicker() {
    const el = picker.current;
    if (!el) return;
    try {
      el.showPicker();
    } catch {
      el.focus();
    }
  }

  return (
    <span className={`date-input ${className ?? ''}`}>
      <input
        id={id}
        type="text"
        inputMode={dayFirst ? 'text' : 'numeric'}
        placeholder={dayFirst ? 'DD/MM/YYYY' : 'YYYY-MM-DD'}
        maxLength={10}
        aria-label={ariaLabel}
        aria-invalid={invalid || undefined}
        value={draft}
        onChange={(e) => type(e.target.value.trim())}
        onBlur={() => {
          // Leaving a half-typed date puts back the last good one rather than leaving text that was never used.
          if (invalid) setDraft(display);
        }}
      />
      <button type="button" className="date-input-pick" aria-label="Open calendar" onClick={openPicker}>
        <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
          <rect x="2" y="3" width="12" height="11" rx="2" fill="none" stroke="currentColor" strokeWidth="1.4" />
          <path d="M2 6.5h12M5.5 1.8v2.6M10.5 1.8v2.6" stroke="currentColor" strokeWidth="1.4" fill="none" strokeLinecap="round" />
        </svg>
      </button>
      <input
        ref={picker}
        type="date"
        className="date-input-native"
        aria-label="Calendar"
        tabIndex={-1}
        aria-hidden="true"
        value={isIsoDay(value) ? value : ''}
        onChange={(e) => {
          if (e.target.value) type(e.target.value);
        }}
      />
    </span>
  );
}
