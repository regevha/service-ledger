import { ReportPicker } from '../ReportPicker';

export function IntakeScreen({ files, setFiles, onStart, onOpenBatch, onBatchFiles, queueCount = 0 }: {
  files: File[];
  setFiles: (files: File[]) => void;
  onStart: () => void;
  onOpenBatch?: () => void;
  onBatchFiles?: (files: File[]) => void;
  queueCount?: number;
}) {
  function choose(picked: File[]) {
    if (picked.length > 1 && onBatchFiles) onBatchFiles(picked);
    else setFiles(picked);
  }
  return <section className="section intake-upload">
    <div className="intake-upload-header">
      <h2 className="intake-heading">New report</h2>
      {onOpenBatch && queueCount > 0 &&
        <button type="button" className="btn" data-testid="open-batch" onClick={onOpenBatch}>Queue ({queueCount})</button>}
    </div>
    <ReportPicker location="intake" files={files} onChoose={choose} onCamera={picked => choose([...files, ...picked])} />
    {files.length > 0 && <div className="intake-upload-actions">
      <button type="button" className="btn" onClick={() => setFiles([])}>Clear selection</button>
      <button type="button" className="btn primary" data-testid="intake-upload" onClick={onStart}>Upload</button>
    </div>}
  </section>;
}
