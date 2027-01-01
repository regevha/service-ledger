// @vitest-environment jsdom
// Issue #555, part 2 (SL-203): a load that failed says so with Try again, and never looks like empty data.
// Invented data only.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import {
  ApiError,
  type InstrumentModel,
  type InstrumentModelDetail,
  type Manufacturer,
  type ModelReliability,
  type Place,
  type Report,
  type ReportListItem,
} from '../api';
import * as api from '../api';
import { HomeScreen } from './HomeScreen';
import { ModelsManager } from './ModelsManager';
import { MakersManager } from './MakersManager';
import { PlacesManager } from './PlacesManager';
import { ModelPage } from './ModelPage';
import { ReportDetailScreen } from './ReportDetailScreen';
import { InstrumentTrendSection } from './InstrumentTrendChart';

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>();
  return {
    ...actual,
    listReportsPage: vi.fn(),
    getHomeSummary: vi.fn(),
    getReport: vi.fn(),
    getReportDuplicates: vi.fn(() => Promise.resolve([])),
    listInstrumentModels: vi.fn(),
    listInstrumentTypes: vi.fn(),
    listManufacturers: vi.fn(),
    listPlaces: vi.fn(),
    getInstrumentModel: vi.fn(),
    getModelReliability: vi.fn(),
    getInstrumentTrendFields: vi.fn(),
    getInstrumentTrend: vi.fn(),
    useReportPhotosEnabled: () => false,
  };
});

const listReportsPage = vi.mocked(api.listReportsPage);
const getHomeSummary = vi.mocked(api.getHomeSummary);
const getReport = vi.mocked(api.getReport);
const listInstrumentModels = vi.mocked(api.listInstrumentModels);
const listInstrumentTypes = vi.mocked(api.listInstrumentTypes);
const listManufacturers = vi.mocked(api.listManufacturers);
const listPlaces = vi.mocked(api.listPlaces);
const getInstrumentModel = vi.mocked(api.getInstrumentModel);
const getModelReliability = vi.mocked(api.getModelReliability);
const getInstrumentTrendFields = vi.mocked(api.getInstrumentTrendFields);
const getInstrumentTrend = vi.mocked(api.getInstrumentTrend);

const DOWN = 'The server is not answering.';
const serverDown = () => new ApiError(503, DOWN);
const tryAgain = () => screen.getByRole('button', { name: 'Try again' });

const SUMMARY = {
  waiting: { count: 0, oldest_created_at: null },
  finalized: { this_month: 0, last_month: 0 },
  read_without_edits: { days: 30, reports: 0, fields: 0, unchanged: 0 },
};

const MODEL: InstrumentModel = {
  id: 'm-1',
  name: 'Model X',
  manufacturer: null,
  instrument_type: 'analyser',
  service_interval_months: null,
  notes: null,
  unit_count: 0,
  template_count: 0,
  similar_to: [],
};

const MAKER: Manufacturer = { id: 'mk-1', name: 'Invented Instruments', aliases: [], instrument_count: 0, model_count: 0 };

const PLACE: Place = {
  id: 'p-1',
  kind: 'institution',
  name: 'Example Institute',
  parent_id: null,
  institution_id: 'p-1',
  institution_name: 'Example Institute',
  faculty_id: null,
  faculty_name: null,
  unit_count: 0,
  total_unit_count: 0,
  child_count: 0,
  similar_to: [],
};

const DETAIL: InstrumentModelDetail = { ...MODEL, units: [], reports: [], report_total: 0 };

const RELIABILITY = { repair_count: 0 } as ModelReliability;

const ITEM: ReportListItem = {
  id: 'rep-1',
  status: 'draft',
  instrument_model: null,
  instrument_serial_number: null,
  report_type: null,
  technician_name: null,
  report_date: null,
  created_at: '2026-12-01T09:00:00Z',
  finalized_at: null,
};

const REPORT = {
  id: 'rep-1',
  instrument_id: null,
  template_id: null,
  applied_template: null,
  status: 'draft',
  extracted_fields: { notes: 'x' },
  technician_name: null,
  service_actions: null,
  parts_replaced: null,
  next_service_due: null,
  report_date: null,
  created_at: '2026-12-01T09:00:00Z',
  finalized_at: null,
  attachments: [],
  source: null,
} as unknown as Report;

beforeEach(() => {
  vi.clearAllMocks();
  for (const fn of [
    listReportsPage,
    getHomeSummary,
    getReport,
    listInstrumentModels,
    listInstrumentTypes,
    listManufacturers,
    listPlaces,
    getInstrumentModel,
    getModelReliability,
    getInstrumentTrendFields,
    getInstrumentTrend,
  ])
    fn.mockReset();
  listReportsPage.mockResolvedValue({ items: [], total: 0 });
  listInstrumentTypes.mockResolvedValue([]);
  listManufacturers.mockResolvedValue([]);
  getModelReliability.mockResolvedValue(RELIABILITY);
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as unknown as typeof window.matchMedia;
});
afterEach(cleanup);

