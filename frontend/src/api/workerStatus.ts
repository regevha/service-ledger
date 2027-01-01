import { apiFetch } from './http';
import type { components } from '../generated/api-schema';

/** GET /admin/worker-status: the uptime of the always-on worker, for the red notice on the Admin screen. */
export type WorkerStatus = components['schemas']['WorkerStatus'];

export const getWorkerStatus = () => apiFetch<WorkerStatus>('/admin/worker-status');

/**
 * Whole hours to show in the notice, or null when nothing should be shown: on-demand mode, no live
 * always-on worker, or an uptime that is not above the threshold. The server decides (`warning`); the
 * hours are only for the wording.
 */
export function alwaysOnWarningHours(status: WorkerStatus | null): number | null {
  if (!status || status.mode !== 'always_on' || !status.warning || status.always_on_uptime_hours == null) return null;
  return Math.max(Math.floor(status.always_on_uptime_hours), 0);
}
