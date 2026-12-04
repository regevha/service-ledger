import { ThemeToggle } from './components/ThemeToggle';
import { TopbarTabs } from './components/TopbarTabs';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, getAppConfig, listInstruments, type AppConfig, type Instrument, type ReportTemplate } from './api';
import { AdminScreen } from './components/AdminScreen';
import { AnalyticsScreen } from './components/AnalyticsScreen';
import { InstrumentManagerScreen } from './components/InstrumentManager';
import { IntakeFlow } from './components/IntakeFlow';
import { ReportsListScreen } from './components/ReportsListScreen';
import { HomeScreen } from './components/HomeScreen';
import { BatchIntake } from './components/BatchIntake';
import { TemplateManagerScreen } from './components/TemplateManager';
import { UnsavedChangesDialog } from './components/UnsavedChangesDialog';
import { ActiveSearchLine } from './components/ActiveSearch';
import { AskSheet, AskSheetButton } from './components/AskSheet';
import { PHONE_QUERY, useMediaQuery } from './hooks/useMediaQuery';
import { InstrumentAskContext } from './instrumentAskContext';
import type { InstrumentAsk } from './instrumentAsk';
import { KeptSearchGate, KeptSearchProvider } from './components/KeptSearchProvider';
import { NavigationGuardContext, type LeaveGuard } from './navigationGuard';
import type { ReportFilters } from './api';
import type { TemplateRequest } from './templateRequest';
import { chooseIntakeRoute, isPdfFile, type IntakeChoice } from './uploadFiles';
import './App.css';
import { ToastHost } from './components/ToastHost';

// Fallback only, for the brief window before GET /config resolves (or if it
// fails) — matches backend/app/config.py's own defaults so behavior is
// unchanged in that window. The real values always come from the backend
// from then on (see the config state below); this used to be two hardcoded
// constants with no connection to the backend's actual settings at all.
const DEFAULT_APP_CONFIG: AppConfig = {
  field_confidence_threshold: 0.7,
  classification_confidence_threshold: 0.85,
};

type View = 'home' | 'new' | 'reports' | 'analytics' | 'templates' | 'instruments' | 'admin' | 'more';
const VIEWS: View[] = ['home', 'new', 'reports', 'analytics', 'templates', 'instruments', 'admin', 'more'];

// Where the app is lives in the address bar (#/reports, #/reports/<report id>,
// #/reports/instrument/<instrument id>), so Refresh keeps the place, Back and Forward
// move between screens, and a report can be bookmarked or sent to a colleague.
interface Route {
  view: View;
  /** Reports and Admin have one: what is open on it. */
  sub: string;
}

function canonicalHash(hash: string) {
  return /^#\/?(?:batch|new\/queue)\/?$/.test(hash) ? '#/new' : hash;
}

