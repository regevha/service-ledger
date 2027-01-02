// @vitest-environment jsdom
// Issue #634 (SL-216 review suggestion 2): a banner that stays open scrolls into view again when its key changes.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render } from '@testing-library/react';
import { useScrollIntoViewOnMount } from './useScrollIntoViewOnMount';

afterEach(cleanup);

function Banner({ about }: { about: string }) {
  const ref = useScrollIntoViewOnMount(about);
  return <div ref={ref}>Delete {about}?</div>;
}

describe('useScrollIntoViewOnMount (#634)', () => {
  it('scrolls when the banner appears and again when it is about another row, not on a plain re-render', () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    const { rerender } = render(<Banner about="row 1" />);
    expect(scroll).toHaveBeenCalledTimes(1);
    rerender(<Banner about="row 1" />);
    expect(scroll).toHaveBeenCalledTimes(1);
    rerender(<Banner about="row 2" />);
    expect(scroll).toHaveBeenCalledTimes(2);
  });
});
