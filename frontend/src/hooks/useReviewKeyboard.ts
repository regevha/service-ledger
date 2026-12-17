import { useEffect, type RefObject } from 'react';

/** Android can shrink only the visual viewport when the keyboard appears.
 * Keep the active editor and its source together, without chasing manual scroll. */
export function useReviewKeyboard(list: RefObject<HTMLElement | null>, phone: boolean) {
  useEffect(() => {
    const root = list.current;
    if (!phone || !root) return;
    const viewport = window.visualViewport;
    let frame = 0;
    function align() {
      if (!root) return;
      const editor = document.activeElement;
      if (!(editor instanceof HTMLElement) || !root.contains(editor) ||
          !editor.matches('input:not([type=checkbox]):not([type=radio]), textarea')) {
        root.removeAttribute('data-short-viewport');
        root.style.removeProperty('--keyboard-inset');
        return;
      }
      const field = editor.closest<HTMLElement>('[data-field]');
      if (!editor.getClientRects().length || (viewport && viewport.scale > 1.05)) return;
      const offset = viewport?.offsetTop ?? 0;
      const height = viewport?.height ?? window.innerHeight;
      const inset = Math.max(0, window.innerHeight - height - offset);
      root.style.setProperty('--keyboard-inset', inset + 'px');
      const bar = root.closest('.review-split')?.querySelector('.review-actions');
      root.toggleAttribute('data-short-viewport', height < 520);
      if (!field) return;
      const top = offset + (height < 520 ? 8 : 64);
      const bottom = Math.min(offset + height, bar?.getBoundingClientRect().top ?? Infinity) - 10;
      const group = field.closest('.shared-evidence') ?? field;
      const source = group.querySelector('.review-source-image')?.getBoundingClientRect();
      const input = editor.getBoundingClientRect();
      const check = field.querySelector('.mark-checked')?.getBoundingClientRect();
      const start = source?.top ?? field.getBoundingClientRect().top;
      const end = check && check.bottom - start <= bottom - top ? check.bottom : input.bottom;
      if (start >= top && end <= bottom) return;
      // Prefer the source above the input. If both do not fit, keep the editor visible.
      const delta = Math.min(input.top - top, Math.max(start - top, end - bottom));
      window.scrollBy({ top: delta, behavior: 'instant' });
    }
    function schedule() {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(align);
    }
    root.addEventListener('focusin', schedule);
    root.addEventListener('focusout', schedule);
    root.addEventListener('load', schedule, true);
    viewport?.addEventListener('resize', schedule);
    window.addEventListener('resize', schedule);
    return () => {
      cancelAnimationFrame(frame);
      root.removeAttribute('data-short-viewport');
      root.style.removeProperty('--keyboard-inset');
      root.removeEventListener('focusin', schedule);
      root.removeEventListener('focusout', schedule);
      root.removeEventListener('load', schedule, true);
      viewport?.removeEventListener('resize', schedule);
      window.removeEventListener('resize', schedule);
    };
  }, [list, phone]);
}
