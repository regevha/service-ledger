import { API_BASE, apiFetch, apiRequest } from './http';
import type { components } from '../generated/api-schema';
import type { ExtractionJob, ReportSource, ReportStatus } from './types';

export type EmailIntakeStatus = components['schemas']['EmailIntakeStatusOut'];
export type EmailCheck = components['schemas']['EmailCheckOut'];
export type AutomaticPollingChange = components['schemas']['AutomaticPollingChange'];
export type AllowedSender = components['schemas']['AllowedSenderOut'];
export type HeldFile = components['schemas']['HeldFileOut'];
export interface EmailLogRow {
  id: string;
  received_at: string;
  outcome: string;
  reason: string | null;
  file_count: number;
  files_loaded: number;
  files_held: number;
  files_refused: number;
  files_skipped: number;
  sender_address: string | null;
  sender_label: string | null;
  reply_status: string;
}
export interface IntakeState {
  report_id: string;
  status: ReportStatus;
  attachment_id: string | null;
  translation_status: string | null;
  translation_required: boolean;
  latest_jobs: Record<'translate' | 'classify' | 'extract', ExtractionJob | null>;
  source: ReportSource | null;
}
const base = '/email-intake';
export const getEmailIntakeStatus = () => apiFetch<EmailIntakeStatus>(`${base}/status`);
export const updateAutomaticPolling = (settings: AutomaticPollingChange) =>
  apiFetch<EmailIntakeStatus>(`${base}/automatic-polling`, { method: 'PUT', body: JSON.stringify(settings) });
export const pollEmailIntake = () => apiFetch<components['schemas']['EmailPollResult']>(`${base}/poll`, { method: 'POST' });
export const listAllowedSenders = () => apiFetch<AllowedSender[]>(`${base}/allowed-senders`);
export const addAllowedSender = (body: components['schemas']['AllowedSenderCreate']) =>
  apiFetch<AllowedSender>(`${base}/allowed-senders`, { method: 'POST', body: JSON.stringify(body) });
export const changeAllowedSender = (id: string, body: components['schemas']['AllowedSenderChange']) =>
  apiFetch<AllowedSender>(`${base}/allowed-senders/${id}`, { method: 'PATCH', body: JSON.stringify(body) });
export const removeAllowedSender = (id: string) => apiFetch<void>(`${base}/allowed-senders/${id}`, { method: 'DELETE' });
export const listHeldFiles = () => apiFetch<HeldFile[]>(`${base}/held`);
export const heldFileUrl = (id: string) => `${API_BASE}${base}/held/${id}/file?inline=1`;
export async function getHeldPreview(id: string, page: number, signal: AbortSignal) {
  const response = await apiRequest(`${base}/held/${id}/pages/${page}`, { signal });
  const key = response.headers.get('X-Held-Preview-Key');
  if (!key || !response.headers.get('Content-Type')?.startsWith('image/png')) {
    throw new Error('Invalid PDF preview response');
  }
  return { image: await response.blob(), key };
}
export const releaseHeldFile = (id: string, previewKey: string) =>
  apiFetch<components['schemas']['ReleaseOut']>(`${base}/held/${id}/release`, {
    method: 'POST', body: JSON.stringify({ preview_key: previewKey }),
  });
export const deleteHeldFile = (id: string) => apiFetch<void>(`${base}/held/${id}`, { method: 'DELETE' });
export const getEmailLog = (offset: number) => apiFetch<{ items: EmailLogRow[]; total: number }>(`${base}/log?limit=50&offset=${offset}`);
export const getIntakeState = (id: string) => apiFetch<IntakeState>(`/reports/${id}/intake-state`);
