import { createContext, useContext, useEffect, useLayoutEffect, useRef } from 'react';
import type { ItemSchemaColumn, TemplateField } from '../api';
import { fieldLabel } from '../fieldLabels';
import { DateInput } from './DateInput';

/**
 * Renders one editable control per template field type (SL-ARCH-001 §5's
 * field_schema types) and reports value changes back up as plain JS values
 * matching what PATCH /reports/{id}/fields expects in extracted_fields.
 *
 * This is deliberately generic rather than one component per template
 * (repair vs. preventive_maintenance): the whole point of
 * JSONB templates (§5) is that the field set varies by report type, so the
 * review screen has to render from field_schema rather than hardcode a
 * layout per type.
 */

type LeafType = 'text' | 'number' | 'boolean' | 'date';

/**
 * A text box. In a finalized report (read-only) it grows to show all of its text, so a long
 * narrative can be read without pressing Edit; while editing it keeps its normal size.
 */
/** True inside a finalized report that is not being edited: empty values then read as a dash, not a blank box. */
export const ReadOnlyContext = createContext(false);

/** The name of the field being edited: the accessible name of its box(es), so a screen reader hears which field it is on. */
export const FieldLabelContext = createContext<string | undefined>(undefined);

function fitToText(el: HTMLTextAreaElement) {
  if (el.closest('.read-only')) {
    el.style.height = 'auto';
    // scrollHeight leaves out the border; with box-sizing: border-box the height must include it.
    el.style.height = `${el.scrollHeight + (el.offsetHeight - el.clientHeight)}px`;
  } else {
    el.style.height = '';
  }
}

function AutoGrowTextarea({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const readOnly = useContext(ReadOnlyContext);
  const label = useContext(FieldLabelContext);
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    if (ref.current) fitToText(ref.current);
  });
  // The text can re-wrap without a re-render: when the web font finishes loading, or when the
  // box's width changes (a scrollbar appearing, the phone turning). Fit again then, or the
  // last lines are cut off.
  useEffect(() => {
    const el = ref.current;
    if (!el || !readOnly) return;
    let cancelled = false;
    let lastWidth = el.clientWidth;
    const observer = new ResizeObserver(() => {
      // Only a width change re-wraps the text; our own height change must not loop back here.
      if (el.clientWidth === lastWidth) return;
      lastWidth = el.clientWidth;
      fitToText(el);
    });
    observer.observe(el);
    void document.fonts?.ready.then(() => {
      if (!cancelled) fitToText(el);
    });
    return () => {
      cancelled = true;
      observer.disconnect();
    };
  }, [readOnly]);
  return <textarea ref={ref} aria-label={label} value={value} placeholder={readOnly ? '—' : undefined} onChange={(e) => onChange(e.target.value)} />;
}

function NumberInput({ value, onChange, label }: { value: unknown; onChange: (v: unknown) => void; label?: string }) {
  const readOnly = useContext(ReadOnlyContext);
  const outer = useContext(FieldLabelContext);
  return (
    <input
      type="number"
      aria-label={label ?? outer}
      placeholder={readOnly ? '—' : undefined}
      value={typeof value === 'number' ? value : ''}
      onChange={(e) => onChange(e.target.value === '' ? null : Number(e.target.value))}
    />
  );
}

