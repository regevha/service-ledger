// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ConfirmClassificationScreen } from './ConfirmClassificationScreen';
import type { ClassificationResult, Instrument } from '../../api';

const instrument = { id: 'i1', model: 'Model A', serial_number: 'SN-TEST-1' } as Instrument;

function renderScreen(serialConfidence: number) {
  const classification = {
    instrument: { value: 'Model A', confidence: 0.95 },
    report_type: { value: 'repair', confidence: 0.95 },
    instrument_serial: { value: 'SN-TEST-1', confidence: serialConfidence },
    serial_match: 'matched',
    suggested_instrument_id: 'i1',
    resolved_template_id: null,
    resolved_instrument_id: null,
    reader: 'model',
  } as ClassificationResult;
  render(
    <ConfirmClassificationScreen
      classification={classification}
      instruments={[instrument]}
      pickInstrumentId="i1"
      setPickInstrumentId={vi.fn()}
      pickReportType="repair"
      setPickReportType={vi.fn()}
      classificationConfidenceThreshold={0.85}
      onConfirm={vi.fn()}
      onInstrumentAdded={vi.fn()}
      busy={false}
    />,
  );
}

afterEach(cleanup);

describe('ConfirmClassificationScreen serial state', () => {
  it('says "matched by serial" only when the serial was read confidently', () => {
    renderScreen(0.95);
    expect(screen.getByText('matched by serial')).toBeTruthy();
    expect(screen.getByRole('button', { name: /Confirm & continue to review/ })).toBeTruthy();
  });

  it('does not claim a serial match when the serial was an unsure read', () => {
    renderScreen(0.6);
    expect(screen.queryByText('matched by serial')).toBeNull();
    expect(screen.getByText('check the serial')).toBeTruthy();
    expect(screen.getByText(/not read confidently enough to be sure of the unit/)).toBeTruthy();
  });
});
