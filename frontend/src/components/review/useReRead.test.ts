// @vitest-environment jsdom
// Re-read this document (#643): the steps, with the API mocked. Invented data only.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import type { ExtractionJob, Translation } from '../../api';

const api = vi.hoisted(() => ({
  getTranslation: vi.fn(),
  translateAttachment: vi.fn(),
  extractAttachment: vi.fn(),
  pollExtractionJob: vi.fn(),
  acceptTranslation: vi.fn(),
  discardTranslation: vi.fn(),
  cancelExtractionJob: vi.fn(),
  applyRereadFields: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => ({ ...(await importOriginal<typeof import('../../api')>()), ...api }));

const { useReRead } = await import('./useReRead');
const { ApiError, PollAborted } = await import('../../api');

const job = (id: string, extra: Partial<ExtractionJob> = {}): ExtractionJob =>
  ({ id, attachment_id: 'att-1', kind: 'extract', status: 'succeeded', classification: null, field_confidences: null, error_message: null, started_at: null, completed_at: null, ...extra }) as ExtractionJob;
const translation = (status: Translation['status'], id = 'tr-1'): Translation => ({ id, attachment_id: 'att-1', status }) as Translation;
const PREVIEW_JOB = job('ex-1', { preview: { fields: { notes: 'New' }, report_date: null } });

beforeEach(() => {
  Object.values(api).forEach((m) => m.mockReset());
  api.cancelExtractionJob.mockResolvedValue(job('x'));
  api.discardTranslation.mockResolvedValue(translation('superseded'));
  api.acceptTranslation.mockResolvedValue(translation('accepted'));
  api.extractAttachment.mockResolvedValue(job('ex-1', { status: 'pending' }));
  api.pollExtractionJob.mockImplementation(async (id: string) => (id === 'ex-1' ? PREVIEW_JOB : job(id)));
});
afterEach(cleanup);

function setup() {
  const onApplied = vi.fn();
  const hook = renderHook(() => useReRead({ attachmentId: 'att-1', onApplied }));
  return { ...hook, onApplied };
}

describe('useReRead', () => {
  it('with no translation it reads the fields as a preview and shows the comparison', async () => {
    api.getTranslation.mockRejectedValue(new ApiError(404, 'No translation'));
    const { result } = setup();
    await act(() => result.current.start());
    expect(api.translateAttachment).not.toHaveBeenCalled();
    expect(api.extractAttachment).toHaveBeenCalledWith('att-1', { preview: true });
    expect(result.current.phase.step).toBe('compare');
  });

  it('with an accepted translation it translates again first and waits for its review', async () => {
    api.getTranslation.mockResolvedValueOnce(translation('accepted')).mockResolvedValueOnce(translation('pending_review', 'tr-2'));
    api.translateAttachment.mockResolvedValue(job('tj-1', { kind: 'translate' }));
    const { result } = setup();
    await act(() => result.current.start());
    expect(api.translateAttachment).toHaveBeenCalledWith('att-1', [], { reread: true });
    expect(result.current.phase.step).toBe('translation');
    expect(api.extractAttachment).not.toHaveBeenCalled();
  });

  it('accepting the new translation goes on to read the fields', async () => {
    api.getTranslation.mockResolvedValueOnce(translation('accepted')).mockResolvedValueOnce(translation('pending_review', 'tr-2'));
    api.translateAttachment.mockResolvedValue(job('tj-1', { kind: 'translate' }));
    const { result } = setup();
    await act(() => result.current.start());
    await act(() => result.current.acceptNewTranslation('Edited text'));
    expect(api.acceptTranslation).toHaveBeenCalledWith('tr-2', 'Edited text');
    expect(result.current.phase.step).toBe('compare');
  });

  it('when the new translation changes nothing in force (not Hebrew), it goes straight to the fields', async () => {
    api.getTranslation.mockResolvedValueOnce(translation('accepted')).mockResolvedValueOnce(translation('accepted'));
    api.translateAttachment.mockResolvedValue(job('tj-1', { kind: 'translate' }));
    const { result } = setup();
    await act(() => result.current.start());
    expect(result.current.phase.step).toBe('compare');
  });

  it('a new translation left waiting by an earlier re-read is shown first, without translating again', async () => {
    api.getTranslation.mockResolvedValue(translation('pending_review', 'tr-9'));
    const { result } = setup();
    await act(() => result.current.start());
    expect(api.translateAttachment).not.toHaveBeenCalled();
    expect(result.current.phase.step).toBe('translation');
  });

  it('discarding the new translation keeps the earlier one and reads the fields', async () => {
    api.getTranslation.mockResolvedValue(translation('pending_review', 'tr-9'));
    const { result } = setup();
    await act(() => result.current.start());
    await act(() => result.current.discardNewTranslation());
    expect(api.discardTranslation).toHaveBeenCalledWith('tr-9');
    expect(result.current.phase.step).toBe('compare');
  });

  it('Cancel while the new translation waits for review discards it and changes nothing else', async () => {
    api.getTranslation.mockResolvedValue(translation('pending_review', 'tr-9'));
    const { result } = setup();
    await act(() => result.current.start());
    act(() => result.current.cancel());
    expect(api.discardTranslation).toHaveBeenCalledWith('tr-9');
    expect(api.applyRereadFields).not.toHaveBeenCalled();
    expect(result.current.phase.step).toBe('idle');
  });

  it('Cancel while a job runs cancels it and stops waiting', async () => {
    api.getTranslation.mockRejectedValue(new ApiError(404, 'none'));
    let release: (j: ExtractionJob) => void = () => {};
    api.pollExtractionJob.mockImplementation((_id: string, opts: { signal: AbortSignal }) => new Promise<ExtractionJob>((resolve, reject) => {
      release = resolve;
      opts.signal.addEventListener('abort', () => reject(new PollAborted()));
    }));
    const { result } = setup();
    let started: Promise<void> = Promise.resolve();
    act(() => { started = result.current.start(); });
    await waitFor(() => expect(api.pollExtractionJob).toHaveBeenCalled());
    expect(result.current.phase).toEqual({ step: 'working', what: 'reading' });
    act(() => result.current.cancel());
    await act(async () => { await started; });
    expect(api.cancelExtractionJob).toHaveBeenCalledWith('ex-1');
    expect(result.current.phase.step).toBe('idle');
    release(PREVIEW_JOB);
  });

  it('a refused or failed job shows its message', async () => {
    api.getTranslation.mockRejectedValue(new ApiError(404, 'none'));
    api.extractAttachment.mockRejectedValue(new ApiError(409, 'This document is already being read. Wait for it to finish.'));
    const { result } = setup();
    await act(() => result.current.start());
    expect(result.current.phase).toEqual({ step: 'error', message: 'This document is already being read. Wait for it to finish.' });
  });

  it('a failed job reports its error', async () => {
    api.getTranslation.mockRejectedValue(new ApiError(404, 'none'));
    api.pollExtractionJob.mockResolvedValue(job('ex-1', { status: 'failed', error_message: 'The reading failed.' }));
    const { result } = setup();
    await act(() => result.current.start());
    expect(result.current.phase).toEqual({ step: 'error', message: 'The reading failed.' });
  });

  it('apply sends the chosen names, then reports back; a failure stays on the comparison', async () => {
    api.getTranslation.mockRejectedValue(new ApiError(404, 'none'));
    const { result, onApplied } = setup();
    await act(() => result.current.start());
    api.applyRereadFields.mockRejectedValueOnce(new ApiError(409, 'This re-read was already applied.'));
    await act(() => result.current.apply(['notes']));
    expect(result.current.phase).toMatchObject({ step: 'compare', applying: false, error: 'This re-read was already applied.' });
    expect(onApplied).not.toHaveBeenCalled();
    api.applyRereadFields.mockResolvedValueOnce({});
    await act(() => result.current.apply(['notes', 'report_date']));
    expect(api.applyRereadFields).toHaveBeenLastCalledWith('ex-1', ['notes', 'report_date']);
    expect(onApplied).toHaveBeenCalledWith(2);
    expect(result.current.phase.step).toBe('idle');
  });

  it('a refused service date (before the fault date, 422) keeps the comparison open with the server\'s message', async () => {
    api.getTranslation.mockRejectedValue(new ApiError(404, 'none'));
    const { result, onApplied } = setup();
    await act(() => result.current.start());
    api.applyRereadFields.mockRejectedValueOnce(new ApiError(422, 'The fault date is after the service date.'));
    await act(() => result.current.apply(['report_date']));
    expect(result.current.phase).toMatchObject({ step: 'compare', applying: false, error: 'The fault date is after the service date.' });
    expect(onApplied).not.toHaveBeenCalled();
  });

  it('Cancel pressed while the job request is on its way cancels that job once it exists', async () => {
    api.getTranslation.mockRejectedValue(new ApiError(404, 'none'));
    let created: (j: ExtractionJob) => void = () => {};
    api.extractAttachment.mockReturnValue(new Promise<ExtractionJob>((resolve) => { created = resolve; }));
    const { result } = setup();
    let started: Promise<void> = Promise.resolve();
    act(() => { started = result.current.start(); });
    await waitFor(() => expect(api.extractAttachment).toHaveBeenCalled());
    act(() => result.current.cancel());
    expect(api.cancelExtractionJob).not.toHaveBeenCalled();
    await act(async () => { created(job('ex-late', { status: 'pending' })); await started; });
    expect(api.cancelExtractionJob).toHaveBeenCalledWith('ex-late');
    expect(api.pollExtractionJob).not.toHaveBeenCalled();
    expect(result.current.phase.step).toBe('idle');
  });

  it('Cancel pressed while the new translation is being fetched discards it', async () => {
    let fetched: (t: Translation) => void = () => {};
    api.getTranslation.mockResolvedValueOnce(translation('accepted')).mockReturnValueOnce(new Promise<Translation>((resolve) => { fetched = resolve; }));
    api.translateAttachment.mockResolvedValue(job('tj-1', { kind: 'translate' }));
    const { result } = setup();
    let started: Promise<void> = Promise.resolve();
    act(() => { started = result.current.start(); });
    await waitFor(() => expect(api.getTranslation).toHaveBeenCalledTimes(2));
    act(() => result.current.cancel());
    await act(async () => { fetched(translation('pending_review', 'tr-7')); await started; });
    expect(api.discardTranslation).toHaveBeenCalledWith('tr-7');
    expect(api.extractAttachment).not.toHaveBeenCalled();
    expect(result.current.phase.step).toBe('idle');
  });

  it('a failure that arrives after Cancel says nothing', async () => {
    api.getTranslation.mockRejectedValue(new ApiError(404, 'none'));
    let refuse: (e: unknown) => void = () => {};
    api.extractAttachment.mockReturnValue(new Promise<ExtractionJob>((_, reject) => { refuse = reject; }));
    const { result } = setup();
    let started: Promise<void> = Promise.resolve();
    act(() => { started = result.current.start(); });
    await waitFor(() => expect(api.extractAttachment).toHaveBeenCalled());
    act(() => result.current.cancel());
    await act(async () => { refuse(new ApiError(409, 'This document is already being read. Wait for it to finish.')); await started; });
    expect(result.current.phase.step).toBe('idle');
  });

  it('a failed accept stays on the translation with the error; going back still discards it', async () => {
    api.getTranslation.mockResolvedValue(translation('pending_review', 'tr-9'));
    const { result } = setup();
    await act(() => result.current.start());
    api.acceptTranslation.mockRejectedValueOnce(new ApiError(409, 'Could not accept right now.'));
    await act(() => result.current.acceptNewTranslation('My edit'));
    expect(result.current.phase).toMatchObject({ step: 'translation', busy: false, error: 'Could not accept right now.' });
    expect(api.extractAttachment).not.toHaveBeenCalled();
    act(() => result.current.cancel());
    expect(api.discardTranslation).toHaveBeenCalledWith('tr-9');
    expect(result.current.phase.step).toBe('idle');
  });

  it('apply with nothing chosen does nothing', async () => {
    api.getTranslation.mockRejectedValue(new ApiError(404, 'none'));
    const { result } = setup();
    await act(() => result.current.start());
    await act(() => result.current.apply([]));
    expect(api.applyRereadFields).not.toHaveBeenCalled();
  });
});
