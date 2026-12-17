import { summarize, type BatchItem } from './batchState';

/** Treat the saved report as finalized immediately, before the batch list rerenders. */
export function batchCompletion(items: BatchItem[], reportId: string) {
  const saved = items.find((item) => item.reportId === reportId);
  if (!saved) return null;

  const otherItems = items.filter((item) => item.id !== saved.id);
  const counts = summarize(otherItems);
  return {
    finalized: counts.approved + 1,
    remaining: counts.total - counts.approved,
    working: counts.working,
    needsAttention: otherItems.filter(({ state }) => state === 'failed' || state === 'attention').length,
    duplicates: otherItems.filter(({ state }) => state === 'duplicate').length,
    nextReportId: otherItems.find((item) => item.state === 'ready' && item.reportId)?.reportId ??
      otherItems.find(item => item.state === 'attention' && item.resume && item.reportId)?.reportId,
  };
}

const queueKey = 'serviceledger.readyBatch.v1';

// Keep only IDs and workflow state. Local files and document text stay out of storage.
export function rememberQueue(items: BatchItem[]) {
  try {
    const rows = items.map(({ reportId, state, resume, classificationJobId, existingReportId }) => {
      if (state === 'duplicate' && existingReportId) return { state, existingReportId };
      if (reportId && (state === 'ready' || state === 'approved')) return { state, reportId };
      if (reportId && state === 'attention' && resume) return { state, reportId, resume, classificationJobId };
      if (reportId && ['language', 'identifying', 'reading', 'uploading'].includes(state)) {
        return { state: 'attention', reportId, resume: 'interrupted' };
      }
      // Preserve the position of local files without storing names or document bytes.
      return { state: 'failed' };
    });
    if (rows.some(row => row.state !== 'approved')) sessionStorage.setItem(queueKey, JSON.stringify(rows));
    else sessionStorage.removeItem(queueKey);
  } catch { /* Storage is optional. Review edits are saved by the API. */ }
}

const validId = (id: unknown): id is string =>
  typeof id === 'string' && /^[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}$/i.test(id);

export function restoreQueue(): BatchItem[] {
  try {
    const rows: unknown = JSON.parse(sessionStorage.getItem(queueKey) ?? '[]');
    if (!Array.isArray(rows) || rows.length > 30) return [];
    const items: BatchItem[] = [];
    for (const row of rows) {
      const id = items.length + 1;
      if (row.state === 'failed') {
        items.push({ id, state: 'failed', message: 'File unavailable after refresh. Remove this row and select the file again.' });
      } else if (row.state === 'duplicate' && validId(row.existingReportId)) {
        items.push({ id, state: 'duplicate', existingReportId: row.existingReportId });
      } else if (validId(row.reportId) && (row.state === 'ready' || row.state === 'approved')) {
        items.push({ id, state: row.state, reportId: row.reportId });
      } else if (validId(row.reportId) && row.state === 'attention' &&
        ['translation', 'classification', 'interrupted'].includes(row.resume) &&
        (row.classificationJobId === undefined || validId(row.classificationJobId))) {
        items.push({ id, state: 'attention', reportId: row.reportId, resume: row.resume, classificationJobId: row.classificationJobId });
      } else return [];
    }
    return items;
  } catch { return []; }
}
