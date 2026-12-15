// Issue #476, option (a): when the connection drops during intake, say what happens instead of the
// developer message about the backend. Wording only: nothing pauses or resumes by itself.

/** True for the error the API layer throws when a request never reached the server (offline, server down). */
export function isUnreachable(message: string): boolean {
  return /Could not reach the backend/i.test(message);
}

function lead(online: boolean): string {
  return online ? 'The server cannot be reached.' : "You're offline.";
}

/** New report: the draft is on the server, and the step that was running may still finish there. */
export function intakeConnectionLost(online: boolean): string {
  return `${lead(online)} The report may keep reading on the server. When you're back online, press Try again, or look for it later in Reports.`;
}

/** Several PDFs: the file that was being read stopped; the others carry on or stop the same way. */
export function batchConnectionLost(online: boolean): string {
  return `${lead(online)} This file stopped. Press Try again when you're back online.`;
}

/** Several PDFs: the browser drives each file's steps, so leaving the page stops the unfinished ones. */
export const BATCH_KEEP_TAB_OPEN = 'Keep this tab open until every file is read. Closing or reloading it stops the files that are not finished.';

/** The browser's own view of the connection; true where the browser cannot tell. */
export function browserOnline(): boolean {
  return typeof navigator === 'undefined' || navigator.onLine !== false;
}
