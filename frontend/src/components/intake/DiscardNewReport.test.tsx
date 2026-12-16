// @vitest-environment jsdom
// Issue #558 (SL-201): a new upload can be discarded on Classify and Review, after one question.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ApiError } from '../../api';
import * as api from '../../api';
import { DiscardNewReport } from './DiscardNewReport';

vi.mock('../../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api')>();
  return { ...actual, deleteReport: vi.fn() };
});
const deleteReport = vi.mocked(api.deleteReport);

beforeEach(() => deleteReport.mockReset());
afterEach(cleanup);

describe('DiscardNewReport', () => {
  it('asks first, then deletes the draft and says it is done', async () => {
    deleteReport.mockResolvedValue(undefined);
    const onDiscarded = vi.fn();
    render(<DiscardNewReport reportId="r-1" onDiscarded={onDiscarded} />);

    fireEvent.click(screen.getByRole('button', { name: 'Discard this report' }));
    expect(deleteReport).not.toHaveBeenCalled();
    const dialog = screen.getByRole('alertdialog', { name: 'Discard this report' });
    expect(dialog.textContent).toContain('This cannot be undone.');
    expect(screen.getByRole('button', { name: 'Keep it' })).toBe(document.activeElement);

    fireEvent.click(screen.getByRole('button', { name: 'Discard report' }));
    await waitFor(() => expect(onDiscarded).toHaveBeenCalledTimes(1));
    expect(deleteReport).toHaveBeenCalledWith('r-1');
  });

  it('Keep it closes the question and deletes nothing', () => {
    const onDiscarded = vi.fn();
    render(<DiscardNewReport reportId="r-1" onDiscarded={onDiscarded} />);
    fireEvent.click(screen.getByRole('button', { name: 'Discard this report' }));
    fireEvent.click(screen.getByRole('button', { name: 'Keep it' }));
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(screen.getByRole('button', { name: 'Discard this report' })).toBe(document.activeElement);
    expect(deleteReport).not.toHaveBeenCalled();
    expect(onDiscarded).not.toHaveBeenCalled();
  });

  it('a failed delete says why, keeps the report, and can be tried again', async () => {
    deleteReport.mockRejectedValueOnce(new ApiError(503, 'The server is not answering.')).mockResolvedValueOnce(undefined);
    const onDiscarded = vi.fn();
    render(<DiscardNewReport reportId="r-1" onDiscarded={onDiscarded} />);
    fireEvent.click(screen.getByRole('button', { name: 'Discard this report' }));
    fireEvent.click(screen.getByRole('button', { name: 'Discard report' }));

    expect((await screen.findByRole('alert')).textContent).toBe('The server is not answering.');
    expect(onDiscarded).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Discard report' }));
    await waitFor(() => expect(onDiscarded).toHaveBeenCalledTimes(1));
  });

  it('a report already deleted elsewhere counts as discarded', async () => {
    deleteReport.mockRejectedValueOnce(new ApiError(404, 'Report not found.'));
    const onDiscarded = vi.fn();
    render(<DiscardNewReport reportId="r-1" onDiscarded={onDiscarded} />);
    fireEvent.click(screen.getByRole('button', { name: 'Discard this report' }));
    fireEvent.click(screen.getByRole('button', { name: 'Discard report' }));
    await waitFor(() => expect(onDiscarded).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('cannot be used while the report is being saved', () => {
    render(<DiscardNewReport reportId="r-1" onDiscarded={vi.fn()} disabled />);
    expect((screen.getByRole('button', { name: 'Discard this report' }) as HTMLButtonElement).disabled).toBe(true);
  });
});
