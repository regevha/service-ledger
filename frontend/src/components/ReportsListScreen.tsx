import { useCallback, useEffect, useRef, useState } from 'react';
import { LoadError } from './LoadError';
import {
  ApiError,
  getReportItem,
  listReportsPage,
  type Instrument,
  type ReportFilters,
  type ReportListItem,
} from '../api';
import { useAsyncEffect } from '../hooks/useAsyncEffect';
import { InstrumentDetailScreen } from './InstrumentDetailScreen';
import { ReportDetailScreen } from './ReportDetailScreen';
import { ReportFilterBar } from './ReportFilterBar';
import { AskReportsBox } from './AskReportsBox';
import { useKeptSearch, useKeptSearchSync } from '../keptSearchContext';
import { mergePage, REPORTS_PAGE_SIZE } from './reports/paging';
import { ReportGroups } from './reports/ReportGroups';
import { ReportRow } from './reports/ReportRow';
import { ReportTableHead } from './reports/ReportTableHead';
import { ResultsToolbar } from './reports/ResultsToolbar';
import { SortSelect } from './reports/SortSelect';
import { StatusPills } from './reports/StatusPills';
import { useStatusCounts } from './reports/useStatusCounts';
import { groupByInstrument, groupByModel, readGroupMode, writeGroupMode, type GroupMode } from './reports/grouping';
import { defaultOrder, sortReports, type SortState } from '../reportSort';

// The reports list, one report's detail, and one instrument's detail are
// three screens sharing this one tab — a small nav stack (rather than three
// independent booleans) so "back" from a report opened via the instrument
// page returns to that instrument page, not all the way out to the list.
// A screen opened from an address set outside this tab (Home, the Instruments tab) is marked `fromOutside`:
// its Back goes where the person came from when the app says where that is (`outsideBack`), else to the list.
type InstrumentScreen = {
  kind: 'instrument';
  instrumentId: string;
  /** Opened from a "Trend" link: show the Trend section first. */
  trend?: boolean;
  fromOutside?: boolean;
};
type ReportsScreen =
  | { kind: 'list' }
  | InstrumentScreen
  | {
      kind: 'report';
      item: ReportListItem;
      returnTo: { kind: 'list' } | InstrumentScreen;
      fromOutside?: boolean;
      /** The search text the report was opened from; its matches are highlighted on the report screen. */
      highlight?: string;
    };

function screenPath(screen: ReportsScreen): string {
  return screen.kind === 'list'
    ? ''
    : screen.kind === 'instrument'
      ? `instrument/${screen.instrumentId}${screen.trend ? '/trend' : ''}`
      : screen.item.id;
}

// Free-text search needs at least this many characters (the backend refuses less).

