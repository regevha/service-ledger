import { useSyncExternalStore } from 'react';
import { apiFetch } from './http';
import type { AppConfig } from './types';
import { photosEnabled } from '../photoStrip';

// ---------- App config ----------

export function getAppConfig(): Promise<AppConfig> {
  return apiFetch('/config');
}

// ---------- Report photos switch (report photos AC-27a) ----------
// Screens that show photos (the report page, the report history, the reports list rows, the
// instrument delete confirm) read the switch from here, so /config is asked once for all of them.
// Null until known: nothing about photos is shown before the answer, so a site with photos off
// never shows a button, strip or count, not even for a moment. A failed request leaves it null
// (photos stay hidden) and the next screen that needs it asks again.

let photosSwitch: boolean | null = null;
let photosSwitchRequest: Promise<void> | null = null;
const photosSwitchListeners = new Set<() => void>();

/** The switch as known now: true or false from /config, null while not known. */
export function reportPhotosEnabledNow(): boolean | null {
  return photosSwitch;
}

function loadReportPhotosSwitch(): void {
  if (photosSwitch !== null || photosSwitchRequest) return;
  photosSwitchRequest = getAppConfig()
    .then(
      (config) => {
        // Only an explicit false turns photos off: an older backend without the field reads as on.
        photosSwitch = photosEnabled(config);
        for (const fn of photosSwitchListeners) fn();
      },
      () => {},
    )
    .finally(() => {
      photosSwitchRequest = null;
    });
}

/** For useSyncExternalStore: asks /config once if the switch is not known yet. */
export function subscribeReportPhotosEnabled(fn: () => void): () => void {
  photosSwitchListeners.add(fn);
  loadReportPhotosSwitch();
  return () => {
    photosSwitchListeners.delete(fn);
  };
}

/** The switch for a component: true or false from /config, null while not known (show nothing about photos). */
export function useReportPhotosEnabled(): boolean | null {
  return useSyncExternalStore(subscribeReportPhotosEnabled, reportPhotosEnabledNow, () => null);
}
