// @vitest-environment jsdom
// Issue #360: the date field shows and takes DD/MM/YYYY, and hands YYYY-MM-DD to the app.
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DateInput } from './DateInput';

afterEach(cleanup);

function Field({ initial = '', onChange }: { initial?: string; onChange: (value: string) => void }) {
  const [value, setValue] = useState(initial);
  return <DateInput value={value} ariaLabel="Service date" onChange={(v) => { setValue(v); onChange(v); }} />;
}
const box = () => screen.getByLabelText('Service date') as HTMLInputElement;

describe('DateInput', () => {
  it('shows a stored day day first, with a day-first hint', () => {
    render(<Field initial="2026-08-13" onChange={() => {}} />);
    expect(box().value).toBe('13/08/2026');
    expect(box().placeholder).toBe('DD/MM/YYYY');
  });

  it('hands a typed day-first date to the app as YYYY-MM-DD', () => {
    const onChange = vi.fn();
    render(<Field onChange={onChange} />);
    fireEvent.change(box(), { target: { value: '13/08/2026' } });
    expect(onChange).toHaveBeenLastCalledWith('2026-08-13');
    expect(box().value).toBe('13/08/2026');
  });

  it('takes a pasted YYYY-MM-DD and shows it day first', () => {
    const onChange = vi.fn();
    render(<Field onChange={onChange} />);
    fireEvent.change(box(), { target: { value: '2026-08-13' } });
    expect(onChange).toHaveBeenLastCalledWith('2026-08-13');
    expect(box().value).toBe('13/08/2026');
  });

  it('passes nothing on for a half-typed or impossible date and puts the last good day back on leaving', () => {
    const onChange = vi.fn();
    render(<Field initial="2026-08-13" onChange={onChange} />);
    fireEvent.change(box(), { target: { value: '31/04' } });
    expect(box().getAttribute('aria-invalid')).toBe('true');
    fireEvent.change(box(), { target: { value: '31/04/2026' } });
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.blur(box());
    expect(box().value).toBe('13/08/2026');
  });

  it('settles a day typed with dots into the one way dates are written', () => {
    const onChange = vi.fn();
    render(<Field onChange={onChange} />);
    fireEvent.change(box(), { target: { value: '1.2.2027' } });
    expect(onChange).toHaveBeenLastCalledWith('2027-02-01');
    fireEvent.blur(box());
    expect(box().value).toBe('01/02/2027');
  });

  it('empties the day when the box is cleared', () => {
    const onChange = vi.fn();
    render(<Field initial="2026-08-13" onChange={onChange} />);
    fireEvent.change(box(), { target: { value: '' } });
    expect(onChange).toHaveBeenLastCalledWith('');
  });

  it('takes a day picked in the calendar', () => {
    const onChange = vi.fn();
    const { container } = render(<Field onChange={onChange} />);
    const calendar = container.querySelector('input[type="date"]') as HTMLInputElement;
    fireEvent.change(calendar, { target: { value: '2026-12-31' } });
    expect(onChange).toHaveBeenLastCalledWith('2026-12-31');
    expect(box().value).toBe('31/12/2026');
  });
});
