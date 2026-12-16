// @vitest-environment jsdom
// SL-195: a yes/no nothing was read into shows "Not stated" (not "No"), and a cleared per-detector or per-laser
// number is sent as null (not 0).
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { FieldControl, FieldLabelContext, ReadOnlyContext } from './FieldEditor';
import type { TemplateField } from '../api/types';

afterEach(cleanup);

function field(type: TemplateField['type'], extra: Partial<TemplateField> = {}): TemplateField {
  return { name: 'test_field', type, unit: null, notes: null, ...extra };
}

function renderControl(f: TemplateField, value: unknown, readOnly = false) {
  const onChange = vi.fn();
  render(
    <ReadOnlyContext.Provider value={readOnly}>
      <FieldLabelContext.Provider value="Test field">
        <fieldset disabled={readOnly}>
          <FieldControl field={f} value={value} onChange={onChange} />
        </fieldset>
      </FieldLabelContext.Provider>
    </ReadOnlyContext.Provider>
  );
  return onChange;
}

function selected(select: HTMLSelectElement): string {
  return select.options[select.selectedIndex].text;
}

describe('yes/no field', () => {
  it.each([null, undefined])('shows "Not stated" when the value is %s', (value) => {
    renderControl(field('boolean'), value);
    const select = screen.getByLabelText('Test field') as HTMLSelectElement;
    expect(select.value).toBe('');
    expect(selected(select)).toBe('Not stated');
  });

  it('shows Yes and No for real values', () => {
    renderControl(field('boolean'), true);
    expect(selected(screen.getByLabelText('Test field') as HTMLSelectElement)).toBe('Yes');
    cleanup();
    renderControl(field('boolean'), false);
    expect(selected(screen.getByLabelText('Test field') as HTMLSelectElement)).toBe('No');
  });

  it('sends true or false when chosen, and null when "Not stated" is chosen again', () => {
    const onChange = renderControl(field('boolean'), false);
    const select = screen.getByLabelText('Test field');
    fireEvent.change(select, { target: { value: 'true' } });
    expect(onChange).toHaveBeenLastCalledWith(true);
    fireEvent.change(select, { target: { value: 'false' } });
    expect(onChange).toHaveBeenLastCalledWith(false);
    fireEvent.change(select, { target: { value: '' } });
    expect(onChange).toHaveBeenLastCalledWith(null);
  });

  it('shows "Not stated" on a read-only (finalized) report', () => {
    renderControl(field('boolean'), null, true);
    const select = screen.getByLabelText('Test field') as HTMLSelectElement;
    expect(select.matches(':disabled')).toBe(true);
    expect(selected(select)).toBe('Not stated');
  });

  it('a new table row starts its yes/no column as null', () => {
    const onChange = renderControl(
      field('object[]', {
        item_schema: [
          { name: 'part_name', type: 'text' },
          { name: 'under_warranty', type: 'boolean' },
        ],
      }),
      []
    );
    fireEvent.click(screen.getByRole('button', { name: '+ Add row' }));
    expect(onChange).toHaveBeenLastCalledWith([{ part_name: '', under_warranty: null }]);
  });
});

describe.each(['number[detector]', 'number[laser]'] as const)('%s field', (type) => {
  it('clearing a number sends null, not 0', () => {
    const onChange = renderControl(field(type), { detector_1: 2.5, detector_2: 3 });
    fireEvent.change(screen.getByLabelText('detector_1'), { target: { value: '' } });
    expect(onChange).toHaveBeenLastCalledWith({ detector_1: null, detector_2: 3 });
  });

  it('typing a number sends it', () => {
    const onChange = renderControl(field(type), { detector_1: 2.5 });
    fireEvent.change(screen.getByLabelText('detector_1'), { target: { value: '4.75' } });
    expect(onChange).toHaveBeenLastCalledWith({ detector_1: 4.75 });
  });

  it('shows a null entry as an empty box (a dash when read-only)', () => {
    renderControl(field(type), { detector_1: null });
    const box = screen.getByLabelText('detector_1') as HTMLInputElement;
    expect(box.value).toBe('');
    expect(box.placeholder).toBe('');
    cleanup();
    renderControl(field(type), { detector_1: null }, true);
    expect((screen.getByLabelText('detector_1') as HTMLInputElement).placeholder).toBe('—');
  });
});