export function ReportsListScreen({
  instruments,
  fieldConfidenceThreshold,
  path = '',
  onPath,
  initialFilters,
  onInitialFiltersUsed,
  onContinue,
  outsideBack,
}: {
  instruments: Instrument[];
  fieldConfidenceThreshold: number;
  /** What the address bar says is open on this tab: '' (the list), '<report id>' or 'instrument/<id>'. */
  path?: string;
  /** Called when the person opens or leaves a report or instrument, so the address bar can follow. */
  onPath?: (path: string) => void;
  /** Filters to start with, from a request typed on Home. Used once, when the screen opens. */
  initialFilters?: ReportFilters;
  onInitialFiltersUsed?: () => void;
  onContinue?: (reportId: string) => void;
  /** Set when the app opened this tab from Home or Instruments: Back on that page returns there. */
  outsideBack?: { label: string; go: () => void };
}) {
  // Starts from what was just asked on Home, else from the search kept since the last visit (see keptSearch.ts).
  const { kept } = useKeptSearch();
  const [filters, setFilters] = useState<ReportFilters>(initialFilters ?? kept?.filters ?? {});
  useEffect(() => {
    if (initialFilters) onInitialFiltersUsed?.();
    // Once, on opening: the filters are already in state, this only tells the app they were taken.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // The filter bar keeps its typed fields in its own state; a new key makes it show filters set from outside.
  const [barKey, setBarKey] = useState(0);
  // The search at the top of the page can change while this screen is open (a chip removed, Clear): follow it.
  const adoptKept = useCallback((next: ReportFilters) => {
    setFilters(next);
    setBarKey((k) => k + 1);
  }, []);
  useKeptSearchSync(filters, adoptKept);
  const [items, setItems] = useState<ReportListItem[]>([]);
  // How many reports match in all; `items` holds only the pages loaded so far.
  const [total, setTotal] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadMoreFailed, setLoadMoreFailed] = useState(false);
  // Column the table is sorted by (null: the server's order). Sorting is done here, on the rows already loaded.
  const [sort, setSort] = useState<SortState | null>(null);
  const [groupMode, setGroupMode] = useState<GroupMode>(readGroupMode);
  const [screen, setScreen] = useState<ReportsScreen>({ kind: 'list' });
  // `items` lives here, and this component stays mounted while a report is
  // open, so the list doesn't refetch on its own when the technician comes
  // back — and a save/finalize inside ReportDetailScreen only updates that
  // screen's own state. Bumped on every way out of a report (see
  // leaveReport) so the list shows the report's new status instead of the
  // pre-save one. InstrumentDetailScreen needs nothing extra: it's unmounted
  // while a report is open and fetches fresh when it mounts again.
  const [refreshNonce, setRefreshNonce] = useState(0);
  // A report link (the address bar) that could not be opened for a reason other than "not found": the list
  // stays, with a notice and Try again. Bumping `openAttempt` asks for the report again.
  const [openFailed, setOpenFailed] = useState(false);
  const [openAttempt, setOpenAttempt] = useState(0);

  const { status: chosenStatus, ...withoutStatus } = filters;
  const withoutStatusKey = JSON.stringify(withoutStatus);
  const statusCounts = useStatusCounts(withoutStatusKey, refreshNonce);

  // Bumped by the list's Try again: the saved filters above it load again too, so one button brings back both.
  const [listRetries, setListRetries] = useState(0);
  const { loading, error, retry } = useAsyncEffect(
    async (isCancelled) => {
      const page = await listReportsPage(filters, REPORTS_PAGE_SIZE, 0);
      if (isCancelled()) return;
      setItems(page.items);
      setTotal(page.total);
      setLoadMoreFailed(false);
    },
    [filters, refreshNonce],
    'Could not load reports.'
  );

  const loadMore = async () => {
    setLoadingMore(true);
    try {
      const page = await listReportsPage(filters, REPORTS_PAGE_SIZE, items.length);
      // Reports saved meanwhile can shift the pages by a row; never show one twice.
      setItems((have) => mergePage(have, page.items));
      setTotal(page.total);
    } catch {
      setLoadMoreFailed(true);
    } finally {
      setLoadingMore(false);
    }
  };

  // The address bar and this screen's own nav stack follow each other: opening a report
  // or instrument here updates the path; a path set elsewhere (the Back button, a link,
  // the intake flow's "Open report") opens that screen.
  const current = screenPath(screen);
  const lastCurrent = useRef(current);
  useEffect(() => {
    setOpenFailed(false);
    if (path === current) return;
    if (path === '') {
      setScreen({ kind: 'list' });
      return;
    }
    if (path.startsWith('instrument/')) {
      const rest = path.slice('instrument/'.length);
      const trend = rest.endsWith('/trend');
      setScreen({ kind: 'instrument', instrumentId: trend ? rest.slice(0, -'/trend'.length) : rest, trend, fromOutside: true });
      return;
    }
    // A report link on the instrument page (the work timeline) comes back to that page, as its list does.
    const returnTo: { kind: 'list' } | InstrumentScreen = screen.kind === 'instrument' ? screen : { kind: 'list' };
    // The list endpoint gives the full list item the detail screen takes; unfiltered,
    // so the current filters can't hide it.
    let cancelled = false;
    getReportItem(path)
      .then((item) => {
        if (!cancelled) setScreen({ kind: 'report', item, returnTo, fromOutside: returnTo.kind === 'list' });
      })
      .catch((e: unknown) => {
        // A report that no longer exists, or an address that is not a report: back to the list. Any other
        // failure (the server down, a timeout) leaves the screen as it is and says so, with Try again.
        if (cancelled) return;
        if (e instanceof ApiError && (e.status === 404 || e.status === 422)) onPath?.('');
        else setOpenFailed(true);
      });
    return () => {
      cancelled = true;
    };
    // Only a new path from outside should open something; `current` changing is the other effect's business.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, openAttempt]);
  useEffect(() => {
    // Only a real change of screen counts: a screen opened from a link must not be reset to the
    // list while it is still loading (this effect also runs once on mount).
    if (lastCurrent.current === current) return;
    lastCurrent.current = current;
    onPath?.(current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current]);

  function leaveReport(next: ReportsScreen) {
    setRefreshNonce((n) => n + 1);
    setScreen(next);
  }

  if (screen.kind === 'report') {
    const outside = screen.fromOutside && screen.returnTo.kind === 'list' ? outsideBack : undefined;
    const back = () => (outside ? outside.go() : leaveReport(screen.returnTo));
    return (
      <ReportDetailScreen
        key={screen.item.id}
        item={screen.item}
        onContinue={onContinue}
        instruments={instruments}
        onBack={back}
        backLabel={outside ? outside.label : screen.returnTo.kind === 'instrument' ? 'Back to the instrument' : 'Back to reports'}
        onDeleted={back}
        onOpenReport={(other) => setScreen({ kind: 'report', item: other, returnTo: screen.returnTo, fromOutside: screen.fromOutside })}
        onViewInstrument={(instrumentId) =>
          leaveReport({
            kind: 'instrument',
            instrumentId,
            // Still the page opened from Home or Instruments: keep its Back.
            fromOutside: Boolean(outside) || (screen.returnTo.kind === 'instrument' && screen.returnTo.instrumentId === instrumentId && screen.returnTo.fromOutside),
          })
        }
        fieldConfidenceThreshold={fieldConfidenceThreshold}
        highlight={screen.highlight}
      />
    );
  }

  if (screen.kind === 'instrument') {
    const instrumentScreen = screen;
    const outside = screen.fromOutside ? outsideBack : undefined;
    return (
      <InstrumentDetailScreen
        instrumentId={screen.instrumentId}
        instruments={instruments}
        focusTrend={screen.trend}
        onBack={() => (outside ? outside.go() : setScreen({ kind: 'list' }))}
        backLabel={outside?.label}
        onOpenReport={(item) => setScreen({ kind: 'report', item, returnTo: instrumentScreen })}
      />
    );
  }

  const searching = Boolean(filters.q);
  // Best match first only means something for a search; otherwise the newest report leads.
  const shown = sort || searching ? sortReports(items, sort) : defaultOrder(items);
  // Search covers finalized reports only, so another status filter can only be empty.
  const renderRow = (r: ReportListItem) => (
    <ReportRow
      key={r.id}
      r={r}
      onOpen={() => setScreen({ kind: 'report', item: r, returnTo: { kind: 'list' }, highlight: filters.q })}
    />
  );

  // Grouping suits browsing; a search (best match first) needs one flat list. A chosen sort order applies
  // to the rows inside each group (the groups keep their order), so it works with either grouping.
  const grouped = groupMode !== 'none' && !searching;
  const groups = grouped ? (groupMode === 'model' ? groupByModel : groupByInstrument)(sort ? sortReports(items, sort) : defaultOrder(items), instruments) : [];
  const statusBlocksSearch = searching && Boolean(filters.status) && filters.status !== 'finalized';

  return (
    <div className="section">
      <div className="section-title">Reports</div>

      <div className="reports-layout">
      <aside className="reports-filters" aria-label="Filters">
      {/* The filter column is narrow (300px on an iPad in landscape): a short example fits its box (#652). */}
      <AskReportsBox
        placeholder="repairs last month"
        onApply={(next) => {
          setFilters(next);
          setBarKey((k) => k + 1);
        }}
      />
      <ReportFilterBar
        key={barKey}
        filters={filters}
        setFilters={setFilters}
        instruments={instruments}
        savedFiltersRetryKey={listRetries}
        pageFailed={!!error}
        extra={
          filters.instrument_id && (
            <button
              className="btn small"
              onClick={() => setScreen({ kind: 'instrument', instrumentId: filters.instrument_id! })}
            >
              View instrument details →
            </button>
          )
        }
      />
      </aside>
      <div className="reports-results">
      {statusCounts && (
        <StatusPills statusCounts={statusCounts} chosenStatus={chosenStatus} setFilters={setFilters} />
      )}
      {openFailed && (
        <LoadError message="Could not open this report." onRetry={() => setOpenAttempt((n) => n + 1)} />
      )}

      {/* A failed load shows only the error: no "No reports match" hint and no rows from an earlier load. */}
      {error ? (
        <LoadError
          message={error}
          onRetry={() => {
            retry();
            setListRetries((n) => n + 1);
          }}
        />
      ) : loading ? (
        <div className="working-panel">
          <div className="spinner" />
          <div>Loading reports…</div>
        </div>
      ) : items.length === 0 ? (
        <div className="empty-hint" data-testid="empty-hint">
          {statusBlocksSearch
            ? 'Search covers finalized reports only. Set the status filter to Finalized or clear it.'
            : searching
              ? `No finalized reports contain “${filters.q}” with these filters.`
              : 'No reports match these filters.'}
        </div>
      ) : (
        <>
          <ResultsToolbar
            count={items.length}
            searching={searching}
            query={filters.q}
            sort={sort}
            groupMode={groupMode}
            onGroupMode={(mode) => {
              setGroupMode(mode);
              writeGroupMode(mode);
            }}
          />
          <SortSelect grouped={grouped} searching={searching} sort={sort} setSort={setSort} />
          {grouped ? (
            <ReportGroups
              groups={groups}
              renderRow={renderRow}
              onOpenInstrument={(instrumentId) => setScreen({ kind: 'instrument', instrumentId })}
              onOpenTrend={(instrumentId) => setScreen({ kind: 'instrument', instrumentId, trend: true })}
            />
          ) : (
          <>
          <div className="report-table">
            <ReportTableHead sort={sort} setSort={setSort} />
            {shown.map(renderRow)}
          </div>
          </>
          )}
          {items.length < total && (
            <div className="load-more" data-testid="load-more">
              <div className="muted">
                Showing {items.length} of {total}. Sorting and grouping apply to the reports shown.
              </div>
              {loadMoreFailed && <div className="error">Could not load more reports. Try again.</div>}
              <button className="btn" disabled={loadingMore} onClick={() => { setLoadMoreFailed(false); void loadMore(); }}>
                {loadingMore ? 'Loading…' : 'Load more'}
              </button>
            </div>
          )}
        </>
      )}
      </div>
      </div>
    </div>
  );
}
