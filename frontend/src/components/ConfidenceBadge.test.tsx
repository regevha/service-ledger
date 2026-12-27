// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render } from '@testing-library/react';
import { ConfidenceBadge } from './ConfidenceBadge';

afterEach(cleanup);

const text = (el: HTMLElement) => el.querySelector('.badge')?.textContent;

describe('ConfidenceBadge', () => {
  it('always shows the confidence, and adds "review" only for a low one', () => {
    expect(text(render(<ConfidenceBadge confidence={0.92} threshold={0.85} />).container)).toBe('92% confident');
    cleanup();
    expect(text(render(<ConfidenceBadge confidence={0.6} threshold={0.85} />).container)).toBe('60% confident · review');
  });

  it('a low read the person marked as checked says "checked" and turns green', () => {
    const { container } = render(<ConfidenceBadge confidence={0.6} threshold={0.85} checked />);
    expect(text(container)).toBe('60% confident · checked');
    expect(container.querySelector('.badge-good')).not.toBeNull();
  });

  it('an unsure accepted read says "not sure" in the warn colour, without "review"', () => {
    const { container } = render(<ConfidenceBadge confidence={0.65} threshold={0.7} checked unsure />);
    expect(text(container)).toBe('65% confident · not sure');
    expect(container.querySelector('.badge-warn')).not.toBeNull();
  });

  it('a read that needs review says so whatever its number', () => {
    const { container } = render(<ConfidenceBadge confidence={0.95} threshold={0.7} needsReview />);
    expect(text(container)).toBe('95% confident · review');
  });

  it('an explicit label wins', () => {
    expect(text(render(<ConfidenceBadge confidence={0.6} threshold={0.85} label="not found" />).container)).toBe('not found');
  });
});
