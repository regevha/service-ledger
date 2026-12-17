import { DraftActions, type DraftProgress } from './review/DraftActions';
import { sharedExcerpt } from './review/sharedExcerpt';
import { useReviewKeyboard } from '../hooks/useReviewKeyboard';
import { reviewSections } from './review/reviewSections';
import { Fragment, useContext, useEffect, useRef, useState, type ComponentProps, type ReactNode } from 'react';
import { createDocumentViewport, DocumentViewport } from '../hooks/useDocumentViewport';
import { Notice } from './Notice';
import { ReadOnlyContext } from './FieldEditor';
import { OriginalScanDialog, ScanSplit, useScanPreview } from './ScanPreview';
import { OriginalCheckViewer } from './review/OriginalCheckViewer';
import { ReviewSearchBar } from './ReviewSearchBar';
import { useReviewSearch } from '../hooks/useReviewSearch';
import { useFieldLocations } from '../hooks/useFieldLocations';
import { SourceExcerpt } from './review/SourceExcerpt';
import { REPORT_TYPE_LABEL } from '../labels';
import { fieldLabel } from '../fieldLabels';
import { markFor, sameValue, type FieldMark } from '../reviewMarks';
import { FieldsOnPage } from './review/FieldsOnPage';
import type { ReportTemplate } from '../api';
import { AttentionStrip } from './review/AttentionStrip';
import { EditConfirm } from './review/ConfirmBanners';
import { ReportDateField } from './review/ReportDateField';
import { DowntimeFields } from './review/DowntimeFields';
import type { DowntimeEntry } from '../downtime';
import { ReviewActions } from './review/ReviewActions';
import { ReviewField } from './review/ReviewField';
import { ReviewHeader } from './review/ReviewHeader';
import { ReviewRail } from './review/ReviewRail';
import { ScanPages } from './ScanPages';

/**
 * The field-by-field review/correction UI (§5) — shared between the live
 * intake flow (IntakeFlow.tsx, right after extraction) and an
 * already-saved report opened from the Reports tab (ReportDetailScreen.tsx).
 * The call sites use the same persisted confidence and explicit checks.
 */
const isEmptyValue = (v: unknown) => v === undefined || v === null || v === '' || (Array.isArray(v) && v.length === 0);

export function ReviewScreen(props: ComponentProps<typeof ReviewScreenContents>) {
  const intakeViewport = useContext(DocumentViewport);
  const [reportViewport] = useState(createDocumentViewport);
  return (
    <DocumentViewport.Provider value={intakeViewport ?? reportViewport}>
      <ReviewScreenContents {...props} />
    </DocumentViewport.Provider>
  );
}