function parseHash(hash: string): Route {
  const parts = canonicalHash(hash).replace(/^#\/?/, '').split('/').filter(Boolean);
  const view = VIEWS.find((v) => v === parts[0]) ?? 'home';
  return { view, sub: view === 'reports' || view === 'admin' ? parts.slice(1).join('/') : '' };
}

// The top-level app shell: the masthead, the view tabs, and the fleet list
// every tab below draws on. Each tab's own screen lives in its own file
// under components/ (AnalyticsScreen, TemplateManager, InstrumentManager,
// ReportsListScreen, IntakeFlow) — this file only owns what's genuinely
// shared across all of them: the instrument list (fetched once here and
// threaded down, so a create/edit anywhere refreshes it everywhere) and the
// app-wide confidence-threshold config.

export default function App() {
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [instrumentsLoading, setInstrumentsLoading] = useState(true);
  const [instrumentsError, setInstrumentsError] = useState<string | null>(null);
  const [config, setConfig] = useState<AppConfig>(DEFAULT_APP_CONFIG);

  // Independent of IntakeFlow's own internal phase state (upload → classify
  // → review → done) — `view` just switches which top-level screen is
  // showing. Switching to 'reports' and back leaves an in-progress intake
  // exactly where it was, since IntakeFlow stays mounted underneath.
  const [route, setRoute] = useState<Route>(() => parseHash(window.location.hash));
  const view = route.view;
  // Changing this discards the intake flow's state (and any work still running in it): "Cancel".
  const [intakeKey, setIntakeKey] = useState(0);
  // Keep queue data mounted through report review, but show it only inside the common intake screen.
  const [queueHost, setQueueHost] = useState<HTMLDivElement | null>(null);
  const [queueHasItems, setQueueHasItems] = useState(false);
  const [batchReviewHost, setBatchReviewHost] = useState<HTMLDivElement | null>(null);
  const [batchFooterHost, setBatchFooterHost] = useState<HTMLDivElement | null>(null);
  const [batchFinalizedReportId, setBatchFinalizedReportId] = useState<string | null>(null);
  const [manualBatchItem, setManualBatchItem] = useState<{ id: number; file: File } | null>(null);
  const [manualBatchResult, setManualBatchResult] = useState<{ itemId: number; reportId: string } | null>(null);
  const [homeFileProblem, setHomeFileProblem] = useState<string | null>(null);
  const [incomingFiles, setIncomingFiles] = useState<{ files: File[]; nonce: number } | null>(null);
  const [incomingSingleFiles, setIncomingSingleFiles] = useState<File[] | null>(null);
  // The single selection is read on IntakeFlow's mount. Clear it after that commit so Cancel cannot re-seed it.
  useEffect(() => {
    if (view === 'new' && incomingSingleFiles !== null) setIncomingSingleFiles(null);
  }, [view, incomingSingleFiles]);
  // Filters a plain-words request on Home turned into, waiting for the Reports screen to start with them.
  const [homeFilters, setHomeFilters] = useState<ReportFilters | null>(null);
  // A report waiting for a template of its own: the Templates tab opens a
  // prefilled form for it, and when a template is saved the intake flow reads
  // the report again (templateCreated; its nonce changes on every save).
  const [templateRequest, setTemplateRequest] = useState<TemplateRequest | null>(null);
  const [templateCreated, setTemplateCreated] = useState<{ template: ReportTemplate; nonce: number } | null>(null);

  // The screen on show reports its unsaved edits here (see navigationGuard.ts). Leaving it, by a tab, by the
  // browser's Back button or by one of its own buttons, asks first: Stay, Discard changes, or Save and leave.
  const guardRef = useRef<LeaveGuard | null>(null);
  const [pendingLeave, setPendingLeave] = useState<{ run: () => void; message: string; revert?: () => void } | null>(null);
  const [leaveSaving, setLeaveSaving] = useState(false);
  // The address the app is actually showing. The address bar can run ahead of it while the question is open.
  const shownHash = useRef(window.location.hash);

  const requestLeave = useCallback((run: () => void, opts: { message?: string; target?: View; revert?: () => void } = {}) => {
    const guard = guardRef.current;
    // The intake flow stays mounted on its own tab, so going there loses nothing.
    const losesEdits = guard?.dirty === true && !(guard.scope === 'new' && opts.target === 'new');
    if (!losesEdits) {
      run();
      return;
    }
    setPendingLeave({ run, message: opts.message ?? 'You have changes on this screen that are not saved.', revert: opts.revert });
  }, []);

  // Go to a screen: the address bar changes (a new history entry) and the app follows it.
  // `force` skips the question, for moves that lose nothing (the intake flow keeps its state while the
  // Templates tab builds a template for it).
  const navigate = useCallback(
    (next: View, sub = '', opts: { force?: boolean; onArrival?: () => void } = {}) => {
      const hash = `#/${next}${sub ? `/${sub}` : ''}`;
      const go = () => {
        opts.onArrival?.();
        // A pending template request only lives while the Templates tab is showing it.
        if (next !== 'templates') setTemplateRequest(null);
        shownHash.current = hash;
        if (window.location.hash !== hash) window.location.hash = hash;
        setRoute((r) => (r.view === next && r.sub === sub ? r : { view: next, sub }));
      };
      if (opts.force || window.location.hash === hash) go();
      else requestLeave(go, { target: next });
    },
    [requestLeave]
  );
  const selectView = (next: View) => navigate(next);
  const selectIntakeFiles = (files: File[], source: 'home' | 'new'): IntakeChoice => {
    const choice = chooseIntakeRoute(files);
    // Once a queue exists, the same picker can also add a single PDF to it.
    const next = queueHasItems && choice.kind === 'single' && files.length === 1 && isPdfFile(files[0])
      ? { kind: 'batch' as const } : choice;
    if (source === 'home') setHomeFileProblem(next.kind === 'problem' ? next.message : null);
    if (next.kind === 'problem') return next;
    if (next.kind === 'batch') {
      navigate('new', '', { onArrival: () => setIncomingFiles((prev) => ({ files, nonce: (prev?.nonce ?? 0) + 1 })) });
    } else if (source === 'home') {
      navigate('new', '', { onArrival: () => {
        setIncomingSingleFiles(files);
        setIntakeKey((k) => k + 1);
      } });
    }
    return next;
  };

  // A question about instruments ("more than 2 repairs this year") is answered on the Instruments tab, not by a report search.
  const [instrumentAsk, setInstrumentAsk] = useState<InstrumentAsk | null>(null);
  const instrumentAskApi = useMemo(
    () => ({
      ask: instrumentAsk,
      open: (next: InstrumentAsk) => {
        setInstrumentAsk(next);
        navigate('instruments');
      },
      clear: () => setInstrumentAsk(null),
    }),
    [instrumentAsk, navigate]
  );

  // On a phone the Ask box is a sheet opened from the top bar, on the screens that had the box (Home, Reports) and on Analytics, which shows the search.
  const phone = useMediaQuery(PHONE_QUERY);
  const [askOpen, setAskOpen] = useState(false);
  const askAvailable = phone && (view === 'home' || view === 'reports' || view === 'analytics');


  // Back, Forward, or an edited address.
  useEffect(() => {
    const initial = canonicalHash(window.location.hash);
    if (initial !== window.location.hash) window.history.replaceState(null, '', initial);
    shownHash.current = initial;
    const onHash = () => {
      const hash = canonicalHash(window.location.hash);
      if (hash === shownHash.current && hash === window.location.hash) return; // navigate() already moved the app there
      const previous = shownHash.current;
      const next = parseHash(hash);
      requestLeave(
        () => {
          if (window.location.hash !== hash) window.history.replaceState(null, '', hash);
          shownHash.current = hash;
          if (next.view !== 'templates') setTemplateRequest(null);
          setRoute(next);
        },
        // Staying puts the address bar back where the screen still is.
        { target: next.view, revert: () => window.history.replaceState(null, '', previous || '#/') }
      );
    };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, [requestLeave]);

  const guardApi = useMemo(
    () => ({
      setGuard: (guard: LeaveGuard | null) => {
        guardRef.current = guard;
      },
      confirmLeave: (leave: () => void, message?: string) => requestLeave(leave, { message }),
    }),
    [requestLeave]
  );

  async function saveAndLeave() {
    const pending = pendingLeave;
    if (!pending) return;
    setLeaveSaving(true);
    const saved = (await guardRef.current?.save()) ?? false;
    setLeaveSaving(false);
    setPendingLeave(null);
    // A failed save is shown on the screen itself, which is why the person stays.
    if (saved) pending.run();
    else pending.revert?.();
  }

  // A callback (not just an effect) because the Instruments tab creates and
  // edits rows in place — after a save there, this same list needs to
  // refetch so the Reports filter dropdown and the instrument detail page
  // (both fed by this one top-level `instruments` array) see the change
  // immediately instead of only after a full reload.
  const refreshInstruments = useCallback(() => {
    setInstrumentsLoading(true);
    return listInstruments()
      .then((list) => {
        setInstruments(list);
        setInstrumentsError(null);
      })
      .catch((e: unknown) => setInstrumentsError(e instanceof ApiError ? e.message : 'Could not load instruments.'))
      .finally(() => setInstrumentsLoading(false));
  }, []);

  useEffect(() => {
    void refreshInstruments();
  }, [refreshInstruments]);

  useEffect(() => {
    // Cosmetic-only if this never resolves (badge color / review-flagging),
    // so failure here just means staying on DEFAULT_APP_CONFIG rather than
    // surfacing a banner the way instrumentsError does above.
    getAppConfig()
      .then(setConfig)
      .catch(() => undefined);
  }, []);

  // A file dropped anywhere that is not the upload box would make the browser open it
  // in this tab and leave the app, losing a report that is half reviewed. Cancel that;
  // the upload box handles its own drops.
  useEffect(() => {
    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes('Files');
    const block = (e: DragEvent) => {
      if (hasFiles(e)) e.preventDefault();
    };
    window.addEventListener('dragover', block);
    window.addEventListener('drop', block);
    return () => {
      window.removeEventListener('dragover', block);
      window.removeEventListener('drop', block);
    };
  }, []);

  return (
    <KeptSearchProvider>
    <InstrumentAskContext.Provider value={instrumentAskApi}>
    <NavigationGuardContext.Provider value={guardApi}>
    <div className="wrap">
      <header className="topbar">
        <button type="button" className="masthead masthead-link" data-testid="masthead-home" aria-label="ServiceLedger, go to Home" onClick={() => selectView('home')}>
          <span className="mark" /> ServiceLedger
        </button>
        <TopbarTabs view={view} onSelect={selectView} />
        {view !== 'new' && (
          <button className="btn primary topbar-new" data-testid="topbar-new-report" onClick={() => selectView('new')}>
            + New report
          </button>
        )}
        {askAvailable && <AskSheetButton onOpen={() => setAskOpen(true)} />}
        <ThemeToggle />
      </header>

      <ActiveSearchLine view={view} />
      {askAvailable && askOpen && (
        <AskSheet
          onClose={() => setAskOpen(false)}
          onApply={(filters) => {
            // Reports and Analytics follow the kept search by themselves; Home opens Reports with it.
            if (view === 'home') {
              setHomeFilters(filters);
              navigate('reports');
            }
          }}
        />
      )}

      <ToastHost />

      <div className="app-shell">
        {/* The intake flow is rendered (hidden) while the Templates tab shows a
            request made from it, so the waiting report is still there when the
            template is saved; in every other case it is only mounted on its own
            tab, as before. */}
        {(view === 'new' || templateRequest !== null) && (
          <div hidden={view !== 'new'}>
            <IntakeFlow
              key={intakeKey}
              instruments={instruments}
              instrumentsError={instrumentsError}
              fieldConfidenceThreshold={config.field_confidence_threshold}
              classificationConfidenceThreshold={config.classification_confidence_threshold}
              liveClaude={config.live_claude !== false}
              onInstrumentAdded={refreshInstruments}
              templateCreated={templateCreated}
              initialFiles={manualBatchItem ? [manualBatchItem.file] : incomingSingleFiles ?? undefined}
              manualFileName={manualBatchItem?.file.name}
              onManualFinalized={manualBatchItem ? (reportId) => {
                setManualBatchResult({ itemId: manualBatchItem.id, reportId });
              } : undefined}
              onCreateTemplate={(request) => {
                setTemplateRequest(request);
                navigate('templates', '', { force: true });
              }}
              onSelectFiles={(files) => selectIntakeFiles(files, 'new')}
              queueHostRef={setQueueHost}
              queueHasItems={queueHasItems}
              onOpenReport={(reportId) => navigate('reports', reportId)}
              onViewInstrument={(instrumentId) => navigate('reports', `instrument/${instrumentId}`)}
              onCancel={() => {
                setManualBatchItem(null);
                setIntakeKey(k => k + 1);
              }}
            />
          </div>
        )}
        <BatchIntake host={queueHost} active={view === 'new' && queueHost !== null} incoming={incomingFiles}
          reviewHost={batchReviewHost} reviewFooterHost={batchFooterHost} reviewReportId={view === 'reports' ? route.sub : ''} finalizedReportId={batchFinalizedReportId} onBackToUpload={() => navigate('new')} manualResult={manualBatchResult}
          onManualReview={(id, file) => {
            setManualBatchItem({ id, file });
            setIntakeKey(k => k + 1);
          }}
          technician="" onHasItems={setQueueHasItems} onOpenReport={(reportId) => navigate('reports', reportId)} />
        {view === 'home' && (
          <HomeScreen
            instruments={instruments}
            instrumentsLoading={instrumentsLoading}
            onOpenReport={(reportId) => navigate('reports', reportId)}
            onOpenInstrument={(instrumentId) => navigate('reports', `instrument/${instrumentId}`)}
            onOpenReports={() => selectView('reports')}
            onOpenInstruments={() => selectView('instruments')}
            onAsk={(filters) => {
              setHomeFilters(filters);
              navigate('reports');
            }}
            onFiles={(files) => selectIntakeFiles(files, 'home')}
            fileProblem={homeFileProblem}
          />
        )}
        {view === 'analytics' && (
          <KeptSearchGate>
            <AnalyticsScreen />
          </KeptSearchGate>
        )}
        {view === 'admin' && <AdminScreen instruments={instruments} section={route.sub} onSection={(sub) => navigate('admin', sub)} />}
        {view === 'more' && (
          <nav className="more-screen" aria-label="More" data-testid="more-screen">
            <h1 className="more-title">More</h1>
            <button type="button" className="more-item" onClick={() => selectView('home')}>
              <span><strong>Home</strong><small>What needs your attention</small></span>
            </button>
            <button type="button" className="more-item" onClick={() => selectView('templates')}>
              <span><strong>Templates</strong><small>What we read from each report type</small></span>
            </button>
            <button type="button" className="more-item" onClick={() => selectView('admin')}>
              <span><strong>Admin</strong><small>Data export, field aliases</small></span>
            </button>
          </nav>
        )}
        {view === 'templates' && (
          <TemplateManagerScreen
            knownModels={[...new Set(instruments.map((i) => i.model))].sort()}
            request={templateRequest}
            onRequestClose={(saved) => {
              setTemplateRequest(null);
              // Saved or cancelled, the waiting report is on the New report tab:
              // after a save it reads itself again with the new template.
              if (saved) setTemplateCreated({ template: saved, nonce: Date.now() });
              navigate('new', '', { force: true });
            }}
          />
        )}
        {view === 'instruments' && (
          <InstrumentManagerScreen
            instruments={instruments}
            loading={instrumentsLoading}
            error={instrumentsError}
            onRefresh={refreshInstruments}
            onOpenTrend={(instrumentId) => navigate('reports', `instrument/${instrumentId}/trend`)}
          />
        )}
        {view === 'reports' && (
          <KeptSearchGate>
            <ReportsListScreen
              instruments={instruments}
              fieldConfidenceThreshold={config.field_confidence_threshold}
              path={route.sub}
              batchReviewHostRef={setBatchReviewHost}
              batchFooterHostRef={setBatchFooterHost}
              onReportFinalized={setBatchFinalizedReportId}
              onPath={(sub) => navigate('reports', sub)}
              initialFilters={homeFilters ?? undefined}
              onInitialFiltersUsed={() => setHomeFilters(null)}
            />
          </KeptSearchGate>
        )}
      </div>

      {pendingLeave && (
        <UnsavedChangesDialog
          message={pendingLeave.message}
          busy={leaveSaving}
          onStay={() => {
            pendingLeave.revert?.();
            setPendingLeave(null);
          }}
          onDiscard={() => {
            const run = pendingLeave.run;
            setPendingLeave(null);
            run();
          }}
          onSave={() => void saveAndLeave()}
        />
      )}
    </div>
    </NavigationGuardContext.Provider>
    </InstrumentAskContext.Provider>
    </KeptSearchProvider>
  );
}
