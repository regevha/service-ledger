import { existsSync } from 'node:fs';
import { defineConfig, devices } from '@playwright/test';

// Pinned to this exact executable only where it actually exists (the cloud
// sandbox this suite was first written in, which pre-installs Chromium here
// rather than through Playwright's own browser cache — see PLAYWRIGHT_BROWSERS_PATH).
// Anywhere else — a developer's own machine, CI — this is undefined and
// Playwright launches whatever `npx playwright install chromium` put in its
// own cache instead. Don't hardcode a path here without this guard: it
// silently breaks `browserType.launch` everywhere the path doesn't exist,
// with no hint beyond "executable doesn't exist at <path>".
const SANDBOX_CHROMIUM = '/opt/pw-browsers/chromium-1194/chrome-linux/chrome';
const PINNED_CHROMIUM = existsSync(SANDBOX_CHROMIUM) ? SANDBOX_CHROMIUM : undefined;

// A dedicated port + database for this suite — never the dev server on 8000
// (which may be running USE_LIVE_CLAUDE=true against real demo data, per
// backend/.env) and never backend/tests/conftest.py's own
// service_ledger_test database (whose schema is created/dropped around
// each pytest session, so its tables may not exist between pytest runs).
// service_ledger_e2e is a one-time manual createdb (see README.md) that
// this suite owns end to end: reset_db.py truncates it before every run.
//
// Exported (not just local to this file) so spec files build their own
// direct request.post/get URLs (see reports-search.spec.ts, csv-export.spec.ts,
// field-editing.spec.ts) from this one number instead of a second hardcoded
// "8001" literal — changing this without also catching every duplicate used
// to be exactly the kind of drift nothing would catch until a spec started
// failing for an unrelated-looking reason.
export const BACKEND_PORT = 8001;
const FRONTEND_PORT = 5174;
// Exported for the same reason as BACKEND_PORT above — playwright.live.config.ts
// imports this instead of redefining its own copy of the literal.
export const E2E_DATABASE_URL = 'postgresql+psycopg2://service_ledger:service_ledger_dev@localhost:5432/service_ledger_e2e';

// Launch settings for the Chromium-based projects only. undefined PINNED_CHROMIUM (see above) falls back
// to Playwright's own installed browser, which is what every machine other than that one sandbox needs.
// --no-sandbox is for running as root in that same sandbox/CI; harmless but unnecessary on a normal
// desktop, kept for both. WebKit gets none of this: it refuses --no-sandbox ("Unknown option") and the
// pinned path is a Chromium, which made every nightly WebKit test fail at browser launch.
const chromiumLaunch = {
  launchOptions: {
    ...(PINNED_CHROMIUM ? { executablePath: PINNED_CHROMIUM } : {}),
    args: ['--no-sandbox'],
  },
};