function LeafInput({ value, type, onChange, label }: { value: unknown; type: string; onChange: (v: unknown) => void; label?: string }) {
  const outer = useContext(FieldLabelContext);
  const name = label ?? outer;
  if (type === 'boolean') {
    // A yes/no that was never read (null or missing) shows "Not stated", not "No": the two mean different
    // things on a service report. It stays null until a choice is made, and picking "Not stated" again clears it.
    const current = value === true ? 'true' : value === false ? 'false' : '';
    return (
      <select aria-label={name} value={current} onChange={(e) => onChange(e.target.value === '' ? null : e.target.value === 'true')}>
        <option value="">Not stated</option>
        <option value="true">Yes</option>
        <option value="false">No</option>
      </select>
    );
  }
  if (type === 'number') {
    return <NumberInput value={value} onChange={onChange} label={name} />;
  }
  if (type === 'date') {
    return <DateInput value={typeof value === 'string' ? value : ''} onChange={onChange} ariaLabel={name} />;
  }
  // Part names, part numbers and lot numbers: the phone keyboard must not capitalise or "correct" them.
  return (
    <input
      type="text"
      aria-label={name}
      autoCapitalize="off"
      autoCorrect="off"
      spellCheck={false}
      value={typeof value === 'string' ? value : ''}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

// Exported for reuse by TemplateManager.tsx's structured field-schema editor
// (an enum/enum[] field's `options` list is built with the exact same
// type-a-value-press-Enter tag UI as an enum[] field's own runtime value).
export function EnumArrayInput({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const label = useContext(FieldLabelContext);
  const items = Array.isArray(value) ? value : [];
  return (
    <div className="tag-input">
      <div className="tag-list">
        {items.map((tag, i) => (
          <span className="tag-chip" key={i}>
            {tag}
            <button type="button" aria-label={`Remove ${tag}`} onClick={() => onChange(items.filter((_, j) => j !== i))}>
              ×
            </button>
          </span>
        ))}
      </div>
      <input
        type="text"
        aria-label={label ? `${label}: add a value` : 'Add a value'}
        placeholder="Type a value, press Enter"
        onKeyDown={(e) => {
          if (e.key !== 'Enter') return;
          e.preventDefault();
          const v = e.currentTarget.value.trim();
          if (v && !items.includes(v)) onChange([...items, v]);
          e.currentTarget.value = '';
        }}
      />
    </div>
  );
}

// A new row's starting value per leaf type — matching what each type's own
// "nothing entered yet" value actually is elsewhere in this file, not just
// an empty string for every column regardless of type. Untouched, a number
// column used to sit at '' (a string) rather than null: leafInput's number
// branch only ever emits null for "no value" (see its onChange above), so a
// row left with its quantity blank silently wrote a string into a field
// PATCH /reports/{id}/fields — and any backend/analytics code reading it —
// expects to be a number or null.
function blankLeafValue(type: LeafType): unknown {
  if (type === 'number') return null;
  // A new row's yes/no starts as "Not stated" (null), the same as a yes/no field nothing was read into.
  if (type === 'boolean') return null;
  return '';
}

function ObjectArrayInput({
  value,
  itemSchema,
  onChange,
}: {
  value: Record<string, unknown>[];
  // A list, not a dict — see ItemSchemaColumn (api.ts) for why: this is
  // exactly the column order rendered below, and Postgres's JSONB storage
  // only preserves a JSON array's element order, not an object's key order.
  itemSchema: ItemSchemaColumn[];
  onChange: (v: Record<string, unknown>[]) => void;
}) {
  const rows = Array.isArray(value) ? value : [];
  const columns = Array.isArray(itemSchema) ? itemSchema : [];

  function updateRow(i: number, key: string, v: unknown) {
    const next = rows.map((row, j) => (i === j ? { ...row, [key]: v } : row));
    onChange(next);
  }
  function removeRow(i: number) {
    onChange(rows.filter((_, j) => j !== i));
  }
  function addRow() {
    const blank = Object.fromEntries(columns.map((c) => [c.name, blankLeafValue(c.type as LeafType)]));
    onChange([...rows, blank]);
  }

  // Explicit column count + minmax(0, 1fr) rather than the CSS's own
  // repeat(auto-fit, minmax(90px, 1fr)): auto-fit sizes tracks from the
  // container width alone, and a track's automatic minimum still defaults
  // to its content's width unless overridden — so a long extracted value
  // (a real part description, or here the stub's placeholder file path)
  // was forcing each column onto its own line instead of lining up beside
  // its header. minmax(0, ...) lets the track shrink below its content's
  // natural width, and the input/textarea inside truncates or wraps in its
  // own column instead of blowing out the whole row.
  // (The count goes through a CSS variable rather than an inline grid-template-columns, so the
  // phone layout in App.css can restack each row into a labelled card.)
  const rowGridStyle = { ['--cols' as string]: columns.length } as React.CSSProperties;

  return (
    <div className="object-array">
      {rows.length > 0 && (
        <div className="object-array-table">
          <div className="object-array-row object-array-head" style={rowGridStyle}>
            {columns.map((c) => (
              <span key={c.name}>{fieldLabel(c.name)}</span>
            ))}
            <span />
          </div>
          {rows.map((row, i) => (
            <div className="object-array-row" key={i} style={rowGridStyle}>
              {columns.map((c) => (
                <span key={c.name} data-label={fieldLabel(c.name)}>
                  <LeafInput value={row[c.name]} type={c.type} onChange={(v) => updateRow(i, c.name, v)} label={`${fieldLabel(c.name)}, row ${i + 1}`} />
                </span>
              ))}
              <button type="button" className="row-remove icon" onClick={() => removeRow(i)} aria-label="Remove row" title="Remove row">
                ×
              </button>
            </div>
          ))}
        </div>
      )}
      <button type="button" className="btn small" onClick={addRow}>
        + Add row
      </button>
    </div>
  );
}

type NumberMap = Record<string, number | null>;

function NumberMapInput({ value, onChange }: { value: NumberMap; onChange: (v: NumberMap) => void }) {
  const readOnly = useContext(ReadOnlyContext);
  const entries = Object.entries(value && typeof value === 'object' ? value : {});
  // A cleared box is "no value" (null), not 0: a 0 would read as a real measurement.
  function updateKey(key: string, v: string) {
    onChange({ ...value, [key]: v === '' ? null : Number(v) });
  }
  function removeKey(key: string) {
    const next = { ...value };
    delete next[key];
    onChange(next);
  }
  function addKey() {
    let n = 1;
    while (`item_${n}` in value) n += 1;
    onChange({ ...value, [`item_${n}`]: 0 });
  }
  return (
    <div className="number-map">
      {entries.length === 0 && <div className="empty-hint">No per-detector/laser values yet.</div>}
      {entries.map(([key, v]) => (
        <div className="number-map-row" key={key}>
          <span className="number-map-key">{key}</span>
          <input
            type="number"
            value={typeof v === 'number' ? v : ''}
            aria-label={key}
            placeholder={readOnly ? '—' : undefined}
            onChange={(e) => updateKey(key, e.target.value)}
          />
          <button type="button" className="row-remove icon" onClick={() => removeKey(key)} aria-label={`Remove ${key}`} title={`Remove ${key}`}>
            ×
          </button>
        </div>
      ))}
      <button type="button" className="btn small" onClick={addKey}>
        + Add
      </button>
    </div>
  );
}

function TextInput({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const readOnly = useContext(ReadOnlyContext);
  const label = useContext(FieldLabelContext);
  return <input type="text" aria-label={label} value={value} placeholder={readOnly ? '—' : undefined} onChange={(e) => onChange(e.target.value)} />;
}

export function FieldControl({
  field,
  value,
  onChange,
}: {
  field: TemplateField;
  value: unknown;
  onChange: (v: unknown) => void;
}) {
  const label = useContext(FieldLabelContext);
  switch (field.type) {
    case 'boolean':
    case 'number':
    case 'date':
      return <LeafInput value={value} type={field.type} onChange={onChange} />;
    case 'text':
      return <AutoGrowTextarea value={typeof value === 'string' ? value : ''} onChange={onChange} />;
    case 'enum':
      return (
        <select aria-label={label} value={typeof value === 'string' ? value : ''} onChange={(e) => onChange(e.target.value)}>
          <option value="" disabled>
            Choose…
          </option>
          {(field.options ?? []).map((opt) => (
            <option key={opt} value={opt}>
              {opt}
            </option>
          ))}
        </select>
      );
    case 'enum[]':
      return <EnumArrayInput value={(value as string[]) ?? []} onChange={onChange} />;
    case 'object[]':
      return (
        <ObjectArrayInput
          value={(value as Record<string, unknown>[]) ?? []}
          itemSchema={field.item_schema ?? []}
          onChange={onChange}
        />
      );
    case 'number[detector]':
    case 'number[laser]':
      return <NumberMapInput value={(value as NumberMap) ?? {}} onChange={onChange} />;
    default:
      return <TextInput value={typeof value === 'string' ? value : ''} onChange={onChange} />;
  }
}
