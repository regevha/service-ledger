import { type APIRequestContext, type APIResponse, expect } from '@playwright/test';
import { BACKEND_PORT } from '../../../playwright.config';
import { uniquePdf } from '../unique-upload';
import { TIMEOUT } from '../timeouts';

// Everything the specs do through the backend's API rather than the screen: the one place that knows
// where the API is, how a report is seeded, and how test data is cleaned up.

/**
 * Where the API is. The default is the backend playwright.config.ts boots. API_BASE_URL points the
 * same specs at another one (the built bundle served by the backend itself, a deployed environment).
 */
export const API_BASE = process.env.API_BASE_URL ?? `http://localhost:${BACKEND_PORT}`;

/** The response's JSON, after checking the call worked: a failed seed step says which one and why. */
export async function okJson<T = any>(res: APIResponse, what: string): Promise<T> {
  expect(res.ok(), `${what}: ${res.status()} ${await res.text()}`).toBeTruthy();
  return res.json() as Promise<T>;
}

type ExtractionJob = { status: string; error?: string | null };

/** Waits for the worker to finish an extraction job, and fails (with the job) unless it succeeded. */
export async function waitForExtraction(request: APIRequestContext, jobId: string): Promise<void> {
  let job: ExtractionJob | undefined;
  await expect
    .poll(
      async () => {
        job = await (await request.get(`${API_BASE}/extraction-jobs/${jobId}`)).json();
        return job?.status;
      },
      { intervals: [200], timeout: TIMEOUT.flow, message: `extraction job ${jobId} did not finish` }
    )
    .toMatch(/^(succeeded|failed)$/);
  expect(job?.status, `extraction job ${jobId} ended as ${JSON.stringify(job)}`).toBe('succeeded');
}

export type SeedReportOptions = {
  /** The model of an instrument that exists: one of the seeded fleet, or one made by createNumericModel. */
  model: string;
  reportType: string;
  /** The template itself, when the caller made one for the model; then no template is looked up. */
  templateId?: string;
  /** Picks one unit when several share the model. */
  serial?: string;
  /** The unit itself, when the caller already holds it; then the lookup by model and serial is skipped. */
  instrumentId?: string;
  /**
   * The lab manager the report should show, used by most specs as a marker to find their own reports. A report
   * takes its lab manager from its instrument, so this seeds on a throwaway copy of the unit (same model, a
   * serial of its own) whose lab manager is this text; the copy is reused for the same model and text, and is
   * deleted (with its reports) when the test ends. Not with `instrumentId`: set the lab manager of the caller's
   * own unit with setLabManager instead (never on a seeded fleet unit, which every spec shares).
   */
  technician?: string;
  /** Written over what the stub extracted. Left alone when omitted. */
  fields?: Record<string, unknown>;
  /** Written with the fields; null clears the date. Left alone when omitted. */
  reportDate?: string | null;
  finalize?: boolean;
  /** Set false to stop after uploading the scan, with the report confirmed to its template but never read. */
  extract?: boolean;
  /** The scan to upload. Its bytes are made unique, so the same scan can be seeded again. */
  file?: { name: string; contents: Buffer | string };
};

export type SeededReport = {
  reportId: string;
  instrumentId: string;
  attachmentId: string;
  /** The fields as they stand after seeding. */
  extractedFields: Record<string, unknown>;
};

/**
 * Makes a report the way the app would hold it after a scan was read: created, confirmed to the
 * instrument and its template, uploaded, extracted by the worker, optionally edited and finalized.
 */
export async function seedReport(request: APIRequestContext, opts: SeedReportOptions): Promise<SeededReport> {
  expect(
    !(opts.instrumentId && opts.technician),
    'seedReport: a report shows its unit\'s lab manager; set it on your own unit with setLabManager instead of passing technician'
  ).toBe(true);
  const report = await okJson<{ id: string }>(await request.post(`${API_BASE}/reports`, { data: {} }), 'create report');

  let instrument: { id: string } | undefined = opts.instrumentId ? { id: opts.instrumentId } : undefined;
  if (!instrument && opts.technician) {
    instrument = { id: await markerInstrument(request, { model: opts.model, serial: opts.serial, labManager: opts.technician }) };
  }
  if (!instrument) instrument = await fleetUnit(request, opts.model, opts.serial);

  let templateId = opts.templateId;
  if (!templateId) {
    const templates = await okJson<{ id: string }[]>(
      await request.get(`${API_BASE}/report-templates`, { params: { report_type: opts.reportType, model: opts.model } }),
      'list templates'
    );
    expect(templates.length, `no ${opts.reportType} template for ${opts.model}`).toBeGreaterThan(0);
    templateId = templates[0].id;
  }

  await okJson(
    await request.patch(`${API_BASE}/reports/${report.id}/template`, {
      data: { instrument_id: instrument!.id, template_id: templateId },
    }),
    'set template'
  );

  const file = opts.file ?? { name: 'seed.pdf', contents: '%PDF-1.4 seed' };
  const attachment = await okJson<{ id: string }>(
    await request.post(`${API_BASE}/reports/${report.id}/attachments`, {
      multipart: { file: { name: file.name, mimeType: 'application/pdf', buffer: uniquePdf(file.contents) } },
    }),
    'upload scan'
  );

  if (opts.extract !== false) {
    const job = await okJson<{ id: string }>(await request.post(`${API_BASE}/attachments/${attachment.id}/extract`), 'start extraction');
    await waitForExtraction(request, job.id);
  }

  if (opts.fields !== undefined || opts.reportDate !== undefined) {
    const data: Record<string, unknown> = {};
    if (opts.fields !== undefined) data.extracted_fields = opts.fields;
    if (opts.reportDate !== undefined) data.report_date = opts.reportDate;
    await okJson(await request.patch(`${API_BASE}/reports/${report.id}/fields`, { data }), 'set fields');
  }

  if (opts.finalize) await okJson(await request.post(`${API_BASE}/reports/${report.id}/finalize`), 'finalize');

  const current = await okJson<{ extracted_fields: Record<string, unknown> }>(await request.get(`${API_BASE}/reports/${report.id}`), 'read report');
  return {
    reportId: report.id,
    instrumentId: instrument!.id,
    attachmentId: attachment.id,
    extractedFields: current.extracted_fields ?? {},
  };
}

