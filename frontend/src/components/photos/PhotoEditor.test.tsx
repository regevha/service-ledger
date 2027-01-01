// @vitest-environment jsdom
// Component tests for the Add photos editor (SL-191): Back, Drop photo, focus after Drop photo (#521),
// the closing toast when a caption fails, and the finalized-report 409. jsdom has no canvas,
// createImageBitmap or image decoding, so those are stubs: the photo is "checked" without pixels.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ApiError, listPhotos, setPhotoCaption, uploadPhoto, type ReportPhoto } from '../../api';
import { blurFaces, loadFaceDetector } from '../../photoFaces';
import { showToast } from '../../toast';
import { PhotoAddButton } from './PhotoAddButton';
import { PhotoEditor } from './PhotoEditor';

vi.mock('../../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api')>()),
  listPhotos: vi.fn(),
  uploadPhoto: vi.fn(),
  setPhotoCaption: vi.fn(),
}));
vi.mock('../../photoFaces', () => ({ loadFaceDetector: vi.fn(), blurFaces: vi.fn(), blurBox: vi.fn() }));
vi.mock('../../imageUpload', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../imageUpload')>()),
  prepareUpload: vi.fn(async (files: File[]) => files[0]),
}));
vi.mock('../../toast', () => ({ showToast: vi.fn() }));

const REPORT = '00000000-0000-4000-8000-000000000001';

function jpegFile(name = 'pump.jpg'): File {
  return new File([new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0, 0x10, 0x4a, 0x46, 0x49, 0x46, 0, 1])], name, { type: 'image/jpeg' });
}

function savedPhoto(caption: string | null = null): ReportPhoto {
  return {
    id: '00000000-0000-4000-8000-0000000000a1',
    report_id: REPORT,
    caption,
    width: 800,
    height: 600,
    created_at: '2026-12-01T10:00:00Z',
    file_url: '/report-photos/a1/file',
    thumbnail_url: '/report-photos/a1/thumbnail',
    server_blurred: false,
  };
}

const fakeContext = { fillStyle: '', fillRect: vi.fn(), drawImage: vi.fn() };

beforeEach(() => {
  window.history.replaceState(null, '');
  window.sessionStorage.clear();
  vi.mocked(loadFaceDetector).mockResolvedValue(undefined as never);
  vi.mocked(blurFaces).mockResolvedValue([]);
  vi.mocked(listPhotos).mockResolvedValue([]);
  vi.mocked(uploadPhoto).mockResolvedValue(savedPhoto());
  vi.mocked(setPhotoCaption).mockImplementation(async (_r, _id, caption) => savedPhoto(caption));
  vi.stubGlobal(
    'createImageBitmap',
    vi.fn(async () => ({ width: 800, height: 600, close: () => {} })),
  );
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(() => fakeContext as never);
  vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(function (cb: BlobCallback) {
    cb(new Blob(['jpeg'], { type: 'image/jpeg' }));
  });
});

afterEach(async () => {
  cleanup();
  vi.clearAllMocks();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  // Let a history.back() from a closed editor land before the next test.
  await new Promise((r) => setTimeout(r, 0));
});

function renderEditor(files: File[]) {
  const onClose = vi.fn();
  render(<PhotoEditor reportId={REPORT} files={files} skipped={0} onClose={onClose} />);
  return onClose;
}

/** The current photo has been through the (stubbed) face step: Save photo can be pressed. */
async function waitReady() {
  await waitFor(() => expect((screen.getByRole('button', { name: 'Save photo' }) as HTMLButtonElement).disabled).toBe(false));
}

describe('PhotoEditor', () => {
  it("the phone's Back button with an unsaved photo asks first, and Close without saving closes", async () => {
    const onClose = renderEditor([jpegFile()]);
    await waitReady();
    await act(async () => {
      window.history.back();
      await new Promise((r) => setTimeout(r, 0));
    });
    await screen.findByRole('alertdialog', { name: 'Close without saving?' });
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Close without saving' }));
    expect(onClose).toHaveBeenCalledWith({ saved: [], serverBlurred: false, captionFailures: 0 });
  });

  it('Drop photo drops the photo and moves on to the next one', async () => {
    const onClose = renderEditor([jpegFile('one.jpg'), jpegFile('two.jpg')]);
    await waitReady();
    expect(screen.getByRole('heading', { level: 2 }).textContent).toContain('Photo 1 of 2');
    fireEvent.click(screen.getByRole('button', { name: 'Drop photo' }));
    expect(screen.getByRole('button', { name: 'Photo 1 of 2, dropped' })).toBeTruthy();
    expect(screen.getByRole('heading', { level: 2 }).textContent).toContain('Photo 2 of 2');
    expect(onClose).not.toHaveBeenCalled();
  });

  it('Drop photo on the last open photo closes the editor with nothing saved', async () => {
    const onClose = renderEditor([jpegFile()]);
    await waitReady();
    fireEvent.click(screen.getByRole('button', { name: 'Drop photo' }));
    expect(onClose).toHaveBeenCalledWith({ saved: [], serverBlurred: false, captionFailures: 0 });
  });

  it('Drop photo on the last open photo moves focus off the button before it turns disabled (#521)', async () => {
    renderEditor([jpegFile()]);
    await waitReady();
    const drop = screen.getByRole('button', { name: 'Drop photo' }) as HTMLButtonElement;
    drop.focus();
    fireEvent.click(drop);
    expect(drop.disabled).toBe(true);
    const focused = document.activeElement as HTMLElement;
    expect(focused).not.toBe(drop);
    expect(focused).not.toBe(document.body);
    expect(focused.hasAttribute('data-photo-status')).toBe(true);
    expect(screen.getByTestId('photo-editor').contains(focused)).toBe(true);
  });

  it('a finalized report (409) shows the server sentence with Close, which closes the editor', async () => {
    const sentence = 'This report is finalized. Press Edit to change it.';
    vi.mocked(uploadPhoto).mockRejectedValue(new ApiError(409, sentence));
    const onClose = renderEditor([jpegFile()]);
    await waitReady();
    fireEvent.click(screen.getByRole('button', { name: 'Save photo' }));
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain(sentence);
    expect(within(alert).queryByRole('button', { name: 'Try again' })).toBeNull();
    expect((screen.getByRole('button', { name: 'Save photo' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(within(alert).getByRole('button', { name: 'Close' }));
    expect(onClose).toHaveBeenCalledWith({ saved: [], serverBlurred: false, captionFailures: 0 });
  });

  it("the last photo's caption failing to save closes the editor with the closing toast", async () => {
    vi.mocked(setPhotoCaption).mockRejectedValue(new ApiError(500, 'Internal Server Error'));
    render(<PhotoAddButton reportId={REPORT} photoCount={0} />);
    fireEvent.click(screen.getByRole('button', { name: 'Add photos' }));
    fireEvent.change(screen.getByTestId('photo-file-input'), { target: { files: [jpegFile()] } });
    await waitReady();
    fireEvent.change(screen.getByLabelText('Caption (optional)'), { target: { value: 'Worn pump seal' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save photo' }));
    await waitFor(() => expect(screen.queryByTestId('photo-editor')).toBeNull());
    expect(showToast).toHaveBeenCalledWith('1 photo added. 1 caption was not saved; you can add captions on the report page.');
    expect(setPhotoCaption).toHaveBeenCalledWith(REPORT, savedPhoto().id, 'Worn pump seal');
  });
});
