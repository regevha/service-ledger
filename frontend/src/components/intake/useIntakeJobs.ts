import { useEffect, useRef, useState } from 'react';
import { ApiError, PollAborted, cancelExtractionJob, deleteReport, pollExtractionJob } from '../../api';

/** How long a job may sit unstarted before the screen says the reader may not be running. */
export const NOT_STARTED_AFTER_MS = 30_000;
/** How long a reading may run before the screen says it is still reading (the usual reading takes 10 to 60 seconds). */
export const SLOW_AFTER_MS = 90_000;
/**
 * How long a reading may run before the screen stops promising to move on by itself: a run that died with no
 * reader left to notice stays "reading" on the server, so past this the screen says whom to ask.
 */
export const LONG_AFTER_MS = 300_000;

/**
 * What the working screen says about the job it waits on: null while all is as usual, 'slow' once a
 * reading has run past SLOW_AFTER_MS, 'long' once it has run past LONG_AFTER_MS, 'not-started' while no
 * reader has picked the job up after NOT_STARTED_AFTER_MS (the job is still queued).
 */
export type JobWait = 'slow' | 'long' | 'not-started' | null;

/**
 * The job and draft bookkeeping behind the intake wizard's cancel button: which job and draft the
 * current attempt owns, whether it was cancelled, and how to wait for / resume / forget a job.
 * Pure move out of IntakeFlow; the refs are returned as-is so the container's steps use them
 * exactly as before.
 */
export function useIntakeJobs(preserveReportId?: string) {
  // Cancel: set once the person presses it (or the screen goes away). Every step checks it, so a
  // step that is still in flight neither goes on to the next one nor shows an error.
  const cancelledRef = useRef(false);
  const abortRef = useRef<AbortController>(new AbortController());
  // The job the screen is waiting on, so Cancel can stop it.
  const jobIdRef = useRef<string | null>(null);
  // The draft report this attempt created, and whether Cancel (rather than leaving the screen) asked
  // for it to be removed.
  const draftIdRef = useRef<string | null>(null);
  const discardDraftRef = useRef(false);
  // Remove a draft, trying again a few times: a delete that arrives while the upload is still being
  // stored can be refused once. A draft that is already gone counts as removed.
  async function discardDraft(reportId: string) {
    if (reportId === preserveReportId) return;
    for (let attempt = 0; attempt < 5; attempt++) {
      try {
        await deleteReport(reportId);
        break;
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) break;
        await new Promise((resolve) => setTimeout(resolve, 400));
      }
    }
    if (draftIdRef.current === reportId) draftIdRef.current = null;
  }
  useEffect(() => {
    cancelledRef.current = false;
    abortRef.current = new AbortController();
    return () => {
      cancelledRef.current = true;
      abortRef.current.abort();
    };
  }, []);

  // A job that was submitted but not seen to finish (the wait ran out). "Try again" goes back to
  // waiting for that same job rather than submitting a second one, which would read the scan twice.
  const submittedJobs = useRef(new Map<string, string>());
  const submittingJobs = useRef(new Map<string, Promise<{ id: string }>>());
  async function submitOrResume(key: string, submit: () => Promise<{ id: string }>): Promise<{ id: string }> {
    const earlier = submittedJobs.current.get(key);
    if (earlier) return { id: earlier };
    const inFlight = submittingJobs.current.get(key);
    if (inFlight) return inFlight;
    const pending = submit().then((job) => {
      submittedJobs.current.set(key, job.id);
      return job;
    }).finally(() => { submittingJobs.current.delete(key); });
    submittingJobs.current.set(key, pending);
    return pending;
  }
  function forgetJob(jobId: string) {
    for (const [key, id] of submittedJobs.current) if (id === jobId) submittedJobs.current.delete(key);
  }

  const [jobWait, setJobWait] = useState<JobWait>(null);

  // Wait for a job, remembering which one so Cancel can stop it. Returns only if the screen was
  // not cancelled meanwhile; otherwise it throws and the step ends quietly (see attempt).
  // There is no time limit: a slow reading is waited for (the screen says it is still reading and moves
  // on by itself), Cancel stops the wait, and a reading whose run died is failed by the server. A run that
  // died with no reader left stays "reading", so after LONG_AFTER_MS the screen says whom to ask instead.
  async function pollJob(jobId: string) {
    if (cancelledRef.current) {
      // Cancel was pressed while this job was being submitted, before it could be stopped by id.
      if (!preserveReportId) void cancelExtractionJob(jobId).catch(() => undefined);
      throw new PollAborted();
    }
    jobIdRef.current = jobId;
    // When this wait started; a fresh start after a prompt was read (below).
    const waitStart = { at: Date.now() };
    try {
      const job = await pollExtractionJob(jobId, {
        timeoutMs: Infinity,
        slowIntervalMs: 2000,
        signal: abortRef.current.signal,
        onPoll: (current) => {
          // The person reading a prompt before it is sent (debug) is not the reader being slow.
          if (current.status === 'awaiting_approval') waitStart.at = Date.now();
          const waited = Date.now() - waitStart.at;
          const running = current.status !== 'pending' && current.status !== 'awaiting_approval';
          setJobWait(
            current.status === 'pending' && waited >= NOT_STARTED_AFTER_MS
              ? 'not-started'
              : running && waited >= LONG_AFTER_MS
                ? 'long'
                : running && waited >= SLOW_AFTER_MS
                  ? 'slow'
                  : null
          );
        },
      });
      if (cancelledRef.current) throw new PollAborted();
      forgetJob(jobId); // it finished, one way or the other; the next attempt starts a new one
      return job;
    } catch (e) {
      // The job is gone (its report was deleted, say): waiting for it again would never end.
      if (e instanceof ApiError && e.status === 404) forgetJob(jobId);
      throw e;
    } finally {
      if (jobIdRef.current === jobId) jobIdRef.current = null;
      setJobWait(null);
    }
  }

  return {
    cancelledRef,
    abortRef,
    jobIdRef,
    draftIdRef,
    discardDraftRef,
    submittedJobs,
    discardDraft,
    submitOrResume,
    forgetJob,
    pollJob,
    jobWait,
  };
}
