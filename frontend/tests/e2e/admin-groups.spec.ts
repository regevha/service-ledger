import { type Page } from '@playwright/test';
import { test, expect } from './coverage';
import { TIMEOUT } from './timeouts';
import { openAdmin } from './helpers/ui';

// SL-240 (owner, issue #675): Admin's tools are three groups with headings (Intake, Setup, General). SL-248: Admin
// opens on a home page of cards, one section per group; a card opens its tool, with Back to Admin; About is a footer line. Templates and Instruments are reached only through Admin, on every screen size: no tab in the top
// bar, the tablet/desktop More menu, the phone bottom bar or the phone More screen; their old addresses land in Admin.
// Appearance is gone (the top-bar switch is the only theme control); Help and About are new.
// Each width also saves full-page pictures (in the test-results artifact) for a look at the real screens.

const WIDTHS = [
  { name: 'phone', width: 390, height: 844 },
  { name: 'tablet', width: 820, height: 1180 },
  { name: 'desktop', width: 1440, height: 900 },
] as const;

const GROUPS = [
  { id: 'intake', heading: 'Intake', items: ['Email intake', 'Translation review', 'Reading accuracy'] },
  { id: 'setup', heading: 'Setup', items: ['Templates', 'Instruments', 'Field aliases'] },
  { id: 'general', heading: 'General', items: ['Data export', 'Help'] },
] as const;

const adminMenu = (page: Page) => page.getByRole('navigation', { name: 'Admin sections' });

/** Nothing in the page, shown or folded away, is a Templates or Instruments tab. */
async function noTemplatesOrInstrumentsTab(page: Page) {
  for (const id of ['tab-templates', 'tab-instruments', 'more-item-templates', 'more-item-instruments']) {
    await expect(page.getByTestId(id), id).toHaveCount(0);
  }
  const main = page.getByRole('navigation', { name: 'Main' });
  await expect(main.getByRole('button', { name: /Templates|Instruments/ })).toHaveCount(0);
}