function renderHome(props: { instrumentsError?: string | null; onRetryInstruments?: () => void } = {}) {
  return render(
    <HomeScreen
      instruments={[]}
      instrumentsLoading={false}
      {...props}
      onOpenReport={() => undefined}
      onContinueReport={() => undefined}
      onOpenInstrument={() => undefined}
      onNewReport={() => undefined}
      onOpenReports={() => undefined}
      onOpenInstruments={() => undefined}
      onAsk={() => undefined}
      onFiles={() => undefined}
    />
  );
}

describe('Home', () => {
  it('a failed summary load shows the notice, not "Nothing is waiting"; Try again loads again', async () => {
    getHomeSummary.mockRejectedValueOnce(serverDown()).mockResolvedValueOnce(SUMMARY);
    renderHome();

    expect(await screen.findByText(DOWN)).toBeTruthy();
    expect(screen.queryByText(/Nothing is waiting for review/)).toBeNull();
    fireEvent.click(tryAgain());
    expect(await screen.findByTestId('home-waiting-empty')).toBeTruthy();
    expect(getHomeSummary).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(DOWN)).toBeNull();
  });

  it('failed instruments show the notice in Maintenance due, no "No instrument is overdue"; Try again asks again', async () => {
    getHomeSummary.mockResolvedValue(SUMMARY);
    const onRetryInstruments = vi.fn();
    renderHome({ instrumentsError: 'Could not load instruments.', onRetryInstruments });

    expect(await screen.findByText('Could not load instruments.')).toBeTruthy();
    expect(screen.queryByTestId('home-maintenance-empty')).toBeNull();
    expect(screen.queryByText(/No instrument is overdue or due soon/)).toBeNull();
    expect(screen.queryByText(/Add instruments to track their service/)).toBeNull();
    expect(screen.getByTestId('home-tile-overdue').querySelector('.stat-value')?.textContent).toBe('–');
    fireEvent.click(tryAgain());
    expect(onRetryInstruments).toHaveBeenCalledTimes(1);
  });

  it('when both loads failed, one notice and one Try again, which loads both again', async () => {
    getHomeSummary.mockRejectedValueOnce(serverDown()).mockResolvedValueOnce(SUMMARY);
    const onRetryInstruments = vi.fn();
    renderHome({ instrumentsError: DOWN, onRetryInstruments });

    expect(await screen.findByText(DOWN)).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Try again' })).toHaveLength(1);
    expect(screen.queryByText(/No instrument is overdue or due soon/)).toBeNull();
    fireEvent.click(tryAgain());
    expect(onRetryInstruments).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(getHomeSummary).toHaveBeenCalledTimes(2));
  });
});

describe('Models, Makers and Places', () => {
  it('Models: a failed load shows the notice, not "No models yet"; Try again loads the list', async () => {
    listInstrumentModels.mockRejectedValueOnce(serverDown()).mockResolvedValueOnce([MODEL]);
    render(<ModelsManager onChanged={() => undefined} />);

    expect(await screen.findByText(DOWN)).toBeTruthy();
    expect(screen.queryByText('No models yet.')).toBeNull();
    fireEvent.click(tryAgain());
    expect(await screen.findByTestId('model-row')).toBeTruthy();
    expect(listInstrumentModels).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(DOWN)).toBeNull();
  });

  it('Makers: a failed load shows the notice, not "No makers yet"; Try again loads the list', async () => {
    listManufacturers.mockRejectedValueOnce(serverDown()).mockResolvedValueOnce([MAKER]);
    render(<MakersManager onChanged={() => undefined} />);

    expect(await screen.findByText(DOWN)).toBeTruthy();
    expect(screen.queryByText('No makers yet.')).toBeNull();
    fireEvent.click(tryAgain());
    expect(await screen.findByText('Invented Instruments')).toBeTruthy();
    expect(listManufacturers).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(DOWN)).toBeNull();
  });

  it('Places: a failed load shows the notice, not "No places yet"; Try again loads the list', async () => {
    listPlaces.mockRejectedValueOnce(serverDown()).mockResolvedValueOnce([PLACE]);
    render(<PlacesManager onChanged={() => undefined} />);

    expect(await screen.findByText(DOWN)).toBeTruthy();
    expect(screen.queryByText(/No places yet/)).toBeNull();
    fireEvent.click(tryAgain());
    expect(await screen.findByText('Example Institute')).toBeTruthy();
    expect(listPlaces).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(DOWN)).toBeNull();
  });
});

