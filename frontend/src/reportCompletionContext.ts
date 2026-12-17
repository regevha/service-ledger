import { createContext } from 'react';
import type { BatchItem } from './batchState';

export const ReportCompletionContext = createContext<{
  batchItems: BatchItem[];
  markFinalized: (reportId: string) => void;
  openReport: (reportId: string) => void;
  openInstrument: (instrumentId: string) => void;
  openBatch: () => void;
  goHome: () => void;
  uploadMore: (finishedBatch: boolean) => void;
} | null>(null);
