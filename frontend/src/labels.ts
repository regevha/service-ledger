import type { FieldType, InstrumentStatus, MaintenanceState, ReportStatus, ReportType } from './api';

// Shared between several components/*.tsx screens — pulled out to its own
// module rather than exported from any one of them so none of them form a
// circular import (e.g. App.tsx renders AnalyticsScreen, which needs this
// label map back).
export const REPORT_TYPE_LABEL: Record<ReportType, string> = {
  repair: 'Malfunction / repair',
  preventive_maintenance: 'Preventive maintenance',
  installation_upgrade: 'Installation / upgrade',
};

// InstrumentStatus (models.py's own doc comment: "not specified in the
// spec's data-model table — a reasonable MVP default") — used by the
// instrument detail page's status pill.
export const INSTRUMENT_STATUS_LABEL: Record<InstrumentStatus, string> = {
  active: 'Active',
  maintenance: 'In maintenance',
  retired: 'Retired',
};

// Used by the reports list, a report's detail screen, and an instrument's
// report-history table (components/ReportsListScreen.tsx,
// ReportDetailScreen.tsx, InstrumentDetailScreen.tsx) — moved here alongside
// the two label maps above for the same reason, once those screens split out
// of App.tsx into their own files.
export const STATUS_LABEL: Record<ReportStatus, string> = {
  draft: 'Draft',
  classified: 'Not read yet',
  extracted: 'Ready to check',
  in_review: 'In review',
  finalized: 'Finalized',
};

// The plain-language name of each template field type, as the template editor's
// type dropdown words it; the comparison view shows the same words.
export const FIELD_TYPE_LABEL: Record<FieldType, string> = {
  text: 'Text (long)',
  number: 'Number',
  boolean: 'Yes / No',
  date: 'Date',
  enum: 'Choice (one of…)',
  'enum[]': 'Choices (any of…)',
  'object[]': 'Table of rows',
  'number[detector]': 'Per-detector numbers',
  'number[laser]': 'Per-laser numbers',
};

export const MAINTENANCE_STATE_LABEL: Record<MaintenanceState, string> = {
  not_tracked: 'Not tracked',
  no_record: 'No maintenance on record',
  ok: 'Maintenance OK',
  due_soon: 'Due soon',
  overdue: 'Overdue',
};

// Shown when a file turns out not to be a service report (a photo, a blank page, other paper).
export const NOT_A_SERVICE_REPORT = "This doesn't look like a service report. Choose another file.";
