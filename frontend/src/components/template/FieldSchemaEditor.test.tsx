// @vitest-environment jsdom
// Removing a template field or a table column can be undone (issue #558, SL-197).
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useState } from 'react';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { FieldSchemaEditor } from './FieldSchemaEditor';
import { type TemplateField } from '../../api';

afterEach(cleanup);

const FIELDS: TemplateField[] = [
  { name: 'pump_model', type: 'text', unit: null, notes: null },
  { name: 'valve_state', type: 'enum', unit: null, notes: 'Check twice', options: ['open', 'closed'], optional: true },
  { name: 'lamp_hours', type: 'number', unit: 'h', notes: null },
  {
    name: 'filters',
    type: 'object[]',
    unit: null,
    notes: null,
    item_schema: [
      { name: 'slot', type: 'text' },
      { name: 'wavelength', type: 'number' },
      { name: 'checked_on', type: 'date' },
    ],
  },
];

// The editor is controlled, so the test holds the list the way TemplateFormScreen does.
function renderEditor(initial: TemplateField[] = FIELDS) {
  const onChange = vi.fn();
  let setFromOutside: (fields: TemplateField[]) => void = () => {};
  function Host() {
    const [fields, setFields] = useState(initial);
    setFromOutside = setFields;
    return (
      <FieldSchemaEditor
        fields={fields}
        onChange={(next) => {
          onChange(next);
          setFields(next);
        }}
      />
    );
  }
  render(<Host />);
  return { onChange, setFromOutside: (f: TemplateField[]) => setFromOutside(f) };
}

function fieldNames() {
  return screen.getAllByLabelText('Field name').map((el) => (el as HTMLInputElement).value);
}
function fieldRemoveButtons() {
  // The field rows' own Remove buttons; table columns have their own further down.
  return screen.getAllByRole('button', { name: 'Remove' }).filter((b) => b.closest('.item-schema-row') === null);
}
function lastValue(onChange: ReturnType<typeof vi.fn>): TemplateField[] {
  return onChange.mock.calls[onChange.mock.calls.length - 1][0];
}

