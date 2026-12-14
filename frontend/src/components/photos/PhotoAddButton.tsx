// "Add photos" (report photos SL-168; DESIGN.md 2.1): checks that this browser can run the face
// step, opens the image picker (several at once, camera or library on a phone, AC-01) and runs the
// editor on what was picked. SL-170 places it on the report page.

import { useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { loadFaceDetector } from '../../photoFaces';
import { batchToast, faceStepSupported, photosToTake, S } from '../../photoEdit';
import { showToast } from '../../toast';
import { PhotoEditor, type PhotoBatchResult } from './PhotoEditor';

/** The synchronous browser check (AC-11a): canvas, createImageBitmap and WebAssembly with SIMD. */
function browserCanCheckFaces(): boolean {
  if (typeof document === 'undefined' || typeof HTMLCanvasElement === 'undefined') return false;
  let canvas2d = false;
  try {
    canvas2d = !!document.createElement('canvas').getContext('2d');
  } catch {
    canvas2d = false;
  }
  return faceStepSupported({
    createImageBitmap: typeof createImageBitmap === 'function' ? createImageBitmap : undefined,
    canvasToBlob: HTMLCanvasElement.prototype.toBlob,
    canvas2d,
    WebAssembly: typeof WebAssembly === 'object' ? WebAssembly : undefined,
  });
}

export function PhotoAddButton({
  reportId,
  photoCount,
  onDone,
  className = 'btn small',
}: {
  reportId: string;
  /** Photos on the report now; at 10 the button is disabled with the limit hint (AC-24). */
  photoCount: number;
  /** After the editor closes: reload the strip; focus the first new thumbnail when something was saved. */
  onDone?: (result: PhotoBatchResult) => void;
  className?: string;
}) {
  const [unsupported, setUnsupported] = useState(false);
  const [batch, setBatch] = useState<{ files: File[]; skipped: number; existing: number } | null>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const hintId = useId();
  const full = photoCount >= 10;

  const pick = () => {
    if (!browserCanCheckFaces()) {
      setUnsupported(true);
      return;
    }
    setUnsupported(false);
    inputRef.current?.click();
    // Start fetching the face model while the person chooses; a failure here is shown in the editor.
    loadFaceDetector().catch(() => {});
  };

  const picked = (list: FileList | null) => {
    const files = Array.from(list ?? []);
    if (inputRef.current) inputRef.current.value = '';
    if (!files.length) return;
    const { take, skipped } = photosToTake(photoCount, files.length);
    if (!take) return;
    setBatch({ files: files.slice(0, take), skipped, existing: photoCount });
  };

  const closed = (result: PhotoBatchResult) => {
    setBatch(null);
    buttonRef.current?.focus();
    const toast = batchToast(result.saved.length, result.captionFailures);
    if (toast) showToast(toast);
    onDone?.(result);
  };

  return (
    <div className="photo-add">
      <div className="photo-add-row">
        <button ref={buttonRef} type="button" className={className} data-testid="photo-add" onClick={pick} disabled={full} aria-describedby={full ? hintId : undefined}>
          Add photos
        </button>
        {full && (
          <span id={hintId} className="hint-text photo-add-hint">
            {S.limitHint}
          </span>
        )}
      </div>
      {/* No capture attribute: a phone offers both the camera and the library (AC-01). */}
      <input
        ref={inputRef}
        type="file"
        accept="image/*"
        multiple
        hidden
        aria-label="Choose photos"
        data-testid="photo-file-input"
        onChange={(e) => picked(e.target.files)}
      />
      {unsupported && (
        <div className="banner banner-warn photo-add-warn" role="alert">
          {S.cannotCheck}
        </div>
      )}
      {batch &&
        createPortal(
          <PhotoEditor reportId={reportId} files={batch.files} skipped={batch.skipped} existingCount={batch.existing} onClose={closed} />,
          document.body,
        )}
    </div>
  );
}
