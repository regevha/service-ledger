import { useRef, useState } from 'react';
import { ACCEPTED_TYPES, dropProblem, type IntakeChoice } from '../../uploadFiles';
import { useMediaQuery } from '../../hooks/useMediaQuery';

export function IntakeScreen({
  files,
  setFiles,
  onStart,
  onSelectFiles,
  queueHostRef,
  queueHasItems,
}: {
  files: File[];
  setFiles: (f: File[]) => void;
  onStart: () => void;
  onSelectFiles: (files: File[]) => IntakeChoice;
  queueHostRef: (host: HTMLDivElement | null) => void;
  queueHasItems: boolean;
}) {
  const file = files[0] ?? null;
  const compactPicker = queueHasItems && !file;
  const chosenLabel = files.length > 1 ? `${files.length} photos — one report` : file?.name;
  const [dragging, setDragging] = useState(false);
  const [dropError, setDropError] = useState<string | null>(null);

  const phone = useMediaQuery('(max-width: 620px)');
  const browseRef = useRef<HTMLInputElement>(null);
  const cameraMode = useRef(false);
  // Photos taken one after another are the pages of one report: each new one joins the ones already chosen.
  const addPhotos = (picked: File[]) => {
    const kept = files.length > 0 && files.every((f) => f.type.startsWith('image/')) ? files : [];
    const next = [...kept, ...picked];
    const problem = next.length > 1 ? dropProblem(next) : null;
    setDropError(problem);
    if (!problem) setFiles(next);
  };
  const select = (picked: File[]) => {
    const result = onSelectFiles(picked);
    setDropError(result.kind === 'problem' ? (file ? result.message + ' Keeping ' + chosenLabel + '.' : result.message) : null);
    if (result.kind === 'single') setFiles(picked);
    if (result.kind === 'batch') setFiles([]);
  };
  const hasFiles = (e: React.DragEvent) => Array.from(e.dataTransfer.types).includes('Files');

  return (
    <div className={compactPicker ? "section intake-queue-layout" : "section"}>
      <div className="intake-head">
        <h2 className="intake-heading">{compactPicker ? "Upload queue" : "Add service reports"}</h2>
        {/* The button sits at the top on every screen size, so it is in view without scrolling.
            It stays disabled until a file is chosen. */}
        {(!queueHasItems || file) && <button className="btn primary intake-head-cta" disabled={!file} onClick={onStart}>
          Upload &amp; classify
        </button>}
      </div>

      <label
        data-testid="intake-dropzone"
        className={`dropzone${compactPicker ? ' dropzone-compact' : ''}${dragging ? ' dragging' : ''}`}
        onDragEnter={(e) => {
          if (!hasFiles(e)) return;
          e.preventDefault();
          setDragging(true);
        }}
        onDragOver={(e) => {
          if (!hasFiles(e)) return;
          e.preventDefault(); // without this the browser refuses the drop
          e.dataTransfer.dropEffect = 'copy';
          setDragging(true);
        }}
        onDragLeave={(e) => {
          // Moving over the icon or text inside the box also fires this; only a real exit counts.
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
        }}
        onDrop={(e) => {
          if (!hasFiles(e)) return;
          e.preventDefault();
          setDragging(false);
          select(Array.from(e.dataTransfer.files));
        }}
      >
        {!compactPicker &&         <div className="icon">📄</div>}
        <div className="primary">
          {dragging ? 'Drop files here' : compactPicker ? 'Add files' : file ? chosenLabel : phone ? 'Take a photo or choose files' : 'Choose or drop service reports'}
        </div>
        {compactPicker && !dragging && <div className="secondary dropzone-batch-hint">Drop or choose files to start reading.</div>}
        {!compactPicker && !dragging && !file && <div className="secondary">Several PDFs start reading immediately, one report per PDF. Choose photos of one report together.</div>}
        <input
          type="file"
          multiple
          data-testid="intake-file-input"
          accept={ACCEPTED_TYPES.join(',')}
          // Visually hidden, not display:none, so the keyboard can reach it (Enter or Space opens the picker).
          className="sr-only"
          aria-label={compactPicker ? "Add more service report files" : "Choose service report files"}
          ref={browseRef}
          onChange={(e) => {
            setDropError(null);
            const picked = Array.from(e.target.files ?? []);
            if (cameraMode.current) {
              cameraMode.current = false;
              addPhotos(picked);
              e.target.value = '';
              return;
            }
            if (picked.length > 0) select(picked);
            e.target.value = '';
          }}
        />
      </label>
      {phone && !compactPicker && (
        <div className="phone-pick" data-testid="intake-phone-pick">
          <button
            type="button"
            className="btn primary"
            data-testid="intake-take-photo"
            onClick={() => {
              // The one file input is reused: with `capture` set the phone opens the camera instead of the picker.
              const input = browseRef.current;
              if (!input) return;
              cameraMode.current = true;
              input.setAttribute('capture', 'environment');
              input.click();
              input.removeAttribute('capture');
            }}
          >
            Take photo
          </button>
          <button type="button" className="btn" onClick={() => {
              cameraMode.current = false;
              browseRef.current?.click();
            }}>
            Browse files
          </button>
        </div>
      )}
      {dropError && (
        <div className="drop-error" role="alert" data-testid="intake-drop-error">
          {dropError}
        </div>
      )}

      <div className="intake-queue-content" ref={queueHostRef} />
      {!queueHasItems && <div className="intake-info">
        <p className="hint-text">Accepted files: PDF, HTML (one at a time), PNG, JPEG, GIF, and WebP.</p>
        <aside className="next-card" data-testid="intake-next-card" aria-label="What happens next">
          <div className="next-card-title">What happens next</div>
          <ol>
            <li>
              <strong>We read the document.</strong>
            </li>
            <li>
              <strong>Confirm the instrument and report type.</strong>
            </li>
            <li>
              <strong>Review the extracted details</strong> against the original, then finalize.
            </li>
          </ol>
        </aside>
      </div>}
    </div>
  );
}
