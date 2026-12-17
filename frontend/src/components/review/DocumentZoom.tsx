import './documentZoom.css';

export function DocumentZoom({ zoom, min, max, step, onZoom, onFitPage }: {
  zoom: number;
  min: number;
  max: number;
  step: number;
  onZoom: (zoom: number) => void;
  onFitPage: () => void;
}) {
  const percent = Math.round(zoom * 100);
  return (
    <div className="document-zoom" role="group" aria-label="Document zoom">
      <button type="button" className="btn small" aria-label="Zoom out"
        onClick={() => onZoom(zoom - step)} disabled={zoom <= min}>−</button>
      <div className="document-zoom-choice">
        <output aria-label="Zoom level">{percent}%</output>
        <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor"
          strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="m4 6 4 4 4-4" />
        </svg>
        <select aria-label={`Zoom preset, current zoom ${percent}%`} value="" onChange={(event) => {
          if (event.target.value === 'page') onFitPage();
          else if (event.target.value) onZoom(Number(event.target.value));
        }}>
          <option value="" hidden>{percent}%</option>
          <option value={min}>Fit width</option>
          <option value="page">Fit page</option>
          <option value="1.5">150%</option>
          <option value="2">200%</option>
        </select>
      </div>
      <button type="button" className="btn small" aria-label="Zoom in"
        onClick={() => onZoom(zoom <= min ? min + step : zoom + step)} disabled={zoom >= max}>+</button>
    </div>
  );
}
