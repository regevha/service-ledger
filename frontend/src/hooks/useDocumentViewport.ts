import { createContext, useContext, useRef, useState, type UIEvent } from 'react';

type Position = { attachmentId: string; sourceField?: string; zoom: number; x: number; y: number; page?: number; withinPage: number };

export function createDocumentViewport() {
  let current: Position | undefined;
  return {
    read: (attachmentId: string) => current?.attachmentId === attachmentId ? current : undefined,
    write: (position: Position) => { current = position; },
  };
}

export const DocumentViewport = createContext<ReturnType<typeof createDocumentViewport> | null>(null);

/** Transfer the relative viewport between the rendered-page viewers of the same original. */
export function useDocumentViewport(attachmentId: string) {
  const shared = useContext(DocumentViewport);
  const [initial] = useState(() => shared?.read(attachmentId));
  const restorePending = useRef(true);
  function remember(element: HTMLElement | null, zoom: number) {
    if (!element || !shared) return;
    const viewportTop = element.getBoundingClientRect().top;
    const page = [...element.querySelectorAll<HTMLElement>('[data-document-page]')].find((el) => {
      const rect = el.getBoundingClientRect();
      return rect.height > 0 && rect.bottom > viewportTop;
    });
    const rect = page?.getBoundingClientRect();
    shared.write({
      attachmentId,
      sourceField: initial?.sourceField,
      zoom,
      x: element.scrollLeft / Math.max(1, element.scrollWidth - element.clientWidth),
      y: element.scrollTop / Math.max(1, element.scrollHeight - element.clientHeight),
      page: page ? Number(page.dataset.documentPage) : undefined,
      withinPage: rect ? Math.max(0, (viewportTop - rect.top) / rect.height) : 0,
    });
  }
  return {
    initialZoom: initial?.zoom,
    restore(element: HTMLElement | null) {
      const position = initial;
      if (!element || !position || !restorePending.current) return;
      element.scrollLeft = position.x * Math.max(0, element.scrollWidth - element.clientWidth);
      const page = position.page === undefined
        ? null
        : element.querySelector<HTMLElement>(`[data-document-page="${position.page}"]`);
      const rect = page?.getBoundingClientRect();
      element.scrollTop = rect && rect.height > 0
        ? element.scrollTop + rect.top - element.getBoundingClientRect().top + rect.height * position.withinPage
        : position.y * Math.max(0, element.scrollHeight - element.clientHeight);
    },
    stopRestoring() {
      restorePending.current = false;
    },
    remember,
    onScroll(event: UIEvent<HTMLElement>, zoom: number) {
      if (!restorePending.current || !initial) remember(event.currentTarget, zoom);
    },
  };
}
