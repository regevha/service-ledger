import { ThemeToggle } from './components/ThemeToggle';
import { TopbarTabs } from './components/TopbarTabs';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, getAppConfig, listInstruments, type AppConfig, type Instrument, type ReportTemplate } from './api';
import { AdminScreen } from './components/AdminScreen';
import { ModelProviderPrompt, useModelProviderStatus } from './components/ModelProviderSettings';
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

type View = 'home' | 'new' | 'batch' | 'reports' | 'analytics' | 'admin' | 'more';
const VIEWS: View[] = ['home', 'new', 'batch', 'reports', 'analytics', 'admin', 'more'];
// Templates and Instruments had tabs of their own until SL-240; they now live only under Admin > Setup (owner, #675).
// Their old addresses (#/templates, #/instruments and anything under them) open the same screens inside Admin.
const MOVED_TO_ADMIN = ['templates', 'instruments'];

// Where the app is lives in the address bar (#/reports, #/reports/<report id>,
// #/reports/instrument/<instrument id>), so Refresh keeps the place, Back and Forward
// move between screens, and a report can be bookmarked or sent to a colleague.
interface Route {
  view: View;
  /** Reports and Admin have one: what is open on it. */
  sub: string;
}

function parseHash(hash: string): Route {
  const parts = hash.replace(/^#\/?/, '').split('/').filter(Boolean);
  if (MOVED_TO_ADMIN.includes(parts[0])) return { view: 'admin', sub: parts.join('/') };
  const view = VIEWS.find((v) => v === parts[0]) ?? 'home';
  return { view, sub: view === 'reports' || view === 'admin' || view === 'new' ? parts.slice(1).join('/') : '' };
}

function hashOf(route: Route): string {
  return `#/${route.view}${route.sub ? `/${route.sub}` : ''}`;
}

/** An old Templates or Instruments address: the address bar is set to its place in Admin, without a new history entry. */
function movedToAdmin(hash: string): boolean {
  return MOVED_TO_ADMIN.includes(hash.replace(/^#\/?/, '').split('/')[0]);
}

/** The route the address bar names, after putting an old Templates or Instruments address right. */
function routeFromAddress(): Route {
  const hash = window.location.hash;
  const route = parseHash(hash);
  if (movedToAdmin(hash)) window.history.replaceState(null, '', hashOf(route));
  return route;
}

/** Admin is showing the Templates screen (where a waiting report's template request is shown). */
function showsTemplates(view: View, sub: string): boolean {
  return view === 'admin' && sub.split('/')[0] === 'templates';
}

// The top-level app shell: the masthead, the view tabs, and the fleet list
// every tab below draws on. Each tab's own screen lives in its own file
// under components/ (AnalyticsScreen, TemplateManager, InstrumentManager,
// ReportsListScreen, IntakeFlow) — this file only owns what's genuinely
// shared across all of them: the instrument list (fetched once here and
// threaded down, so a create/edit anywhere refreshes it everywhere) and the
// app-wide confidence-threshold config.

export default function App() {
  const providerStatus = useModelProviderStatus();
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [instrumentsLoading, setInstrumentsLoading] = useState(true);
  const [instrumentsError, setInstrumentsError] = useState<string | null>(null);
  const [config, setConfig] = useState<AppConfig>(DEFAULT_APP_CONFIG);

  // Independent of IntakeFlow's own internal phase state (upload → classify
  // → review → done) — `view` just switches which top-level screen is
  // showing. Switching to 'reports' and back leaves an in-progress intake
  // exactly where it was, since IntakeFlow stays mounted (hidden) once opened.
  const [route, setRoute] = useState<Route>(routeFromAddress);
  const view = route.view;
  const viewRef = useRef(view);
  // Changing this discards the intake flow's state (and any work still running in it): "Cancel".
  const [intakeKey, setIntakeKey] = useState(0);
  const [resumeReportId, setResumeReportId] = useState<string | undefined>(() => route.view === 'new' ? route.sub || undefined : undefined);
  const resumeRef = useRef(resumeReportId);
  // For the callbacks below, which run after the render that changed these.
  useEffect(() => {
    viewRef.current = view;
    resumeRef.current = resumeReportId;
  });
  // Once the intake flow has been opened it stays mounted (hidden) on the other tabs, as the several-files
  // screen does, so a report keeps reading and is still there when the person comes back (SL-193).
  const [intakeOpened, setIntakeOpened] = useState(false);
  if (view === 'new' && !intakeOpened) setIntakeOpened(true);
  // Forget the intake flow (it is started afresh, hidden, with no report to continue).
  const resetIntake = useCallback(() => {
    setIntakeKey((k) => k + 1);
    setResumeReportId(undefined);
  }, []);
  // Once the several-files screen has been opened it stays mounted (hidden), so its list survives checking a report.
  const [batchOpened, setBatchOpened] = useState(false);
  // Files dropped on Home, waiting for the several-files screen to take them (a new nonce is a new drop).
  const [incomingFiles, setIncomingFiles] = useState<{ files: File[]; nonce: number } | null>(null);
  const openBatchWith = (files: File[]) => {
    setIncomingFiles((prev) => ({ files, nonce: (prev?.nonce ?? 0) + 1 }));
    navigate('batch');
  };
  // Filters a plain-words request on Home turned into, waiting for the Reports screen to start with them.
  const [homeFilters, setHomeFilters] = useState<ReportFilters | null>(null);
  if (view === 'batch' && !batchOpened) setBatchOpened(true);
  // A report waiting for a template of its own: Admin > Templates opens a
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
    // Unsaved edits are only ever on the review step, and the intake flow lets go of a read report when
    // another tab is shown (it stays mounted only while reading), so only going to its own tab loses nothing.
    const losesEdits = guard?.dirty === true && !(guard.scope === 'new' && opts.target === 'new');
    if (!losesEdits) {
      run();
      return;
    }
    setPendingLeave({ run, message: opts.message ?? 'You have changes on this screen that are not saved.', revert: opts.revert });
  }, []);

  // A report or instrument page opened from Home or Admin > Instruments: its Back returns there, not to the
  // Reports list (issue #558). Set by those two openers only; a page opened inside Reports keeps its own Back.
  // Choosing a tab, or leaving the Reports tab any other way, forgets it.
  const [reportsFrom, setReportsFrom] = useState<'home' | 'instruments' | null>(null);

  // Go to a screen: the address bar changes (a new history entry) and the app follows it.
  // `force` skips the question, for moves that lose nothing (the intake flow keeps its state while the
  // Templates screen builds a template for it). New report with no report named goes back to the flow that
  // is there, a continued report included; `fresh` starts a new one instead.
  const navigate = useCallback(
    (next: View, sub = '', opts: { force?: boolean; fresh?: boolean; from?: 'home' | 'instruments' | null } = {}) => {
      if (next === 'new' && !sub && !opts.fresh) sub = resumeRef.current ?? '';
      const hash = hashOf({ view: next, sub });
      const go = () => {
        // A pending template request only lives while Admin > Templates is showing it.
        if (!showsTemplates(next, sub)) setTemplateRequest(null);
        // Set only once the move happens, so "Stay" on the leave question keeps the page's Back as it was.
        if (opts.from) setReportsFrom(opts.from);
        else if (next !== 'reports' || !sub || opts.from === null) setReportsFrom(null);
        if (next === 'new') setResumeReportId(sub || undefined);
        shownHash.current = hash;
        if (window.location.hash !== hash) window.location.hash = hash;
        setRoute((r) => (r.view === next && r.sub === sub ? r : { view: next, sub }));
      };
      if (opts.force || window.location.hash === hash) go();
      else requestLeave(go, { target: next });
    },
    [requestLeave]
  );
  const openFrom = (from: 'home' | 'instruments', sub: string) => navigate('reports', sub, { from });
  const selectView = (next: View) => navigate(next, '', { from: null });

  // A question about instruments ("more than 2 repairs this year") is answered on Admin > Instruments, not by a report search.
  const [instrumentAsk, setInstrumentAsk] = useState<InstrumentAsk | null>(null);
  const instrumentAskApi = useMemo(
    () => ({
      ask: instrumentAsk,
      open: (next: InstrumentAsk) => {
        setInstrumentAsk(next);
        navigate('admin', 'instruments');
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
    const onHash = () => {
      const hash = window.location.hash;
      if (hash === shownHash.current) return; // navigate() already moved the app there
      const previous = shownHash.current;
      const next = parseHash(hash);
      requestLeave(
        () => {
          // An old Templates or Instruments address is put right in the address bar (its place in Admin).
          const shown = movedToAdmin(hash) ? hashOf(next) : hash;
          if (shown !== hash) window.history.replaceState(null, '', shown);
          shownHash.current = shown;
          if (!showsTemplates(next.view, next.sub)) setTemplateRequest(null);
          if (next.view !== 'reports' || !next.sub) setReportsFrom(null);
          if (next.view === 'new') setResumeReportId(next.sub || undefined);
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
        {askAvailable && <AskSheetButton onOpen={() => setAskOpen(true)} />}
        <ThemeToggle />
      </header>
      {!(view === 'admin' && route.sub === 'model-provider') && <ModelProviderPrompt status={providerStatus} onOpen={() => navigate('admin', 'model-provider')} />}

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
        {/* Once opened, the intake flow stays mounted (hidden) while another tab is shown, so a report
            keeps reading, a waiting report is still there when a template is saved, and the flow is where
            the person left it when they come back. A read report (review, done) is let go when the person
            leaves it, as before: it waits on Home and Reports. */}
        {(view === 'new' || intakeOpened || templateRequest !== null) && (
          <div hidden={view !== 'new'}>
            <IntakeFlow
              key={`${intakeKey}:${resumeReportId ?? ''}`}
              resumeReportId={resumeReportId}
              active={view === 'new'}
              onReset={resetIntake}
              instruments={instruments}
              instrumentsError={instrumentsError}
              fieldConfidenceThreshold={config.field_confidence_threshold}
              classificationConfidenceThreshold={config.classification_confidence_threshold}
              liveClaude={config.live_claude !== false}
              onInstrumentAdded={refreshInstruments}
              templateCreated={templateCreated}
              onCreateTemplate={(request) => {
                setTemplateRequest(request);
                navigate('admin', 'templates', { force: true });
              }}
              onOpenBatch={() => navigate('batch')}
              onBatchFiles={openBatchWith}
              onOpenReport={(reportId) => navigate('reports', reportId)}
              onViewInstrument={(instrumentId) => navigate('reports', `instrument/${instrumentId}`)}
              onCancel={() => {
                resetIntake();
                // A cancel that finishes after the person moved on does not pull them back.
                if (viewRef.current === 'new') navigate('new', '', { force: true, fresh: true });
              }}
            />
          </div>
        )}
        {(view === 'batch' || batchOpened) && (
          <div hidden={view !== 'batch'}>
            <BatchIntake active={view === 'batch'} incoming={incomingFiles} onOpenReport={(reportId) => navigate('reports', reportId)} onBack={() => navigate('new')} />
          </div>
        )}
        {view === 'home' && (
          <HomeScreen
            instruments={instruments}
            instrumentsLoading={instrumentsLoading}
            instrumentsError={instrumentsError}
            onRetryInstruments={() => void refreshInstruments()}
            onOpenReport={(reportId) => openFrom('home', reportId)}
            onContinueReport={(reportId) => navigate('new', reportId)}
            onOpenInstrument={(instrumentId) => openFrom('home', `instrument/${instrumentId}`)}
            onNewReport={() => selectView('new')}
            onOpenReports={() => selectView('reports')}
            onOpenInstruments={() => navigate('admin', 'instruments', { from: null })}
            onAsk={(filters) => {
              setHomeFilters(filters);
              navigate('reports');
            }}
            onFiles={openBatchWith}
          />
        )}
        {view === 'analytics' && (
          <KeptSearchGate>
            <AnalyticsScreen />
          </KeptSearchGate>
        )}
        {view === 'admin' && (
          <AdminScreen
            providerEnabled={providerStatus?.enabled === true}
            instruments={instruments}
            section={route.sub}
            onSection={(sub) => navigate('admin', sub)}
            templatesScreen={
              <TemplateManagerScreen
                knownModels={[...new Set(instruments.map((i) => i.model))].sort()}
                request={templateRequest}
                onRequestClose={(saved) => {
                  setTemplateRequest(null);
                  // Saved or cancelled, the waiting report is on the New report tab:
                  // after a save it reads itself again with the new template.
                  if (saved) setTemplateCreated({ template: saved, nonce: Date.now() });
                  navigate('new', resumeReportId ?? '', { force: true });
                }}
              />
            }
            instrumentsScreen={
              <InstrumentManagerScreen
                instruments={instruments}
                loading={instrumentsLoading}
                error={instrumentsError}
                onRefresh={refreshInstruments}
                onOpenTrend={(instrumentId) => openFrom('instruments', `instrument/${instrumentId}/trend`)}
              />
            }
          />
        )}
        {view === 'more' && (
          <nav className="more-screen" aria-label="More" data-testid="more-screen">
            <h1 className="more-title">More</h1>
            <button type="button" className="more-item" data-testid="more-screen-home" onClick={() => selectView('home')}>
              <span><strong>Home</strong><small>What needs your attention</small></span>
            </button>
            <button type="button" className="more-item" data-testid="more-screen-admin" onClick={() => selectView('admin')}>
              <span><strong>Admin</strong><small>Email intake, templates, instruments, help</small></span>
            </button>
          </nav>
        )}
        {view === 'reports' && (
          <KeptSearchGate>
            <ReportsListScreen
              instruments={instruments}
              fieldConfidenceThreshold={config.field_confidence_threshold}
              path={route.sub}
              onPath={(sub) => navigate('reports', sub)}
              initialFilters={homeFilters ?? undefined}
              onInitialFiltersUsed={() => setHomeFilters(null)}
              onContinue={(id) => navigate('new', id)}
              outsideBack={
                reportsFrom
                  ? {
                      // Instruments lives in Admin (SL-240): Back returns to Admin > Instruments.
                      label: reportsFrom === 'home' ? 'Back to Home' : 'Back to Admin',
                      // The page's own Back has already asked about unsaved edits, so this does not ask again.
                      go: () =>
                        reportsFrom === 'home'
                          ? navigate('home', '', { force: true, from: null })
                          : navigate('admin', 'instruments', { force: true, from: null }),
                    }
                  : undefined
              }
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