export default defineConfig({
  testDir: './tests/e2e',
  // Still one worker, so nothing runs at the same time inside a shard. With E2E_SPLIT_TESTS=1 (set by CI)
  // `--shard` deals out single tests instead of whole spec files, which balances the shards much better
  // (file sizes range from 1 to 24 tests). Off by default so a local run keeps each file's tests together.
  fullyParallel: process.env.E2E_SPLIT_TESTS === '1',
  // One worker: every spec shares the one backend/database this config
  // boots, and there's no per-test truncation (unlike the pytest suite) —
  // specs are written to filter/assert on markers they created themselves
  // rather than on absolute counts, so run order doesn't matter, but two
  // specs mutating the same report concurrently would.
  workers: 1,
  // One retry on CI only: a test that fails then passes is reported as "flaky"
  // by name in the output instead of vanishing into a manual re-run. Locally
  // nothing is retried, so a flake is never hidden while developing.
  retries: process.env.CI ? 1 : 0,
  // A committed test.only would silently shrink the run to one test and still pass, so CI refuses it.
  forbidOnly: !!process.env.CI,
  // On CI the github reporter also turns each failure into an annotation on the check run, readable without the raw log.
  // The HTML report (written to playwright-report/, never opened automatically) carries each failure's trace
  // and screenshot in one browsable page; CI uploads it when a run fails.
  reporter: process.env.CI
    ? [['list'], ['github'], ['html', { open: 'never' }]]
    : [['list'], ['html', { open: 'never' }]],
  timeout: 60_000,

  use: {
    baseURL: `http://localhost:${FRONTEND_PORT}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },

  // Two projects over the same specs. Tests tagged @phone (the describes in the
  // phone-*.spec.ts files) run only in the phone project, at a 412x915 touch
  // viewport; everything else runs only in the desktop one. A test that must
  // change the viewport itself (to compare phone and wide layouts) still calls
  // page.setViewportSize.
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'], ...chromiumLaunch }, grepInvert: /@phone|@visual|@screens|@ipad/ },
    {
      name: 'phone',
      use: { ...devices['Desktop Chrome'], ...chromiumLaunch, viewport: { width: 412, height: 915 }, hasTouch: true, isMobile: true },
      grep: /@phone/,
    },
    // iPad-sized touch viewport in Chromium (portrait, as iPad Pro 11 opens), for the tests tagged @ipad. Runs on
    // every PR. Tests tagged both @phone and @ipad run here too. The WebKit iPad profile is ipad-webkit below.
    {
      name: 'ipad',
      use: { ...devices['Desktop Chrome'], ...chromiumLaunch, viewport: { width: 834, height: 1194 }, hasTouch: true, isMobile: true },
      grep: /@ipad/,
    },
    // Screenshot comparisons (visual.spec.ts), Chromium only. Their baseline images are made on the CI
    // runner by the "Update visual baselines" workflow (which sets E2E_VISUAL=1), and they are committed
    // (tests/e2e/visual.spec.ts-snapshots), so this project is always part of a run, in CI and on a
    // developer's machine. The images only match the CI runner's fonts: a local run fails these tests
    // on font differences. Locally, leave them out with `--project=chromium --project=phone` (see
    // frontend/README.md). E2E_VISUAL=1 only forces the project in before any baseline exists; setting
    // E2E_VISUAL=0 does not switch it off.
    ...(process.env.E2E_VISUAL === '1' || existsSync('tests/e2e/visual.spec.ts-snapshots')
      ? [{ name: 'visual', use: { ...devices['Desktop Chrome'], ...chromiumLaunch }, grep: /@visual/ }]
      : []),
    // Screenshots of every screen for a UX review (screens.spec.ts), not a test: only with E2E_SCREENS=1, which the
    // "Screenshots for UX review" workflow sets. It sets each viewport itself (desktop, iPad mini, phone).
    ...(process.env.E2E_SCREENS === '1'
      ? [{ name: 'screens', use: { ...devices['Desktop Chrome'], ...chromiumLaunch }, grep: /@screens/, retries: 0 }]
      : []),
    // The same phone tests in WebKit, with an iPhone profile: Safari on iOS is the browser most phones
    // in a lab run, and it differs from Chromium in exactly the places the phone tests care about
    // (viewport units, sticky bars, form controls, scrolling). Off by default because it needs its own
    // browser download; the scheduled CI job turns it on with E2E_WEBKIT=1 after
    // `npx playwright install --with-deps webkit`.
    ...(process.env.E2E_WEBKIT === '1'
      ? [
          { name: 'phone-webkit', use: { ...devices['iPhone 14'] }, grep: /@phone/ },
          // The iPad Pro 11 WebKit profile (portrait, then landscape by setViewportSize), for the tests tagged @ipad.
          { name: 'ipad-webkit', use: { ...devices['iPad Pro 11'] }, grep: /@ipad/ },
        ]
      : []),
  ],

  webServer: [
    {
      // Truncate the E2E database, then boot a stub-mode backend against it.
      // app.main's own startup lifespan reseeds the instrument fleet +
      // report templates the moment this boots, so reset_db.py only has to
      // clear rows, never restore them.
      command: `bash -c "DATABASE_URL='${E2E_DATABASE_URL}' USE_LIVE_CLAUDE=false STUB_EXTRACT_FROM_TEXT=false python3 -m app.testing.reset_db && DATABASE_URL='${E2E_DATABASE_URL}' USE_LIVE_CLAUDE=false STUB_EXTRACT_FROM_TEXT=false uvicorn app.main:app --host 0.0.0.0 --port ${BACKEND_PORT}"`,
      cwd: '../backend',
      url: `http://localhost:${BACKEND_PORT}/health`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
      stderr: 'pipe',
    },
    {
      // §3's background worker — classify/extract (§9) only enqueue a job
      // now, so nothing in this suite would ever leave "pending" without
      // this running against the same E2E database the backend above uses.
      // No `url`: a polling worker has no HTTP endpoint to health-check
      // against, so Playwright just launches it and moves on; the backend
      // entry above is still what gates "servers are ready."
      command: `bash -c "DATABASE_URL='${E2E_DATABASE_URL}' USE_LIVE_CLAUDE=false STUB_EXTRACT_FROM_TEXT=false python3 -m app.worker"`,
      cwd: '../backend',
      reuseExistingServer: false,
      stdout: 'pipe',
      stderr: 'pipe',
    },
    {
      command: `npx vite --port ${FRONTEND_PORT} --strictPort`,
      env: { VITE_API_BASE_URL: `http://localhost:${BACKEND_PORT}` },
      url: `http://localhost:${FRONTEND_PORT}`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
      stderr: 'pipe',
    },
  ],
});
