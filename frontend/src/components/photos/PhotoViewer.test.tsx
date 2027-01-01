// @vitest-environment jsdom
// Component tests for the full-size photo viewer (SL-191): Next and Previous, Escape, the Tab trap,
// and nothing that changes a finalized report. jsdom does no layout, so every element is given one
// client rect (the viewer only tabs to elements that are shown), and matchMedia answers "not a phone".
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { ReportPhoto } from '../../api';
import { PhotoViewer } from './PhotoViewer';

vi.mock('../../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api')>()),
  deletePhoto: vi.fn(),
  setPhotoCaption: vi.fn(),
}));

const REPORT = '00000000-0000-4000-8000-000000000001';

function photo(n: number, caption: string | null = null): ReportPhoto {
  return {
    id: `00000000-0000-4000-8000-00000000000${n}`,
    report_id: REPORT,
    caption,
    width: 800,
    height: 600,
    created_at: '2026-12-01T10:00:00Z',
    file_url: `/report-photos/${n}/file`,
    thumbnail_url: `/report-photos/${n}/thumbnail`,
    server_blurred: false,
  };
}

const PHOTOS = [photo(1, 'Worn pump seal'), photo(2), photo(3, 'New filter fitted')];

beforeEach(() => {
  window.history.replaceState(null, '');
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} })),
  );
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue({ length: 1 } as DOMRectList);
});

afterEach(async () => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  await new Promise((r) => setTimeout(r, 0));
});

/** The viewer with its index kept here, as the strip keeps it. */
function Harness({ locked, start, onClose }: { locked: boolean; start: number; onClose: () => void }) {
  const [index, setIndex] = useState(start);
  return (
    <PhotoViewer
      reportId={REPORT}
      photos={PHOTOS}
      index={index}
      locked={locked}
      onIndex={setIndex}
      onClose={onClose}
      onRemoved={() => {}}
      onCaptionSaved={() => {}}
    />
  );
}

function renderViewer({ locked = false, start = 0 } = {}) {
  const onClose = vi.fn();
  render(<Harness locked={locked} start={start} onClose={onClose} />);
  return onClose;
}

function position(): string {
  return screen.getByRole('dialog').getAttribute('aria-label') ?? '';
}

describe('PhotoViewer', () => {
  it('Next and Previous change the position, and stop at the ends', () => {
    renderViewer();
    expect(position()).toBe('Photo 1 of 3');
    expect((screen.getByRole('button', { name: 'Previous' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(position()).toBe('Photo 2 of 3');
    expect(screen.getByText('Photo 2 of 3', { selector: '.photo-viewer-position' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(position()).toBe('Photo 3 of 3');
    expect((screen.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Previous' }));
    expect(position()).toBe('Photo 2 of 3');
  });

  it('the arrow keys move between photos too', () => {
    renderViewer();
    fireEvent.keyDown(document, { key: 'ArrowRight' });
    expect(position()).toBe('Photo 2 of 3');
    fireEvent.keyDown(document, { key: 'ArrowLeft' });
    expect(position()).toBe('Photo 1 of 3');
  });

  it('opens with focus on Close, and Escape closes the viewer', () => {
    const onClose = renderViewer();
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Close photo' }));
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('Escape in the remove confirm closes only the confirm', () => {
    const onClose = renderViewer();
    fireEvent.click(screen.getByRole('button', { name: 'Remove photo' }));
    expect(screen.getByRole('alertdialog')).toBeTruthy();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(onClose).not.toHaveBeenCalled();
  });

  it('Tab from the last control goes to the first, Shift+Tab from the first to the last', () => {
    renderViewer({ start: 1 });
    const first = screen.getByRole('link', { name: 'Download' });
    const last = screen.getByRole('button', { name: 'Remove photo' });
    last.focus();
    fireEvent.keyDown(last, { key: 'Tab' });
    expect(document.activeElement).toBe(first);
    fireEvent.keyDown(first, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(last);
  });

  it('Tab with focus outside the viewer brings it back inside', () => {
    renderViewer();
    (document.activeElement as HTMLElement).blur();
    expect(document.activeElement).toBe(document.body);
    fireEvent.keyDown(document.body, { key: 'Tab' });
    expect(screen.getByTestId('photo-viewer').contains(document.activeElement)).toBe(true);
  });

  it('a finalized report shows no Edit caption or Remove photo, only the caption and Download', () => {
    renderViewer({ locked: true });
    expect(screen.queryByRole('button', { name: 'Edit caption' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Remove photo' })).toBeNull();
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.getByText('Worn pump seal')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Download' })).toBeTruthy();
  });

  it('a report that is not finalized offers Edit caption and Remove photo', () => {
    renderViewer();
    fireEvent.click(screen.getByRole('button', { name: 'Edit caption' }));
    expect((screen.getByLabelText('Caption (optional)') as HTMLInputElement).value).toBe('Worn pump seal');
    expect(screen.getByRole('button', { name: 'Save caption' })).toBeTruthy();
  });
});
