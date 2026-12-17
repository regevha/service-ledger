import type { APIRequestContext, Page } from '@playwright/test';
import { test, expect } from './coverage';
import { deleteReports, listReportIds } from './helpers/api';
import { TIMEOUT } from './timeouts';

// An HTML report is accepted, read as text and shown as text (never as a web page); an HTML page that is
// not a service report is rejected before any model call, like any other file that is not a report.
// Synthetic content only. In stub mode a file name with "othermaker-<serial>" is read as another maker's report.

const unique = () => `${Date.now()}${Math.floor(Math.random() * 1e6)}`;

const reportHtml = (token: string) =>
  `<!DOCTYPE html><html><head><meta charset="utf-8"><title>Service Report</title><script>window.__ran = 1</script></head><body>
<h1>Service report</h1><p>Work order: WO-${token.slice(-8)}</p>
<table><tr><td>Serial number</td><td>QQ${token.slice(-4)}</td></tr><tr><td>Labour hours</td><td>2.5</td></tr></table>
<p>Work performed: replaced the pump. Parts replaced: seal kit. Visit date 2026-11-20. Technician A. Example.</p>
<p>Instrument model: Test Cytometer. Fault: no flow. Repair completed.</p><!-- ${token} --></body></html>`;

const errorHtml = (token: string) =>
  `<!DOCTYPE html><html><head><title>404</title></head><body><h1>Page not found</h1><p>The page you asked for could not be found on this server, please check the address and try again later.</p><!-- ${token} --></body></html>`;

test('an HTML page that is not a service report is rejected, with no draft left', async ({ page, request }) => {
  const before = new Set(await listReportIds(request));
  await page.goto('/#/new');
  await page.getByTestId('intake-file-input').setInputFiles({
    name: 'error-page.html',
    mimeType: 'text/html',
    buffer: Buffer.from(errorHtml(unique())),
  });
  await page.getByTestId('intake-upload').click();

  await expect(page.getByText("This doesn't look like a service report.")).toBeVisible({ timeout: TIMEOUT.flow });
  await expect(page.getByRole('button', { name: /Confirm & continue/ })).toHaveCount(0);
  const after = await listReportIds(request);
  expect(after.filter((id) => !before.has(id))).toEqual([]);
});

test('an HTML service report is accepted and shown as a PDF copy or text, not as a web page', async ({ page, request }) => {
  const before = new Set(await listReportIds(request));
  try {
    await acceptedReportFlow(page, request);
  } finally {
    await deleteReports(request, (await listReportIds(request)).filter((id) => !before.has(id)));
  }
});

async function acceptedReportFlow(page: Page, request: APIRequestContext) {
  const token = unique();
  await page.goto('/#/new');
  await page.getByTestId('intake-file-input').setInputFiles({
    name: `othermaker-QQ${token.slice(-4)}-report.html`,
    mimeType: 'text/html',
    buffer: Buffer.from(reportHtml(token)),
  });
  await page.getByTestId('intake-upload').click();

  // Past the gate: the report is recognised, so the confirm screen (not the rejection) appears.
  await expect(page.getByText('Detected from the document')).toBeVisible({ timeout: TIMEOUT.flow });
  await expect(page.getByText("This doesn't look like a service report.")).toHaveCount(0);

  // The original pane shows the report (a PDF copy or its text, never the markup); no script of the file ran.
  const show = page.getByRole('button', { name: 'Show scan' });
  if (await show.isVisible()) await show.click();
  const pane = page.locator('aside[aria-label="Original scan"]');
  await expect(pane.locator('.original-text-body, img').first()).toBeVisible();
  const src = await page.getByRole('link', { name: 'View original scan' }).getAttribute('href');
  const inline = await request.get(src!.split('?')[0] + '?inline=1');
  // The PDF copy when the backend has Chromium, else the extracted text; never the page itself.
  // E2E_EXPECT_HTML_PDF=1 (backend started with HTML_PDF_CHROMIUM_PATH) makes the text fallback a failure,
  // and also checks the page images the review screens draw from.
  const type = inline.headers()['content-type'] ?? '';
  expect(type).not.toContain('text/html');
  if (process.env.E2E_EXPECT_HTML_PDF === '1') {
    expect(type).toContain('application/pdf');
    const id = src!.match(/attachments\/([^/]+)\/file/)?.[1];
    expect(id).toBeTruthy();
    const pageImage = await request.get(src!.split('/attachments/')[0] + `/attachments/${id}/pages/1?width=900`);
    expect(pageImage.headers()['content-type']).toBe('image/png');
    expect((await inline.body()).subarray(0, 5).toString()).toBe('%PDF-');
  } else {
    expect(type).toMatch(/application\/pdf|text\/plain/);
  }
  // The file's own script never ran: its marker would be on the window of a page that rendered it.
  expect(await page.evaluate(() => (window as unknown as { __ran?: number }).__ran)).toBeUndefined();
}
