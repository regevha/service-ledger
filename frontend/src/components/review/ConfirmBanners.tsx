/** Asks before a finalized report is opened for changes. */
export function EditConfirm({ onEdit, onClose }: { onEdit: () => void; onClose: () => void }) {
  return (
    <div
      className="banner banner-warn"
      id="edit-confirm"
      role="alertdialog"
      aria-label="Edit a finalized report"
      onKeyDown={(e) => e.key === 'Escape' && onClose()}
    >
      <span>This report is finalized. Changes you save replace the finalized values.</span>{' '}
      <button
        type="button"
        className="btn small"
        autoFocus
        onClick={() => {
          onEdit();
        }}
      >
        Edit anyway
      </button>
      <button type="button" className="btn small" onClick={() => onClose()}>
        Cancel
      </button>
    </div>
  );
}
