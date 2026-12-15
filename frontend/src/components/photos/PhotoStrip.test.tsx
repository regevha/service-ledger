// @vitest-environment jsdom
// Component tests for the report page's photo strip (SL-191): the count, no Add photos on a finalized
// report (AC-02), a tile opens the viewer, and closing the viewer puts focus back on that tile.
// The photo list and the photos switch come from a mocked API; thumbnails are never loaded in jsdom.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { listPhotos, useReportPhotosEnabled, type ReportPhoto } from '../../api';
import { PhotoStrip } from './PhotoStrip';

vi.mock('../../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api')>()),
  useReportPhotosEnabled: vi.fn(),
  listPhotos: vi.fn(),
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

const PHOTOS = [photo(1, 'Worn pump seal'), photo(2), photo(3)];

beforeEach(() => {
  window.history.replaceState(null, '');
  vi.mocked(useReportPhotosEnabled).mockReturnValue(true);
  vi.mocked(listPhotos).mockResolvedValue(PHOTOS);
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} })),
  );
});

afterEach(async () => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  await new Promise((r) => setTimeout(r, 0));
});

function renderStrip(locked: boolean, photoCount = PHOTOS.length) {
  render(<PhotoStrip reportId={REPORT} photoCount={photoCount} locked={locked} />);
}

describe('PhotoStrip', () => {
  it('shows the count out of 10 and Add photos while the report can change', async () => {
    renderStrip(false);
    expect(await screen.findAllByTestId('photo-tile')).toHaveLength(3);
    expect(screen.getByTestId('photo-count').textContent).toBe('3 of 10 photos');
    expect(screen.getByRole('button', { name: 'Add photos' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Open photo 1 of 3' })).toBeTruthy();
  });

  it('a finalized report shows the plain count and no Add photos (AC-02)', async () => {
    renderStrip(true);
    expect(await screen.findAllByTestId('photo-tile')).toHaveLength(3);
    expect(screen.getByTestId('photo-count').textContent).toBe('3 photos');
    expect(screen.queryByRole('button', { name: 'Add photos' })).toBeNull();
    expect(screen.queryByTestId('photo-add')).toBeNull();
  });

  it('a finalized report with no photos shows nothing, and does not ask for the list', () => {
    renderStrip(true, 0);
    expect(screen.queryByTestId('photo-section')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Add photos' })).toBeNull();
    expect(listPhotos).not.toHaveBeenCalled();
  });

  it('clicking a tile opens the viewer on that photo', async () => {
    renderStrip(false);
    fireEvent.click(await screen.findByRole('button', { name: 'Open photo 2 of 3' }));
    expect(screen.getByRole('dialog', { name: 'Photo 2 of 3' })).toBeTruthy();
  });

  it('closing the viewer puts focus back on the tile it was opened from', async () => {
    renderStrip(false);
    const tile = await screen.findByRole('button', { name: 'Open photo 2 of 3' });
    fireEvent.click(tile);
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Close photo' }));
    fireEvent.click(screen.getByRole('button', { name: 'Close photo' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.activeElement).toBe(tile);
  });

  it('after moving on in the viewer, focus goes back to the tile of the photo shown last', async () => {
    renderStrip(true);
    fireEvent.click(await screen.findByRole('button', { name: 'Open photo 1 of 3' }));
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Open photo 2 of 3' }));
  });
});
