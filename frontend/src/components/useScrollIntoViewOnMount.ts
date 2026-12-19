import { useCallback } from 'react';

/**
 * A ref callback for a confirmation banner: when the banner appears it scrolls into view, so a
 * long list scrolled down does not hide it (it looks like nothing happened). Use as `ref={scrollIntoViewOnMount}`.
 */
export function useScrollIntoViewOnMount() {
  return useCallback((node: HTMLElement | null) => {
    // scrollIntoView does not exist in every test DOM.
    node?.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
  }, []);
}
