import { describe, expect, it } from 'vitest';
import { batchCompletion } from './batchCompletion';
import type { BatchItem } from './batchState';

function item(id: number, state: BatchItem['state'], reportId?: string): BatchItem {
  return { id, state, reportId, file: new File([], `report-${id}.pdf`) };
}

describe('batchCompletion', () => {
  it('offers a paused translation after the ready reports are complete', () => {
    const queue: BatchItem[] = [item(1, 'ready', 'saved'),
      { ...item(2, 'attention', 'translated'), resume: 'translation' }];
    expect(batchCompletion(queue, 'saved')).toMatchObject({
      remaining: 1, nextReportId: 'translated', needsAttention: 1,
    });
    expect(batchCompletion([...queue, item(3, 'ready', 'ready')], 'saved')?.nextReportId).toBe('ready');
  });
  it('uses the next ready report in queue order and counts remaining rows before updating the saved row', () => {
    const queue = [item(1, 'ready', 'previous'), item(2, 'ready', 'saved'), item(3, 'ready', 'following'), item(4, 'approved', 'approved')];
    expect(batchCompletion(queue, 'saved')).toEqual({
      finalized: 2,
      remaining: 2,
      working: 0,
      needsAttention: 0,
      duplicates: 0,
      nextReportId: 'previous',
    });
  });

  it('keeps queued, working, failed, manual, and duplicate rows in the batch until resolved', () => {
    const queue = [
      item(1, 'approved', 'saved'),
      item(2, 'queued'),
      item(3, 'reading', 'reading'),
      item(4, 'failed'),
      item(5, 'attention'),
      { ...item(6, 'duplicate'), existingReportId: 'saved' },
    ];
    expect(batchCompletion(queue, 'saved')).toEqual({
      finalized: 1,
      remaining: 5,
      working: 2,
      needsAttention: 2,
      duplicates: 1,
      nextReportId: undefined,
    });
  });

  it('shows completion when every current batch row has been finalized', () => {
    const queue = [item(1, 'approved', 'earlier'), item(2, 'ready', 'last')];
    expect(batchCompletion(queue, 'last')).toMatchObject({ finalized: 2, remaining: 0 });
  });

  it('does not attach a batch to an unrelated or already on file report', () => {
    const queue = [{ ...item(1, 'duplicate'), existingReportId: 'existing' }];
    expect(batchCompletion(queue, 'existing')).toBeNull();
  });
});
