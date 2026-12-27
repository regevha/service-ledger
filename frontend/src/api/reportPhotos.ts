import { API_BASE, apiFetch } from './http';
import type { ReportPhoto } from './types';

// ---------- Report photos (docs/features/report-photos/API.md) ----------
// Every call answers 404 "Not found" while photos are switched off (report_photos_enabled false).

/** The report's photos in the order they were added. */
export function listPhotos(reportId: string): Promise<ReportPhoto[]> {
  return apiFetch(`/reports/${reportId}/photos`);
}

/**
 * Adds one photo. The body is the JPEG itself, not a form (API.md: no temporary file on the
 * server). Send only the canvas the person saved in the editor: faces and their boxes blurred,
 * cropped, re-encoded (AC-03, AC-11, AC-17). The caption is set afterwards with setPhotoCaption.
 */
export function uploadPhoto(reportId: string, jpeg: Blob): Promise<ReportPhoto> {
  return apiFetch(`/reports/${reportId}/photos`, { method: 'POST', body: jpeg, headers: { 'Content-Type': 'image/jpeg' } });
}

/** Sets the caption (trimmed and scrubbed by the server); null or an empty string removes it. */
export function setPhotoCaption(reportId: string, photoId: string, caption: string | null): Promise<ReportPhoto> {
  return apiFetch(`/reports/${reportId}/photos/${photoId}`, { method: 'PATCH', body: JSON.stringify({ caption }) });
}

/** Deletes the photo and its thumbnail for good. */
export function deletePhoto(reportId: string, photoId: string): Promise<void> {
  return apiFetch(`/reports/${reportId}/photos/${photoId}`, { method: 'DELETE' });
}

// Links, not fetches (like attachmentFileUrl): an <img src> or a download link.

/** The stored photo; `download` asks for it as a file named by the server (AC-20). */
export function photoFileUrl(photoId: string, opts: { download?: boolean } = {}): string {
  return `${API_BASE}/report-photos/${photoId}/file${opts.download ? '?download=true' : ''}`;
}

/** The 320 px thumbnail. */
export function photoThumbnailUrl(photoId: string): string {
  return `${API_BASE}/report-photos/${photoId}/thumbnail`;
}