describe('FieldSchemaEditor: undo a removed field', () => {
  it('Remove takes the field out and shows "Field removed." with Undo in its place', () => {
    const { onChange } = renderEditor();
    fireEvent.click(fieldRemoveButtons()[1]);
    expect(lastValue(onChange).map((f) => f.name)).toEqual(['pump_model', 'lamp_hours', 'filters']);
    expect(fieldNames()).toEqual(['pump_model', 'lamp_hours', 'filters']);
    const notice = screen.getByRole('status');
    expect(notice.textContent).toContain('Field removed.');
    expect(within(notice).getByRole('button', { name: 'Undo' })).toBe(document.activeElement);
    // Where the field was: after the first row, before the next one.
    const rows = notice.parentElement!.querySelectorAll('.schema-field-row, .schema-removed-notice');
    expect(Array.from(rows).indexOf(notice)).toBe(1);
    // The notice is not a field row: anything that counts the rows still counts three.
    expect(notice.parentElement!.querySelectorAll('.schema-field-row')).toHaveLength(3);
  });

  it('Undo puts the field back at the same position with its options and settings', () => {
    const { onChange } = renderEditor();
    fireEvent.click(fieldRemoveButtons()[1]);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(lastValue(onChange)).toEqual(FIELDS);
    expect(fieldNames()).toEqual(['pump_model', 'valve_state', 'lamp_hours', 'filters']);
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('Undo brings back a table field with all its columns', () => {
    const { onChange } = renderEditor();
    fireEvent.click(fieldRemoveButtons()[3]);
    expect(screen.queryAllByLabelText('Column name')).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(lastValue(onChange)[3]).toEqual(FIELDS[3]);
    expect(screen.getAllByLabelText('Column name').map((el) => (el as HTMLInputElement).value)).toEqual(['slot', 'wavelength', 'checked_on']);
  });

  it('removing a second field replaces the notice: only the last removal can be undone', () => {
    const { onChange } = renderEditor();
    fireEvent.click(fieldRemoveButtons()[0]);
    fireEvent.click(fieldRemoveButtons()[1]); // lamp_hours, now at index 1
    expect(screen.getAllByRole('status')).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(lastValue(onChange).map((f) => f.name)).toEqual(['valve_state', 'lamp_hours', 'filters']);
    expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull();
  });

  it('editing another field keeps the undo, and Undo keeps that edit', () => {
    const { onChange } = renderEditor();
    fireEvent.click(fieldRemoveButtons()[0]);
    fireEvent.change(screen.getAllByLabelText('Field name')[0], { target: { value: 'valve_position' } });
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(lastValue(onChange).map((f) => f.name)).toEqual(['pump_model', 'valve_position', 'lamp_hours', 'filters']);
  });

  it('after Undo, focus moves to the restored field instead of falling back to the page', () => {
    renderEditor();
    fireEvent.click(fieldRemoveButtons()[1]);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(document.activeElement).toBe(screen.getAllByLabelText('Field name')[1]);
  });

  it('the last field removed comes back at the end', () => {
    const { onChange } = renderEditor();
    fireEvent.click(fieldRemoveButtons()[3]);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(lastValue(onChange).map((f) => f.name)).toEqual(['pump_model', 'valve_state', 'lamp_hours', 'filters']);
  });

  it('the notice goes when the field list is changed from outside', () => {
    const { setFromOutside } = renderEditor();
    fireEvent.click(fieldRemoveButtons()[1]);
    expect(screen.getByRole('status')).toBeTruthy();
    act(() => setFromOutside([FIELDS[0]]));
    expect(screen.queryByRole('status')).toBeNull();
  });
});

describe('ItemSchemaEditor: undo a removed table column', () => {
  function columnNames() {
    return screen.getAllByLabelText('Column name').map((el) => (el as HTMLInputElement).value);
  }
  function columnRemoveButtons() {
    return screen.getAllByRole('button', { name: 'Remove' }).filter((b) => b.closest('.item-schema-row') !== null);
  }

  it('Remove shows "Column removed." and Undo puts the column back where it was', () => {
    const { onChange } = renderEditor();
    fireEvent.click(columnRemoveButtons()[1]);
    expect(lastValue(onChange)[3].item_schema).toEqual([
      { name: 'slot', type: 'text' },
      { name: 'checked_on', type: 'date' },
    ]);
    expect(columnNames()).toEqual(['slot', 'checked_on']);
    const notice = screen.getByRole('status');
    expect(notice.textContent).toContain('Column removed.');
    // The notice is not a column row: anything that counts the rows still counts two.
    expect(notice.parentElement!.querySelectorAll('.item-schema-row')).toHaveLength(2);
    fireEvent.click(within(notice).getByRole('button', { name: 'Undo' }));
    expect(lastValue(onChange)[3].item_schema).toEqual(FIELDS[3].item_schema);
    expect(columnNames()).toEqual(['slot', 'wavelength', 'checked_on']);
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('after Undo, focus moves to the restored column', () => {
    renderEditor();
    fireEvent.click(columnRemoveButtons()[1]);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(document.activeElement).toBe(screen.getAllByLabelText('Column name')[1]);
  });

  it('removing a second column replaces the notice: only the last removal can be undone', () => {
    const { onChange } = renderEditor();
    fireEvent.click(columnRemoveButtons()[0]);
    fireEvent.click(columnRemoveButtons()[0]); // wavelength
    expect(screen.getAllByRole('status')).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(lastValue(onChange)[3].item_schema!.map((c) => c.name)).toEqual(['wavelength', 'checked_on']);
    expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull();
  });

  it('a new column that takes the removed name ends the undo', () => {
    renderEditor([{ ...FIELDS[3], item_schema: [{ name: 'column_1', type: 'text' }] }]);
    fireEvent.click(columnRemoveButtons()[0]);
    fireEvent.click(screen.getByRole('button', { name: '+ Add column' }));
    expect(columnNames()).toEqual(['column_1']);
    expect(screen.queryByRole('status')).toBeNull();
  });
});