function ReviewScreenContents({
  template,
  fields,
  reportDate,
  onReportDateChange,
  downtime,
  onDowntimeChange,
  downtimeDays = null,
  downtimeSaved = true,
  fieldConfidences,
  checkedFields,
  onCheckedFieldsChange,
  fieldConfidenceThreshold,
  placeholderValues = false,
  onChange,
  onSave,
  draft,
  title,
  titleMeta,
  documentDetails,
  originalScanUrl,
  pdfUrl,
  scanInlineUrl,
  scanAttachmentId,
  readOnly = false,
  onEdit,
  onCancelEdit,
  linksInMenu = false,
  headerActions,
  extractionSeconds,
  busy = null,
  saveError = null,
  onRetrySave,
  instrumentLine,
  onChangeInstrument,
  onBack,
  backLabel,
}: {
  template: ReportTemplate;
  fields: Record<string, unknown>;
  // The service-visit date (Report.report_date) — not a template field, but
  // read off the document by the same extraction call, so it's reviewed and
  // corrected here alongside them. Its extraction confidence arrives in
  // fieldConfidences under the key "report_date" (a field name the backend
  // reserves, so it can't clash with a template field). YYYY-MM-DD or null.
  reportDate: string | null;
  onReportDateChange: (value: string | null) => void;
  // Repair reports only (undefined otherwise): the fault date and halves, and the server's number of working days.
  downtime?: DowntimeEntry;
  onDowntimeChange?: (value: DowntimeEntry) => void;
  downtimeDays?: number | null;
  downtimeSaved?: boolean;
  fieldConfidences: Record<string, number>;
  checkedFields: string[];
  onCheckedFieldsChange: (fields: string[]) => void;
  fieldConfidenceThreshold: number;
  // True when extraction ran without an API key: the values and their
  // confidences are placeholders, not reads of the document, so badges say
  // "placeholder" and a notice asks the technician to fill everything in.
  placeholderValues?: boolean;
  onChange: (name: string, value: unknown) => void;
  onSave: () => void;
  draft?: DraftProgress;
  // A saved report can supply its own title and metadata.
  title?: ReactNode;
  // A muted line under `title` (date and status of a saved report).
  titleMeta?: ReactNode;
  documentDetails?: ReactNode;
  // Link to the scanned original this review screen's values came from.
  // Undefined hides the link — covers the brief window during live intake
  // before the attachment finishes uploading.
  originalScanUrl?: string;
  // §7/§11: a formatted PDF of this exact report, always available once a
  // template's resolved (GET /reports/{id}/pdf only 409s on that) — unlike
  // originalScanUrl, this is never undefined-because-still-uploading, since
  // the review screen itself only renders once `template` exists.
  pdfUrl?: string;
  // The same scan, for showing beside the fields on a wide screen (the attachment's inline URL).
  // Undefined (or a narrow screen) falls back to the "View original scan" link alone.
  scanInlineUrl?: string;
  // The scan's attachment id, for the phone's Fields | Scan switch (page images).
  scanAttachmentId?: string;
  // A finalized report opens read-only: its fields can't be typed into until Edit is pressed.
  readOnly?: boolean;
  onEdit?: () => void;
  // Shown while a finalized report is being edited: throws the changes away.
  onCancelEdit?: () => void;
  // On a phone the report screen's "⋯" menu carries these two links instead.
  linksInMenu?: boolean;
  headerActions?: ComponentProps<typeof ReviewHeader>['actions'];
  // How long reading the document into these fields took, in seconds. Null or undefined: nothing to say.
  extractionSeconds?: number | null;
  // A save or finalize request is in flight. The screen stays where it is (so the scan view, the
  // "checked" marks and the scroll position survive); the buttons just show the progress and wait.
  busy?: 'save' | 'finalize' | null;
  // Why the last save or finalize failed. Shown on this screen with a retry; nothing typed is lost.
  saveError?: string | null;
  onRetrySave?: () => void;
  /** Intake only: which unit the report is on and how it was found, with a way back to change it. */
  instrumentLine?: string;
  onChangeInstrument?: () => void;
  /** Back navigation in the heading row. */
  onBack?: () => void;
  backLabel?: string;
}) {
  // A low-confidence field stays flagged until the technician explicitly marks it checked.
  // Editing the value does not count: they may have typed over it without looking at the scan.
  const checked = new Set(checkedFields);
  const clearCheck = (name: string) => {
    if (checked.has(name)) onCheckedFieldsChange(checkedFields.filter((field) => field !== name));
  };
  // A finalized report is the record; opening it for changes asks first.
  const [confirmingEdit, setConfirmingEdit] = useState(false);
  const markChecked = (name: string) => {
    onCheckedFieldsChange([...checked, name]);
    // The button disappears once the field is checked; keep the keyboard where it was, on the field.
    const el = listRef.current?.querySelector<HTMLElement>(`[data-field="${name}"]`);
    if (draft && phone) {
      // Checking a value should not summon the phone keyboard again.
      el?.focus({ preventScroll: true });
    } else el?.querySelector<HTMLElement>('input, textarea, select')?.focus({ preventScroll: true });
  };
  // Fields a person fills in (not printed on the form): the model's value is only a
  // suggestion, so it is flagged whatever its confidence, until marked as checked.
  const personFields = new Set(template.field_schema.fields.filter((f) => f.filled_by_person).map((f) => f.name));
  // Fields that may be left empty (root cause): empty is a fine answer, not a doubt.
  const optionalFields = new Set(template.field_schema.fields.filter((f) => f.optional).map((f) => f.name));
  const isFlagged = (name: string) => {
    if (checked.has(name)) return false;
    if (personFields.has(name) && !readOnly) return true;
    if (optionalFields.has(name) && isEmptyValue(fields[name])) return false;
    const confidence = fieldConfidences[name];
    return confidence !== undefined && confidence < fieldConfidenceThreshold;
  };
  const reportDateConfidence = fieldConfidences.report_date;
  const reportDateFlagged = isFlagged('report_date');
  const flaggedCount =
    template.field_schema.fields.filter((f) => isFlagged(f.name)).length + (reportDateFlagged ? 1 : 0);
  const heading = title ?? REPORT_TYPE_LABEL[template.report_type];
  const meta = titleMeta ?? (title === undefined && flaggedCount === 0 ? 'Check the values against the scan' : undefined);

  const viewport = useContext(DocumentViewport);
  const compact = Boolean(draft);
  const standard = useScanPreview(scanInlineUrl, scanAttachmentId, false);
  // Draft excerpts open the same dialog at all widths, regardless of old scan preferences.
  const preview = compact ? { ...standard, showScan: false, phoneScan: Boolean(scanAttachmentId) } : standard;
  const { phone } = preview;

  // The fields drawn on the page: what each is called, how much it needs a person, and which one is pointed at.
  // "Changed" means changed since this screen opened, which is what the person did here.
  const [opened] = useState(() => ({ fields, reportDate }));
  const labels: Record<string, string> = { report_date: 'Service date' };
  const marks: Record<string, FieldMark> = {
    report_date: markFor(!sameValue(reportDate, opened.reportDate), reportDateFlagged),
  };
  for (const f of template.field_schema.fields) {
    labels[f.name] = fieldLabel(f.name, f.unit);
    marks[f.name] = markFor(!sameValue(fields[f.name], opened.fields[f.name]), isFlagged(f.name));
  }
  const [hovered, setHovered] = useState<string | null>(null);
  const [focused, setFocused] = useState<string | null>(null);
  const returnField = useRef<string | null>(null);
  const inlineSource = !readOnly && !preview.showScan;
  const fieldLocations = useFieldLocations(readOnly && !preview.showScan ? undefined : scanAttachmentId);
  function hasSource(name: string) {
    const locations = fieldLocations.locations;
    if (!locations || personFields.has(name)) return false;
    if (locations.excerpts != null) return Boolean(locations.excerpts[name]);
    const position = locations.fields[name];
    return Boolean(position?.rects.length && !position.ambiguous);
  }
  const hasInlineSource = (name: string) => inlineSource && hasSource(name);
  const nameAt = (target: EventTarget | null) => (target instanceof Element ? target.closest<HTMLElement>('[data-field]')?.dataset.field ?? null : null);

  // "Next ↓" walks the fields that need attention, one press at a time, wrapping round.
  const listRef = useRef<HTMLDivElement>(null);
  useReviewKeyboard(listRef, phone);
  const nextFlagged = useRef(-1);
  // Find-on-screen over the values. Not offered where the field list is not showing (the phone's Scan view).
  const search = useReviewSearch(listRef, preview.phoneView === 'fields', fields, reportDate);
  // Toggling the desktop viewer must never move fields between sections.
  const fieldNames = template.field_schema.fields.map(f => f.name);
  const evidence = fieldLocations.locations?.excerpts;
  const timeFields = fieldNames.filter(name => (name === 'labor_hours' || name === 'travel_hours') && hasSource(name));
  const dateWithHours = !readOnly && hasSource('report_date') && evidence?.report_date?.kind === 'timesheet' &&
    Boolean(sharedExcerpt(['report_date', ...timeFields], evidence));
  const sections = reviewSections(fieldNames, scanAttachmentId && !readOnly ? hasSource : undefined, dateWithHours);
  const [sectionStart, setSectionStart] = useState('report_date');
  const sectioned = !readOnly && phone && sections.length > 1 && !search.open;
  const guided = draft && !readOnly ? draft : undefined;
  const sectionIndex = guided ? Math.min(guided.section, sections.length - 1) : Math.max(0, sections.findIndex(section => section.names.includes(sectionStart)));
  const indexes = new Map(template.field_schema.fields.map((f, index) => [f.name, index]));
  const sectionNav = useRef<HTMLElement>(null);
  function changeSection(index: number) {
    if (guided) guided.changeSection(index);
    else setSectionStart(sections[index].names[0]);
    requestAnimationFrame(() => {
      sectionNav.current?.scrollIntoView({ block: 'start' });
      (sectionNav.current?.querySelector('select') ?? sectionNav.current)?.focus({ preventScroll: true });
    });
  }
  function goToField(name: string) {
    if (sectioned) {
      if (guided) guided.changeSection(Math.max(0, sections.findIndex(group => group.names.includes(name))));
      else setSectionStart(name);
      requestAnimationFrame(() => focusField(name));
    } else focusField(name);
  }
  function focusField(name: string) {
    const el = listRef.current?.querySelector<HTMLElement>(`[data-field="${CSS.escape(name)}"]`);
    if (!el) return;
    el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    el.querySelector<HTMLElement>('input, textarea, select')?.focus({ preventScroll: true });
  }
  const flaggedList = sections.flatMap(group => group.names).filter(isFlagged)
    .map(name => ({ name, label: labels[name] }));
  const pending = sectioned ? flaggedList.filter(f => sections[sectionIndex].names.includes(f.name)) : flaggedList;
  const missed = sections.findIndex((group, i) => i < sectionIndex && group.names.some(isFlagged));
  const currentGroup = sections[sectionIndex];
  // A long list can put the last unchecked value below the fold.
  const confirmInBar = Boolean(guided && phone && pending.length === 1 && missed < 0 &&
    !(currentGroup.useOriginal && currentGroup.names.length > 1));
  const hasNextSection = sectioned && sectionIndex < sections.length - 1;
  function advanceOnCheck(name: string) {
    if (guided && sectioned) return false;
    if (sectioned) return hasNextSection && sections[sectionIndex].names.at(-1) === name;
    return hasInlineSource(name) && flaggedCount > 1;
  }
  function checkField(name: string) {
    const remaining = flaggedList.filter((field) => field.name !== name);
    const currentIndex = flaggedList.findIndex((field) => field.name === name);
    const next = remaining[currentIndex] ?? remaining[0];
    markChecked(name);
    if (!advanceOnCheck(name)) return;
    if (sectioned) {
      changeSection(sectionIndex + 1);
      return;
    }
    if (!next) return;
    requestAnimationFrame(() => {
      const field = listRef.current?.querySelector<HTMLElement>(`[data-field="${CSS.escape(next.name)}"]`);
      field?.scrollIntoView({ block: preview.phone ? 'start' : 'nearest' });
      field?.focus({ preventScroll: true });
    });
  }

  function openFullScan(name: string) {
    returnField.current = name;
    const evidence = fieldLocations.locations?.excerpts?.[name];
    if (viewport && evidence && scanAttachmentId) {
      const previous = viewport.read(scanAttachmentId);
      const fit = compact && phone;
      // Reopening this excerpt should keep the reader's pan and zoom.
      if (!fit || previous?.sourceField !== name) {
        const zoom = fit ? Math.max(1, Math.min(2.5, Math.floor(3.7 / evidence.crop.w) / 4)) : previous?.zoom ?? 1;
        const center = evidence.crop.x + evidence.crop.w / 2;
        viewport.write({
          attachmentId: scanAttachmentId, sourceField: fit ? name : undefined, page: evidence.page, zoom,
          x: fit && zoom > 1 ? Math.max(0, Math.min(1, (center * zoom - .5) / (zoom - 1))) : center, y: 0,
          withinPage: Math.max(0, evidence.crop.y - 0.12),
        });
      }
    }
    if (preview.phoneScan) {
      preview.setPhoneView('scan');
    } else {
      if (!preview.scanOpen) preview.revealScan();
      preview.setScanMode('fields');
    }
  }

  function returnToSource() {
    const sourceField = returnField.current;
    returnField.current = null;
    if (!sourceField) return;
    requestAnimationFrame(() => {
      const field = listRef.current?.querySelector<HTMLElement>(`[data-field="${CSS.escape(sourceField)}"]`);
      const group = field?.closest<HTMLElement>('.shared-evidence');
      (group ?? field)?.querySelector<HTMLButtonElement>('.review-source-open')?.focus({ preventScroll: true });
      (group ?? field)?.scrollIntoView({ block: 'start' });
    });
  }

  function fieldSource(name: string) {
    if (!scanAttachmentId || !hasInlineSource(name)) return null;
    return (
      <div className="review-field-source">
        <SourceExcerpt
          singlePage={fieldLocations.locations?.page_count === 1}
          attachmentId={scanAttachmentId}
          label={labels[name]}
          manual={personFields.has(name)}
          excerpt={fieldLocations.locations?.excerpts?.[name]}
          location={fieldLocations.locations?.excerpts == null ? fieldLocations.locations?.fields[name] : undefined}
          loading={fieldLocations.loading}
          onOpen={() => openFullScan(name)}
        />
      </div>
    );
  }
  function renderField(name: string, source: ReactNode) {
    if (name === 'report_date') return (
      <Fragment key={name}>
        <ReportDateField
          source={source}
          compact={compact || readOnly} confirmInBar={confirmInBar}
          advanceOnCheck={advanceOnCheck('report_date')}
          flagged={!readOnly && reportDateFlagged}
          checked={checked.has('report_date')}
          readOnly={readOnly}
          confidence={reportDateConfidence}
          threshold={fieldConfidenceThreshold}
          placeholderValues={placeholderValues}
          value={reportDate}
          onChange={(value) => {
            if (!sameValue(value, reportDate)) clearCheck('report_date');
            onReportDateChange(value);
          }}
          onMarkChecked={() => checkField('report_date')}
        />
        {downtime && onDowntimeChange && (
          <DowntimeFields value={downtime} onChange={onDowntimeChange} days={downtimeDays} saved={downtimeSaved} readOnly={readOnly} />
        )}
      </Fragment>
    );
    const i = indexes.get(name)!;
    const field = template.field_schema.fields[i];
    return (
      <ReviewField
        key={field.name}
        source={source}
        compact={compact || readOnly} confirmInBar={confirmInBar}
        advanceOnCheck={advanceOnCheck(field.name)}
        field={field}
        index={i}
        confidence={fieldConfidences[field.name]}
        flagged={!readOnly && isFlagged(field.name)}
        checked={checked.has(field.name)}
        readOnly={readOnly}
        isPersonField={personFields.has(field.name)}
        threshold={fieldConfidenceThreshold}
        placeholderValues={placeholderValues}
        value={fields[field.name]}
        onChange={(value) => {
          if (!sameValue(value, fields[field.name])) clearCheck(field.name);
          onChange(field.name, value);
        }}
        onMarkChecked={() => checkField(field.name)}
      />
    );
  }
  const saveErrorRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (saveError) saveErrorRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }, [saveError]);
  function goToNextFlagged() {
    if (!flaggedList.length) return;
    nextFlagged.current = (nextFlagged.current + 1) % flaggedList.length;
    goToField(flaggedList[nextFlagged.current].name);
  }

  return (
    <div className={title === undefined ? 'section intake-review' : 'section'}>
      <ReviewHeader
        compact={compact}
        actions={headerActions}
        heading={heading}
        meta={meta}
        extractionSeconds={extractionSeconds}
        instrumentLine={instrumentLine}
        onChangeInstrument={onChangeInstrument}
        onBack={onBack}
        backLabel={backLabel}
        search={search}
        preview={preview}
        originalScanUrl={originalScanUrl}
        pdfUrl={pdfUrl}
        linksInMenu={linksInMenu}
      />

      {search.open && (
        <ReviewSearchBar
          query={search.query}
          count={search.count}
          current={search.current}
          inputRef={search.inputRef}
          onChange={search.changeQuery}
          onNext={search.next}
          onPrevious={search.previous}
          onClose={search.closeSearch}
        />
      )}

      {placeholderValues && (
        <Notice tone="warn" id="placeholder-notice">
          {readOnly ? 'This report was created with placeholder values.' :
            'No API key is set, so these values are placeholders, not read from the document. Check every field against the scan.'}
        </Notice>
      )}

      {saveError && (
        <div role="alert" ref={saveErrorRef}>
          <Notice
            tone="crit"
            id="save-error"
            actions={
              onRetrySave && (
                <button type="button" className="btn small" onClick={onRetrySave} disabled={busy !== null}>
                  Try again
                </button>
              )
            }
          >
            {saveError}
          </Notice>
        </div>
      )}

      {documentDetails}

      {!sectioned && !readOnly && flaggedCount > 0 && (
        <AttentionStrip flaggedCount={flaggedCount} flaggedList={flaggedList} onGo={goToField} />
      )}

      <OriginalScanDialog preview={preview} onReturn={returnToSource} />

      <ScanSplit
        preview={preview}
        scanPages={fieldLocations.kind === 'text' && scanAttachmentId
          ? <ScanPages attachmentId={scanAttachmentId} searchable /> : undefined}
        scanOverride={
          preview.showScan && scanAttachmentId && !fieldLocations.loading && fieldLocations.kind !== 'text' ? (
            <FieldsOnPage
              key={scanAttachmentId}
              attachmentId={scanAttachmentId}
              fieldLocations={fieldLocations}
              marks={marks}
              labels={labels}
              active={hovered ?? focused}
              reveal={hovered === null}
              onHover={setHovered}
              onPick={goToField}
            />
          ) : undefined
        }
        rail={
          <ReviewRail template={template} reportDateFlagged={reportDateFlagged} isFlagged={isFlagged} checked={checked} readOnly={readOnly} onGo={goToField} />
        }
      >
      <ReadOnlyContext.Provider value={readOnly}>
      <div
        className={`field-list${compact || readOnly ? ' compact-review' : ''}${readOnly ? ' read-only' : ''}`}
        inert={busy === 'finalize'}
        data-testid="field-list"
        data-read-only={readOnly ? 'true' : undefined}
        ref={listRef}
        onMouseOver={(e) => setHovered(nameAt(e.target))}
        onMouseLeave={() => setHovered(null)}
        onFocus={(e) => setFocused(nameAt(e.target))}
        onBlur={(e) => {
          if (nameAt(e.relatedTarget) === null) setFocused(null);
        }}
      >
        {fieldLocations.loading ? <div role="status" className="working-panel">Finding original pages…</div> : sectioned && guided ? (
          <nav className="review-sections draft-step" aria-label="Review progress" tabIndex={-1} ref={sectionNav}>
            <strong>{currentGroup.names.length === 1 && labels[currentGroup.names[0]] === currentGroup.title
              ? 'Review' : currentGroup.title}</strong>
            <span>{sectionIndex + 1} / {sections.length}</span>
            <div aria-hidden="true">{sections.map((group, i) => (
              <i key={group.names[0]} data-active={i <= sectionIndex || undefined} />
            ))}</div>
          </nav>
        ) : sectioned ? (
          <nav className="review-sections" aria-label="Review sections" ref={sectionNav}>
            <select aria-label="Review section" value={sectionIndex} onChange={e => changeSection(Number(e.target.value))}>
              {sections.map(({ title, names }, index) => {
                const count = readOnly ? 0 : names.filter(isFlagged).length;
                return <option key={names[0]} value={index} aria-label={`${title}, ${index + 1} of ${sections.length}${count ? `, ${count} flagged` : ''}`}>
                  {`${index + 1}/${sections.length} · ${title}${count ? ' · ⚑ ' + count : ''}`}
                </option>;
              })}
            </select>
          </nav>
        ) : (
        !compact && <div className="field-list-head">
          <h2 className="field-list-title">What the report says</h2>
          <span className="field-list-count" data-testid="checked-count" aria-live="polite">
            {readOnly ? `${template.field_schema.fields.length + 1} fields` : `${flaggedCount} of ${template.field_schema.fields.length + 1} flagged for review`}
          </span>
        </div>
        )}
        {!readOnly && Object.keys(fieldConfidences).length === 0 && (
          <p className="hint-text">Extraction confidence is unavailable. Check the values against the scan.</p>
        )}
        {!fieldLocations.loading && sections.map(({ names, useOriginal, title }, index) => {
          if (sectioned && sectionIndex !== index) return null;
          if (useOriginal && scanAttachmentId) return (
            <section key="original" className="original-check" aria-label={title}>
              {!sectioned && <h3>{title}</h3>}
              {!preview.showScan && (
                <OriginalCheckViewer attachmentId={scanAttachmentId} originalUrl={originalScanUrl} />
              )}
              <div className="original-check-fields">
                {names.map(name => renderField(name, null))}
              </div>
            </section>
          );
          const shared = scanAttachmentId && names.every(hasInlineSource)
            ? sharedExcerpt(names, fieldLocations.locations?.excerpts) : undefined;
          const current = names.indexOf(focused ?? hovered ?? '');
          const hours = shared?.excerpt.pairs?.length === 2 &&
            names.includes('labor_hours') && names.includes('travel_hours');
          return (
            <div key={names[0]} className={shared ? 'shared-evidence' : 'review-group'}>
              {shared && scanAttachmentId && (
                <SourceExcerpt
                  singlePage={fieldLocations.locations?.page_count === 1}
                  attachmentId={scanAttachmentId}
                  label={names.map(name => labels[name]).join(' and ')}
                  manual={false}
                  excerpt={shared.excerpt}
                  activeExcerpt={shared.items[current]}
                  loading={false}
                  onOpen={() => openFullScan(names[current] ?? names[0])}
                />
              )}
              <div className={shared ? (hours ? 'shared-editors hours-editors' : 'shared-editors') : 'review-group'}>
                {names.map(name => renderField(name, shared ? null : fieldSource(name)))}
              </div>
            </div>
          );
        })}
      </div>
      </ReadOnlyContext.Provider>


      {confirmingEdit && onEdit && readOnly && (
        <EditConfirm onEdit={() => { setConfirmingEdit(false); onEdit(); }} onClose={() => setConfirmingEdit(false)} />
      )}

      {fieldLocations.loading ? null : guided && phone && search.open ? (
        <div className="review-actions"><button className="btn" onClick={search.closeSearch}>Back to review</button></div>
      ) : guided ? (
        <DraftActions
          draft={guided}
          back={busy !== 'finalize' && sectioned && sectionIndex > 0 ? () => changeSection(sectionIndex - 1) : undefined}
          confirm={confirmInBar}
          next={hasNextSection ? () => {
            if (confirmInBar) onCheckedFieldsChange([...checked, pending[0].name]);
            changeSection(sectionIndex + 1);
          } : undefined}
          pending={confirmInBar ? 0 : pending.length}
          missed={sectioned && missed >= 0 && !pending.length}
          review={() => { if (missed >= 0) changeSection(missed); }}
          finish={confirmInBar ? () => guided.finish([...checked, pending[0].name]) : flaggedCount === 0 ? () => guided.finish(checkedFields) : undefined}
        />
      ) : (
        <ReviewActions
          readOnly={readOnly}
          flaggedCount={flaggedCount}
          busy={busy}
          confirmingEdit={confirmingEdit}
          onNext={goToNextFlagged}
          nextSection={hasNextSection ? sections[sectionIndex + 1].title : undefined}
          onNextSection={() => changeSection(sectionIndex + 1)}
          onAskEdit={onEdit ? () => setConfirmingEdit(true) : undefined}
          onCancelEdit={onCancelEdit}
          onSave={onSave}
        />
      )}
      </ScanSplit>
    </div>
  );
}
