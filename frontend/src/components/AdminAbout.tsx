import { showToast } from '../toast';

/** The build date for people: a local date and time, or the value as it is ("development") when it is not a date. */
function shownBuildDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

/**
 * Admin > About: the app version and the build date (owner, #675), handy when reporting a problem.
 * Both are set by vite.config.ts `define`: the commit (or APP_VERSION) and the build date; the dev server has no build date.
 */
export function AdminAbout() {
  const version = __APP_VERSION__;
  const built = shownBuildDate(__BUILD_DATE__);
  const details = `ServiceLedger version ${version}, built ${built}`;
  async function copy() {
    try {
      await navigator.clipboard.writeText(details);
      showToast('Details copied');
    } catch {
      showToast('Could not copy. Select the details and copy them by hand.');
    }
  }
  return (
    <section className="admin-card" data-testid="admin-about">
      <h1 className="admin-title">About</h1>
      <p className="admin-lead">Add these details when you report a problem.</p>
      <dl className="admin-about-list">
        <div>
          <dt>App</dt>
          <dd>ServiceLedger</dd>
        </div>
        <div>
          <dt>Version</dt>
          <dd data-testid="about-version">{version}</dd>
        </div>
        <div>
          <dt>Build date</dt>
          <dd data-testid="about-build-date">{built}</dd>
        </div>
      </dl>
      <button type="button" className="btn" data-testid="about-copy" onClick={() => void copy()}>
        Copy details
      </button>
    </section>
  );
}
