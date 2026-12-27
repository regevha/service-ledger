import { Fragment, useEffect, useRef, useState } from 'react';
import { type FieldType, type TemplateField } from '../../api';
import { EnumArrayInput } from '../FieldEditor';
import { fieldLabel } from '../../fieldLabels';
import { FIELD_TYPE_OPTIONS, defaultFieldFor } from './fieldSchema';
import { ItemSchemaEditor } from './ItemSchemaEditor';

type RemovedField = { field: TemplateField; key: number; index: number; fieldsAfter: TemplateField[] };

export function FieldSchemaEditor({ fields, onChange }: { fields: TemplateField[]; onChange: (fields: TemplateField[]) => void }) {
  // TemplateField has no id of its own (api.ts) — key={i} used to key each
  // row on its *position*. moveField's array-swap changes which index each
  // field object lives at without ever unmounting anything, so on a reorder
  // React reused the row-i DOM node (now holding row-j's data) in place —
  // including any genuinely uncontrolled input inside it (an enum/enum[]
  // field's option-tag input in EnumArrayInput, see FieldEditor.tsx), whose
  // in-progress, uncommitted keystrokes then silently landed on whichever
  // field ended up in that same screen position instead of following the
  // row the user was actually typing into. fieldKeys is a locally-invented,
  // per-row identity — never sent to the backend (fieldToPayload only ever
  // reads name/type/unit/notes/options/item_schema/the review settings off a field) — kept in
  // lockstep with `fields` by this component's own add/remove/move handlers,
  // the only things that ever change its length or order.
  const [fieldKeys, setFieldKeys] = useState<number[]>(() => fields.map((_, i) => i));
  const nextFieldKey = useRef(fields.length);
  // The last removed field, so "Undo" can put it back (issue #558). Only the
  // last removal is kept. `fieldsAfter` is the list this editor handed to
  // onChange; when the `fields` prop is anything else, the list was changed
  // from outside (or the change was not taken) and the notice is dropped.
  const [removed, setRemoved] = useState<RemovedField | null>(null);
  if (removed && removed.fieldsAfter !== fields) setRemoved(null);
  // The Remove button goes with its field, so focus moves to Undo instead of
  // falling back to the page.
  const undoButton = useRef<HTMLButtonElement>(null);
  const focusUndo = useRef(false);
  // After Undo the Undo button goes too, so focus moves to the restored field.
  const editorRoot = useRef<HTMLDivElement>(null);
  const focusRestored = useRef<number | null>(null);
  useEffect(() => {
    if (focusUndo.current && undoButton.current) {
      undoButton.current.focus();
      focusUndo.current = false;
    }
    if (focusRestored.current !== null) {
      const row = editorRoot.current?.querySelectorAll<HTMLElement>('[data-field-row]')[focusRestored.current];
      (row?.querySelector<HTMLElement>('input') ?? row?.querySelector<HTMLElement>('select, button:not(:disabled)'))?.focus();
      focusRestored.current = null;
    }
  });

  // In-place edits keep the notice: the removed field's position is unchanged.
  function emitInPlace(next: TemplateField[]) {
    onChange(next);
    setRemoved((r) => (r ? { ...r, fieldsAfter: next } : r));
  }
  function updateField(i: number, patch: Partial<TemplateField>) {
    emitInPlace(fields.map((f, j) => (i === j ? { ...f, ...patch } : f)));
  }
  function changeType(i: number, type: FieldType) {
    const current = fields[i];
    emitInPlace(fields.map((f, j) => (i === j ? { ...defaultFieldFor(type), name: current.name, unit: current.unit, notes: current.notes, filled_by_person: current.filled_by_person, inferred_by_model: current.inferred_by_model, accept_level: current.accept_level, optional: current.optional, source: current.source } : f)));
  }
  function removeField(i: number) {
    const next = fields.filter((_, j) => j !== i);
    onChange(next);
    setRemoved({ field: fields[i], key: fieldKeys[i] ?? nextFieldKey.current++, index: i, fieldsAfter: next });
    focusUndo.current = true;
    setFieldKeys((prev) => prev.filter((_, j) => j !== i));
  }
  function undoRemove() {
    if (!removed) return;
    const { field, key, index } = removed;
    const next = [...fields.slice(0, index), field, ...fields.slice(index)];
    onChange(next);
    setRemoved(null);
    focusRestored.current = index;
    setFieldKeys((prev) => [...prev.slice(0, index), key, ...prev.slice(index)]);
  }
  function moveField(i: number, dir: -1 | 1) {
    const j = i + dir;
    if (j < 0 || j >= fields.length) return;
    const next = [...fields];
    [next[i], next[j]] = [next[j], next[i]];
    onChange(next);
    // A move changes what "where the field was" means, so it ends the undo.
    setRemoved(null);
    setFieldKeys((prev) => {
      const nextKeys = [...prev];
      [nextKeys[i], nextKeys[j]] = [nextKeys[j], nextKeys[i]];
      return nextKeys;
    });
  }
  function addField() {
    emitInPlace([...fields, defaultFieldFor('text')]);
    setFieldKeys((prev) => [...prev, nextFieldKey.current++]);
  }

  const notice = removed && (
    <div className="schema-removed-notice" role="status">
      Field removed.{' '}
      <button type="button" className="btn small" ref={undoButton} onClick={undoRemove}>
        Undo
      </button>
    </div>
  );

  return (
    <div className="schema-editor" ref={editorRoot}>
      {fields.length === 0 && !removed && <div className="empty-hint">No fields yet — add the first one below.</div>}
      {fields.map((field, i) => (
        <Fragment key={fieldKeys[i] ?? i}>
          {removed && removed.index === i && notice}
          <div className="schema-field-row" data-field-row="">
            <div className="schema-field-main">
              <div className="schema-field-order">
                <button type="button" className="btn small" disabled={i === 0} onClick={() => moveField(i, -1)} aria-label="Move field up">
                  ↑
                </button>
                <button
                  type="button"
                  className="btn small"
                  disabled={i === fields.length - 1}
                  onClick={() => moveField(i, 1)}
                  aria-label="Move field down"
                >
                  ↓
                </button>
              </div>
              <label className="schema-field-input">
                <span className="schema-field-caption">Field name</span>
                <input
                  type="text"
                  className="text-input"
                  placeholder="field_name"
                  aria-label="Field name"
                  value={field.name}
                  onChange={(e) => updateField(i, { name: e.target.value })}
                />
              </label>
              <label className="schema-field-input">
                <span className="schema-field-caption">Type</span>
                <select value={field.type} onChange={(e) => changeType(i, e.target.value as FieldType)} aria-label="Field type">
                  {FIELD_TYPE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </label>
              <button type="button" className="row-remove" onClick={() => removeField(i)}>
                Remove
              </button>
            </div>

            <div className="schema-field-meta">
              <label className="schema-field-input">
                <span className="schema-field-caption">Unit (optional)</span>
                <input
                  type="text"
                  className="text-input"
                  placeholder="e.g. psi"
                  aria-label="Unit"
                  value={field.unit ?? ''}
                  onChange={(e) => updateField(i, { unit: e.target.value || null })}
                />
              </label>
              <label className="schema-field-input">
                <span className="schema-field-caption">Notes for the lab manager (optional)</span>
                <input
                  type="text"
                  className="text-input"
                  placeholder="Shown with the field on the review screen"
                  aria-label="Notes"
                  value={field.notes ?? ''}
                  onChange={(e) => updateField(i, { notes: e.target.value || null })}
                />
              </label>
            </div>
            <label className="schema-field-check">
              <input
                type="checkbox"
                checked={Boolean(field.filled_by_person)}
                onChange={(e) =>
                  updateField(i, e.target.checked ? { filled_by_person: true, inferred_by_model: undefined, accept_level: undefined } : { filled_by_person: undefined })
                }
              />
              Filled in by a person: not on the form and the technician supplies it, so Review always asks to check it
            </label>
            <label className="schema-field-check">
              <input
                type="checkbox"
                checked={Boolean(field.inferred_by_model)}
                onChange={(e) =>
                  updateField(
                    i,
                    e.target.checked ? { inferred_by_model: true, filled_by_person: undefined } : { inferred_by_model: undefined, accept_level: undefined },
                  )
                }
              />
              Inferred by the model: not on the form, the model proposes a value and you can correct it
            </label>
            {field.inferred_by_model && (
              <div className="schema-field-accept">
                <label className="schema-field-input">
                  <span className="schema-field-caption">Accept from, % confident (optional)</span>
                  <input
                    type="number"
                    className="text-input"
                    inputMode="numeric"
                    min={1}
                    max={100}
                    aria-describedby={`schema-accept-hint-${fieldKeys[i] ?? i}`}
                    value={field.accept_level == null ? '' : Math.round(field.accept_level * 10000) / 100}
                    onChange={(e) => updateField(i, { accept_level: e.target.value === '' ? undefined : Number(e.target.value) / 100 })}
                  />
                </label>
                <span className="hint-text" id={`schema-accept-hint-${fieldKeys[i] ?? i}`}>
                  Below this, Review asks to check the value. Leave empty to use the usual level.
                </span>
              </div>
            )}
            <label className="schema-field-check">
              <input
                type="checkbox"
                checked={Boolean(field.optional)}
                onChange={(e) => updateField(i, { optional: e.target.checked || undefined })}
              />
              May be left empty: when the form does not state it, an empty value is fine and is not flagged
            </label>
            {field.name.trim() !== '' && (
              <div className="schema-field-preview">
                Shown as <b>{fieldLabel(field.name, field.unit ?? undefined)}</b>
                {field.unit ? ` (${field.unit})` : ''}
              </div>
            )}

            {(field.type === 'enum' || field.type === 'enum[]') && (
              <div className="schema-field-extra">
                <span className="schema-field-extra-label">Options</span>
                <EnumArrayInput value={field.options ?? []} onChange={(options) => updateField(i, { options })} />
              </div>
            )}

            {field.type === 'object[]' && (
              <ItemSchemaEditor itemSchema={field.item_schema ?? []} onChange={(item_schema) => updateField(i, { item_schema })} />
            )}
          </div>
        </Fragment>
      ))}
      {removed && removed.index >= fields.length && notice}
      <button type="button" className="btn small" onClick={addField}>
        + Add field
      </button>
    </div>
  );
}
