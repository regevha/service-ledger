import { test, expect } from './coverage';
import { seedReport } from './helpers/api';
import { showFlatList } from './helpers/ui';

test('Home shows waiting reports and opens the new-report screen', async ({ page, request }) => {
  const tech = `home-${Date.now()}`;
  await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: tech });

  await page.goto('/#/home');
  await expect(page.getByTestId('home-screen')).toBeVisible();
  await expect(page.getByTestId('tab-home')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('home-tile-review')).toBeVisible();
  await expect(page.getByTestId('home-waiting-row').first()).toBeVisible();
  await expect(page.getByTestId('home-tile-review').locator('.stat-value')).not.toHaveText('–');

  await page.getByTestId('home-waiting-row').first().getByRole('button', { name: 'Review' }).click();
  await expect(page).toHaveURL(/#\/reports\//);

  await page.goto('/#/home');
  // Wait for Home itself first: if the move away from the review screen is held up (for example by a
  // leave-this-screen question), the failure then says so instead of a 60 s wait for the button.
  await expect(page.getByTestId('home-screen')).toBeVisible({ timeout: 10_000 });
  const chooser = page.waitForEvent('filechooser');
  await page.getByTestId('home-drop').click();
  await (await chooser).setFiles({ name: 'visit.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4') });
  await expect(page).toHaveURL(/#\/new$/);
  await expect(page.getByTestId('tab-new')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('intake-dropzone')).toContainText('visit.pdf');
});

test('Home is reachable from More on a phone-width screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto('/#/new');
  await page.getByTestId('tab-more').click();
  await page.getByTestId('more-screen').getByRole('button', { name: /^Home/ }).click();
  await expect(page.getByTestId('home-screen')).toBeVisible();
});

test('Home figures: waiting, finalized and the kept-as-read note', async ({ page, request }) => {
  await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: `fig-${Date.now()}` });
  await page.goto('/#/home');
  await expect(page.getByTestId('home-tile-review').locator('.stat-value')).not.toHaveText('–');
  await expect(page.getByTestId('home-tile-review')).toContainText('Oldest uploaded');
  await expect(page.getByTestId('home-tile-finalized')).toContainText(/Last month: \d+|Finalize your first report/);
  // Too few finalized fields for a percentage: it says how many there are instead of showing a number.
  await expect(page.getByTestId('home-tile-accuracy')).toContainText(/Shown after 20 fields|last 30 days/);
});

test('a plain-words request on Home opens Reports with those filters', async ({ page, request }) => {
  const tech = 'Home Askerson';
  await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: tech });
  await seedReport(request, { model: 'LSRFortessa', reportType: 'preventive_maintenance', technician: tech });

  await page.goto('/#/home');
  await page.getByTestId('home-ask').getByTestId('ask-input').fill('repairs by home askerson');
  await page.getByTestId('home-ask').getByTestId('ask-submit').click();

  await expect(page).toHaveURL(/#\/reports/);
  await expect(page.getByTestId('tab-reports')).toHaveAttribute('aria-current', 'page');
  await showFlatList(page);
  await expect(page.getByTestId('report-row')).toHaveCount(1);
  await expect(page.getByRole('textbox', { name: 'Lab manager' })).toHaveValue(/^Home Askerson$/i);

  // The request is kept until it is changed (keptSearch.ts): opening Reports again later still has it.
  await page.getByTestId('tab-home').click();
  await page.getByTestId('tab-reports').click();
  await expect(page.getByRole('textbox', { name: 'Lab manager' })).toHaveValue(/^Home Askerson$/i);
  await expect(page.getByTestId('report-row')).toHaveCount(1);
});

test('files dropped anywhere on Home open the several-files screen with them', async ({ page }) => {
  await page.goto('/#/home');
  const dt = await page.evaluateHandle(() => {
    const d = new DataTransfer();
    d.items.add(new File(['%PDF-1.4 a'], 'dropped-one.pdf', { type: 'application/pdf' }));
    d.items.add(new File(['%PDF-1.4 b'], 'dropped-two.pdf', { type: 'application/pdf' }));
    return d;
  });
  await page.dispatchEvent('body', 'dragenter', { dataTransfer: dt });
  await expect(page.getByTestId('home-drop')).toHaveClass(/dragging/);
  await page.dispatchEvent('body', 'drop', { dataTransfer: dt });

  await expect(page).toHaveURL(/#\/new\/queue/);
  const queue = page.getByTestId('batch-screen');
  await expect(queue.getByTestId('batch-row')).toHaveCount(2);
  await expect(queue.getByTestId('batch-row').filter({ hasText: 'dropped-one.pdf' })).toBeVisible();
  await expect(queue.getByTestId('batch-row').filter({ hasText: 'dropped-two.pdf' })).toBeVisible();
});

test('one file on Home goes to the single upload with the selection intact', async ({ page }) => {
  await page.goto('/#/home');
  await page.getByTestId('home-file-input').setInputFiles({ name: 'picked.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 c') });
  await expect(page).toHaveURL(/#\/new$/);
  await expect(page.getByTestId('intake-dropzone')).toContainText('picked.pdf');
});

test('the app opens on Home, and the name in the top bar leads back to it', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByTestId('home-screen')).toBeVisible();
  await page.getByTestId('tab-reports').click();
  await page.getByTestId('masthead-home').click();
  await expect(page.getByTestId('home-screen')).toBeVisible();
});