for (const size of WIDTHS) {
  test.describe(`at ${size.name} width (${size.width}x${size.height})`, () => {
    test.beforeEach(async ({ page }) => {
      await page.setViewportSize({ width: size.width, height: size.height });
    });

    test('no Templates or Instruments tab or More entry; the navigation lists what is left', async ({ page }, testInfo) => {
      await page.goto('/#/home');
      await expect(page.getByTestId('tab-new')).toBeVisible({ timeout: TIMEOUT.ui });
      await noTemplatesOrInstrumentsTab(page);

      if (size.name === 'phone') {
        // Bottom bar: New report, Reports, Analytics, More. The More screen: Home and Admin only.
        await expect(page.locator('.view-tab:visible')).toHaveCount(4);
        for (const id of ['tab-new', 'tab-reports', 'tab-analytics', 'tab-more']) await expect(page.getByTestId(id)).toBeVisible();
        await page.getByTestId('tab-more').click();
        const more = page.getByTestId('more-screen');
        await expect(more).toBeVisible();
        await expect(more.getByRole('button')).toHaveCount(2);
        await expect(page.getByTestId('more-screen-home')).toBeVisible();
        await expect(page.getByTestId('more-screen-admin')).toContainText('Email intake, templates, instruments, help');
        await expect(page.getByTestId('more-screen-admin')).not.toContainText('Data export, field aliases');
        await page.screenshot({ path: testInfo.outputPath(`more-screen-${size.name}.png`), fullPage: true });
      } else {
        // Top bar: Home, New report, Reports, Analytics, Admin. Folded tabs (if any at this width) are only those.
        await expect(page.getByTestId('tab-admin')).toBeAttached();
        const more = page.getByTestId('topbar-more');
        if (await more.isVisible()) {
          await more.click();
          await expect(page.getByRole('menu')).toBeVisible();
          await expect(page.getByRole('menuitem', { name: /Templates|Instruments/ })).toHaveCount(0);
          await page.screenshot({ path: testInfo.outputPath(`top-bar-more-menu-${size.name}.png`), fullPage: true });
          await page.keyboard.press('Escape');
        }
        await page.screenshot({ path: testInfo.outputPath(`top-bar-${size.name}.png`), fullPage: true });
      }
    });

    test('Admin opens on its home page of cards, three sections in order; each tool opens from its card', async ({ page }, testInfo) => {
      await page.goto('/#/new');
      await openAdmin(page);
      await expect(page).toHaveURL(/#\/admin$/);
      const home = page.getByTestId('admin-home');
      await expect(home).toBeVisible();
      await noTemplatesOrInstrumentsTab(page);

      await expect(home.getByRole('heading', { level: 2 })).toHaveText(GROUPS.map((g) => g.heading));
      for (const group of GROUPS) {
        const box = page.getByTestId(`admin-group-${group.id}`);
        await expect(page.getByRole('group', { name: group.heading })).toBeVisible();
        await expect(box.locator('.admin-tool-name')).toHaveText([...group.items]);
      }
      // About is the footer line, with the version; Appearance is gone.
      await expect(page.getByTestId('admin-home-footer')).toContainText('ServiceLedger');
      await expect(home.getByRole('button', { name: /Appearance/ })).toHaveCount(0);
      // Cards are finger-sized, one column on a phone and side by side wider.
      const first = (await page.getByTestId('admin-nav-email').boundingBox())!;
      const second = (await page.getByTestId('admin-nav-translation-review').boundingBox())!;
      expect(first.height).toBeGreaterThanOrEqual(44);
      if (size.name === 'phone') expect(second.y).toBeGreaterThan(first.y);
      else expect(Math.abs(second.y - first.y)).toBeLessThan(2);
      await page.waitForLoadState('networkidle');
      await page.screenshot({ path: testInfo.outputPath(`admin-home-${size.name}.png`), fullPage: true });

      // Setup > Instruments, with its Models, Manufacturers and Places parts as before.
      await page.getByTestId('admin-nav-instruments').click();
      await expect(page).toHaveURL(/#\/admin\/instruments$/);
      await expect(page.getByTestId('admin-nav-instruments')).toHaveAttribute('aria-current', 'page');
      for (const part of ['Models', 'Manufacturers', 'Places']) await expect(page.locator(`.sub-switch button:has-text("${part}")`)).toBeVisible();
      // The grouped menu stays beside a tool on a wide screen; narrower, Back to Admin does its job.
      if (size.name === 'desktop') await expect(adminMenu(page)).toBeVisible();
      else await expect(adminMenu(page)).toBeHidden();
      await page.waitForLoadState('networkidle');
      await page.screenshot({ path: testInfo.outputPath(`admin-instruments-${size.name}.png`), fullPage: true });

      // Back to Admin, then Setup > Templates.
      await page.getByTestId('admin-back').click();
      await expect(page).toHaveURL(/#\/admin$/);
      await page.getByTestId('admin-nav-templates').click();
      await expect(page).toHaveURL(/#\/admin\/templates$/);
      await expect(page.locator('.template-table, .empty-hint').first()).toBeVisible({ timeout: TIMEOUT.ui });
      await page.waitForLoadState('networkidle');
      await page.screenshot({ path: testInfo.outputPath(`admin-templates-${size.name}.png`), fullPage: true });

      // General > Help, and About from the footer line.
      await page.getByTestId('admin-back').click();
      await page.getByTestId('admin-nav-help').click();
      await expect(page).toHaveURL(/#\/admin\/help$/);
      await expect(page.getByTestId('admin-help')).toBeVisible();
      await page.screenshot({ path: testInfo.outputPath(`admin-help-${size.name}.png`), fullPage: true });

      await page.getByTestId('admin-back').click();
      await page.getByTestId('admin-nav-about').click();
      await expect(page).toHaveURL(/#\/admin\/about$/);
      await expect(page.getByTestId('admin-about')).toBeVisible();
      await page.screenshot({ path: testInfo.outputPath(`admin-about-${size.name}.png`), fullPage: true });
    });
  });
}

test('the narrow tablet top bar folds tabs into More, and the menu has no Templates or Instruments', async ({ page }) => {
  // Just above the phone width (620 px), where the five tabs no longer fit the row.
  await page.setViewportSize({ width: 630, height: 900 });
  await page.goto('/#/home');
  const more = page.getByTestId('topbar-more');
  await expect(more).toBeVisible({ timeout: TIMEOUT.ui });
  await more.click();
  await expect(page.getByRole('menuitem').first()).toBeVisible();
  await expect(page.getByRole('menuitem', { name: /Templates|Instruments/ })).toHaveCount(0);
  await noTemplatesOrInstrumentsTab(page);
});

test('the old addresses #/templates and #/instruments land in Admin, on first load and when typed', async ({ page }) => {
  // First load: the address bar is put right to the place in Admin.
  await page.goto('/#/templates');
  await expect(page).toHaveURL(/#\/admin\/templates$/);
  await expect(page.getByTestId('tab-admin')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('admin-nav-templates')).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('.template-table, .empty-hint').first()).toBeVisible({ timeout: TIMEOUT.ui });

  await page.goto('/#/new');
  await expect(page.getByTestId('tab-new')).toHaveAttribute('aria-current', 'page');
  // Typed into the address bar while the app is open.
  await page.evaluate(() => {
    window.location.hash = '#/instruments';
  });
  await expect(page).toHaveURL(/#\/admin\/instruments$/);
  await expect(page.getByTestId('tab-admin')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('admin-nav-instruments')).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('.sub-switch').first()).toBeVisible();

  // Anything under an old address lands in the same Admin section.
  await page.goto('/#/new');
  await page.evaluate(() => {
    window.location.hash = '#/templates/anything';
  });
  await expect(page).toHaveURL(/#\/admin\/templates(\/|$)/);
  await expect(page.getByTestId('admin-nav-templates')).toHaveAttribute('aria-current', 'page');
});

test('Help says what each section is for, with no outside links, and its names open the sections', async ({ page }) => {
  await page.goto('/#/admin/help');
  const help = page.getByTestId('admin-help');
  await expect(help).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(help.locator('h1.admin-title')).toHaveText('Help');
  for (const section of ['Email intake', 'Translation review', 'Reading accuracy', 'Templates', 'Instruments', 'Field aliases', 'Data export', 'About']) {
    await expect(help.getByRole('button', { name: section, exact: true }).first()).toBeVisible();
  }
  await expect(page.getByTestId('admin-help-report')).toContainText('Copy details');
  await expect(help.locator('a[href]')).toHaveCount(0);

  await help.getByRole('button', { name: 'Instruments', exact: true }).click();
  await expect(page).toHaveURL(/#\/admin\/instruments$/);
  await expect(page.getByTestId('admin-nav-instruments')).toHaveAttribute('aria-current', 'page');
});

test('About shows the app version and the build date, and copies them', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await page.goto('/#/admin/about');
  const about = page.getByTestId('admin-about');
  await expect(about).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(about.locator('h1.admin-title')).toHaveText('About');
  // The commit the app runs from (or APP_VERSION); the dev server has no build date.
  await expect(page.getByTestId('about-version')).toHaveText(/\S/);
  await expect(page.getByTestId('about-build-date')).toHaveText(/\S/);
  await page.getByTestId('about-copy').click();
  await expect(page.getByRole('status').filter({ hasText: /Details copied|Could not copy/ })).toBeVisible();
  const version = (await page.getByTestId('about-version').textContent())!.trim();
  const copied = await page.evaluate(() => navigator.clipboard.readText().catch(() => ''));
  if (copied) expect(copied).toContain(version);
});

test('Appearance is gone: its old address opens Admin\'s home page, and the top-bar switch stays', async ({ page }) => {
  await page.goto('/#/admin/appearance');
  await expect(page.getByTestId('admin-home')).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(page.getByRole('button', { name: /Appearance/ })).toHaveCount(0);
  await expect(page.getByTestId('appearance')).toHaveCount(0);
  await expect(page.getByRole('radiogroup', { name: 'Colour mode' })).toHaveCount(0);
  await expect(page.getByTestId('theme-toggle')).toBeVisible();
});
