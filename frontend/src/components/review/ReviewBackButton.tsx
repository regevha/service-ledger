import './reviewHeader.css';

export function ReviewBackButton({ label, onClick, className = '', testId }: {
  label: string;
  onClick: () => void;
  className?: string;
  testId?: string;
}) {
  return (
    <button type="button" className={`btn review-icon-button ${className}`}
      aria-label={label} title={label} data-testid={testId} onClick={onClick}>
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M20 12H4m7-7-7 7 7 7" />
      </svg>
    </button>
  );
}
