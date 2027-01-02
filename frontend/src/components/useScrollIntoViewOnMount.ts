import { useCallback } from 'react';

/**
 * A ref callback for a confirmation banner: when the banner appears it scrolls into view, so a
 * long list scrolled down does not hide it (it looks like nothing happened). Use as `ref={scrollIntoView}`.
 *
 * `key` names what the banner is about (say the row being deleted). When it changes while the banner is
 * already showing, for instance Delete picked on another row, the callback changes too, so React calls it
 * again and the banner scrolls into view again (issue #634).
 */
export function useScrollIntoViewOnMount(key?: unknown) {
  return useCallback(
    (node: HTMLElement | null) => {
      void key;
      // scrollIntoView does not exist in every test DOM.
      node?.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
    },
    [key],
  );
}
