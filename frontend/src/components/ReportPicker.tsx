import { useEffect, useEffectEvent, useRef, useState } from 'react';
import { useMediaQuery } from '../hooks/useMediaQuery';
import { ACCEPTED_TYPES, dropProblem, isPhoto } from '../uploadFiles';
import './intake/IntakeScreen.css';

export function ReportPicker({ location, files = [], onChoose, onCamera = onChoose, disabled = false }: {
  location: 'home' | 'intake' | 'batch';
  files?: File[];
  onChoose: (files: File[]) => void;
  onCamera?: (files: File[]) => void;
  disabled?: boolean;
}) {
  const phone = useMediaQuery('(max-width: 620px)');
  const input = useRef<HTMLInputElement>(null);
  const camera = useRef<HTMLInputElement>(null);
  const root = useRef<HTMLDivElement>(null);
  const [dragging, setDragging] = useState(false);
  const [problemForFile, setProblem] = useState<{ file?: File; message: string } | null>(null);
  const error = problemForFile?.file === files[0] ? problemForFile?.message : null;
  const selected = files.length > 1 ? `${files.length} photos · one report` : files[0]?.name;
  function choose(picked: File[], capture = false) {
    if (!picked.length || disabled) return;
    const problem = capture && !isPhoto(picked[0]) ? 'Choose a photo.' : dropProblem(picked);
    setProblem(problem ? { file: files[0], message: problem } : null);
    if (!problem) (capture ? onCamera : onChoose)(picked);
  }
  const receive = useEffectEvent((picked: File[]) => choose(picked));
  useEffect(() => {
    if (disabled) return;
    const accepts = (e: DragEvent) => root.current?.getClientRects().length &&
      !document.querySelector('dialog:modal') && Array.from(e.dataTransfer?.types ?? []).includes('Files');
    function over(e: DragEvent) {
      if (!accepts(e)) return;
      e.preventDefault();
      setDragging(true);
    }
    function leave(e: DragEvent) {
      if (!e.relatedTarget) setDragging(false);
    }
    function drop(e: DragEvent) {
      setDragging(false);
      if (!accepts(e)) return;
      e.preventDefault();
      receive(Array.from(e.dataTransfer?.files ?? []));
    }
    window.addEventListener('dragover', over);
    window.addEventListener('dragenter', over);
    window.addEventListener('dragleave', leave);
    window.addEventListener('drop', drop);
    return () => {
      window.removeEventListener('dragover', over);
      window.removeEventListener('dragenter', over);
      window.removeEventListener('dragleave', leave);
      window.removeEventListener('drop', drop);
    };
  }, [disabled]);

  const home = location === 'home';
  const label = home ? 'Upload reports' : location === 'batch' ? 'Add files' : 'Choose files';
  return <div className="report-picker" ref={root}>
    <button type="button" className={'report-target' + (dragging ? ' dragging' : '')}
      data-testid={home ? 'home-drop' : location === 'batch' ? 'batch-drop' : 'intake-dropzone'}
      disabled={disabled} onClick={() => input.current?.click()}>
      <svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <path d="M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5" />
      </svg>
      <span>
        <strong aria-live="polite">{dragging ? 'Drop files anywhere' : selected || label}</strong>
        <small>{selected ? 'Choose different files' : 'PDF, HTML or images'}{!phone && ' · Drop anywhere'}</small>
      </span>
    </button>
    <input ref={input} type="file" multiple hidden accept={ACCEPTED_TYPES.join(',')}
      data-testid={home ? 'home-file-input' : location === 'batch' ? 'batch-input' : 'intake-file-input'}
      onChange={e => { choose(Array.from(e.target.files ?? [])); e.target.value = ''; }} />
    {phone && files.every(isPhoto) && <>
      <button type="button" className="btn report-camera" data-testid={location + '-take-photo'}
        disabled={disabled} onClick={() => camera.current?.click()}>
        <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
          <path d="M4 7h4l2-3h4l2 3h4a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1z"/><circle cx="12" cy="13" r="4"/>
        </svg>
        {selected ? 'Add photo' : 'Take photo'}
      </button>
      <input hidden type="file" accept="image/*" capture="environment" ref={camera}
        onChange={e => { choose(Array.from(e.target.files ?? []), true); e.target.value = ''; }} />
    </>}
    {error && <div role="alert" className="drop-error" data-testid="intake-drop-error">{error}</div>}
  </div>;
}
