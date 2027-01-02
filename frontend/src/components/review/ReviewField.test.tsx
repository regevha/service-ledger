// @vitest-environment jsdom
// Issue #634 (SL-216 review suggestion 1): the badge says "checked" only for a field someone marked as checked.
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { ReviewField } from './ReviewField';

afterEach(cleanup);

const field = { name: 'beads_lot', type: 'text', unit: null, notes: null } as const;

function show(props: { flagged: boolean; markedChecked: boolean; confidence: number; value?: unknown }) {
  render(
    <ReviewField
      field={field}
      index={0}
      confidence={props.confidence}
      flagged={props.flagged}
      markedChecked={props.markedChecked}
      readOnly={false}
      isPersonField={false}
      threshold={0.85}
      placeholderValues={false}
      value={props.value ?? ''}
      onChange={() => {}}
      onMarkChecked={() => {}}
    />,
  );
  return screen.getByText(/confident/);
}

describe('ReviewField badge (#634)', () => {
  it('an empty optional field nobody marked shows only its percentage, not "checked"', () => {
    const badge = show({ flagged: false, markedChecked: false, confidence: 0.4 });
    expect(badge.textContent).toBe('40% confident');
    expect(badge.textContent).not.toMatch(/checked/);
  });

  it('a low-confidence field someone marked says "checked"', () => {
    expect(show({ flagged: false, markedChecked: true, confidence: 0.4, value: 'LOT-1' }).textContent).toBe('40% confident · checked');
  });

  it('a flagged field still asks for review', () => {
    expect(show({ flagged: true, markedChecked: false, confidence: 0.4, value: 'LOT-1' }).textContent).toBe('40% confident · review');
  });

  it('a confident field shows the percentage alone', () => {
    expect(show({ flagged: false, markedChecked: false, confidence: 0.95, value: 'LOT-1' }).textContent).toBe('95% confident');
  });
});