describe('Model page', () => {
  it('a failed load shows the notice with Try again, not "No reports for this model yet"', async () => {
    getInstrumentModel.mockRejectedValueOnce(serverDown()).mockResolvedValueOnce(DETAIL);
    render(<ModelPage modelId="m-1" typeName={(k) => k} onBack={() => undefined} onEdit={() => undefined} />);

    expect(await screen.findByText(DOWN)).toBeTruthy();
    expect(screen.queryByText(/No reports for this model yet/)).toBeNull();
    fireEvent.click(tryAgain());
    expect(await screen.findByText(/No reports for this model yet/)).toBeTruthy();
    expect(getInstrumentModel).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(DOWN)).toBeNull();
  });

  it('failed reliability figures say so with Try again, which loads them again', async () => {
    getInstrumentModel.mockResolvedValue(DETAIL);
    getModelReliability.mockReset();
    getModelReliability.mockRejectedValueOnce(serverDown()).mockResolvedValueOnce(RELIABILITY);
    render(<ModelPage modelId="m-1" typeName={(k) => k} onBack={() => undefined} onEdit={() => undefined} />);

    expect(await screen.findByText('Could not load the reliability figures.')).toBeTruthy();
    expect(screen.queryByText(/No finalized repair reports/)).toBeNull();
    fireEvent.click(tryAgain());
    expect(await screen.findByText(/No finalized repair reports for this model yet/)).toBeTruthy();
    expect(getModelReliability).toHaveBeenCalledTimes(2);
  });
});

describe('Report page', () => {
  it('a failed load shows the plain notice with Try again, which opens the report again', async () => {
    getReport.mockRejectedValueOnce(serverDown()).mockResolvedValueOnce(REPORT);
    render(
      <ReportDetailScreen
        item={ITEM}
        instruments={[]}
        onBack={() => undefined}
        onDeleted={() => undefined}
        onViewInstrument={() => undefined}
        fieldConfidenceThreshold={0.8}
      />
    );

    const notice = await screen.findByText(DOWN);
    expect(notice.closest('[role="alert"]')).toBeTruthy();
    fireEvent.click(tryAgain());
    await waitFor(() => expect(getReport).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByText(DOWN)).toBeNull());
    expect(await screen.findByText(/No template could be resolved/)).toBeTruthy();
  });

  it('a load that fails with no server message shows the plain fallback, not a raw error', async () => {
    getReport.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    render(
      <ReportDetailScreen
        item={ITEM}
        instruments={[]}
        onBack={() => undefined}
        onDeleted={() => undefined}
        onViewInstrument={() => undefined}
        fieldConfidenceThreshold={0.8}
      />
    );

    expect(await screen.findByText('Could not load report.')).toBeTruthy();
    expect(screen.queryByText(/Failed to fetch/)).toBeNull();
    expect(tryAgain()).toBeTruthy();
  });
});

describe('Trend section on the instrument page', () => {
  it('a failed field list keeps the section with the notice and Try again, which loads it again', async () => {
    getInstrumentTrendFields.mockRejectedValueOnce(serverDown()).mockResolvedValueOnce([{ name: 'laser_power', type: 'number', unit: 'mW' }]);
    render(<InstrumentTrendSection instrumentId="i-1" reports={[]} />);

    expect(await screen.findByText(DOWN)).toBeTruthy();
    expect(screen.getByTestId('trend-section')).toBeTruthy();
    fireEvent.click(tryAgain());
    expect(await screen.findByRole('combobox', { name: 'Field to chart' })).toBeTruthy();
    expect(getInstrumentTrendFields).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(DOWN)).toBeNull();
  });

  it("a failed field history shows the notice, not a spinner or 'No numeric data'; Try again loads it", async () => {
    getInstrumentTrendFields.mockResolvedValue([{ name: 'laser_power', type: 'number', unit: 'mW' }]);
    getInstrumentTrend.mockRejectedValueOnce(serverDown()).mockResolvedValueOnce({ instrument_id: 'i-1', field: 'laser_power', points: [] });
    render(<InstrumentTrendSection instrumentId="i-1" reports={[]} />);

    const select = await screen.findByRole('combobox', { name: 'Field to chart' });
    fireEvent.change(select, { target: { value: 'laser_power' } });
    expect(await screen.findByText(DOWN)).toBeTruthy();
    expect(screen.queryByText('Loading history…')).toBeNull();
    expect(screen.queryByText(/No numeric data recorded/)).toBeNull();
    fireEvent.click(tryAgain());
    expect(await screen.findByText(/No numeric data recorded for this field yet/)).toBeTruthy();
    expect(getInstrumentTrend).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(DOWN)).toBeNull();
  });
});