type Instrument = {
  id: string;
  name: string;
  model: string;
  serial_number: string;
  instrument_type: string;
  manufacturer: string | null;
  distributor: string | null;
  institution: string | null;
  location: string | null;
  lab_manager: string | null;
};

/**
 * A unit of this model (and serial, when given) from the instruments there are. Units with a lab manager are
 * passed over: those are the throwaway copies other tests made, and their lab manager is someone's marker.
 */
async function fleetUnit(request: APIRequestContext, model: string, serial?: string): Promise<Instrument> {
  const instruments = await okJson<Instrument[]>(await request.get(`${API_BASE}/instruments`), 'list instruments');
  const unit = instruments.find((i) => i.model === model && !i.lab_manager && (!serial || i.serial_number === serial));
  expect(unit, `no instrument with model ${model}${serial ? ` and serial ${serial}` : ''}`).toBeDefined();
  return unit!;
}

/** The throwaway units made in this worker, in the order they were made, and the key each is reused under. */
const markerUnits: { id: string; key: string }[] = [];
let markerSerials = 0;

/**
 * A throwaway copy of a unit of this model (its type, maker, distributor, institution and room, so model and
 * place filters see it like the original) with a serial of its own and `labManager` as its lab manager. Made
 * once per model, serial and lab manager, and deleted (with its reports) by deleteMarkerInstruments.
 */
export async function markerInstrument(
  request: APIRequestContext,
  opts: { model: string; serial?: string; labManager: string }
): Promise<string> {
  const key = JSON.stringify([opts.model, opts.serial ?? '', opts.labManager]);
  const made = markerUnits.find((u) => u.key === key);
  if (made) return made.id;
  const unit = await fleetUnit(request, opts.model, opts.serial);
  const copy = await okJson<{ id: string }>(
    await request.post(`${API_BASE}/instruments`, {
      data: {
        name: unit.name,
        instrument_type: unit.instrument_type,
        model: unit.model,
        manufacturer: unit.manufacturer ?? 'E2E Maker',
        distributor: unit.distributor,
        institution: unit.institution,
        location: unit.location,
        serial_number: `E2E-LM-${Date.now()}-${++markerSerials}`,
        lab_manager: opts.labManager,
      },
    }),
    'make a unit with a lab manager'
  );
  markerUnits.push({ id: copy.id, key });
  return copy.id;
}

/** How many throwaway units this worker has made so far: pass it to deleteMarkerInstruments later. */
export function markerInstrumentCount(): number {
  return markerUnits.length;
}

/**
 * Deletes the throwaway units made since `from` (a markerInstrumentCount), and their reports. A unit whose
 * scan the worker is still reading is refused for a moment, so that is retried. Never throws, like deleteReports.
 */
export async function deleteMarkerInstruments(request: APIRequestContext, from = 0): Promise<void> {
  for (const unit of markerUnits.splice(from)) {
    try {
      await expect
        .poll(async () => (await request.delete(`${API_BASE}/instruments/${unit.id}`)).status(), {
          intervals: [200, 500],
          timeout: TIMEOUT.ui,
        })
        .not.toBe(409);
    } catch {
      /* the unit could not be removed; the next run's reset clears it */
    }
  }
}

/** Sets (or, with null or blank, clears) the lab manager of a unit the caller made itself; never of a fleet unit. */
export async function setLabManager(request: APIRequestContext, instrumentId: string, labManager: string | null): Promise<void> {
  await okJson(await request.patch(`${API_BASE}/instruments/${instrumentId}`, { data: { lab_manager: labManager } }), 'set the lab manager');
}

/** The ids of every report there is. */
export async function listReportIds(request: APIRequestContext): Promise<string[]> {
  const reports = await okJson<{ id: string }[]>(await request.get(`${API_BASE}/reports`), 'list reports');
  return reports.map((r) => r.id);
}

/**
 * Deletes these reports, finalized ones included. A report whose scan the worker is still reading is
 * refused until it finishes, so that is retried for a moment. Never throws: leftover data must not fail
 * a test that already passed (or hide the reason one failed).
 */
export async function deleteReports(request: APIRequestContext, ids: string[]): Promise<void> {
  for (const id of ids) {
    try {
      await expect
        .poll(async () => (await request.delete(`${API_BASE}/reports/${id}`, { params: { force: 'true' } })).status(), {
          intervals: [200, 500],
          timeout: TIMEOUT.ui,
        })
        .not.toBe(409);
    } catch {
      /* the report could not be removed; the next run's reset clears it */
    }
  }
}

/** Removes every saved report filter, so a spec starts from and leaves an empty list. */
export async function clearSavedFilters(request: APIRequestContext): Promise<void> {
  const { items } = await okJson<{ items: { id: string }[] }>(await request.get(`${API_BASE}/saved-report-filters`), 'list saved filters');
  for (const item of items) await request.delete(`${API_BASE}/saved-report-filters/${item.id}`);
}
