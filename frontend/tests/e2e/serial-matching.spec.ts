import { test, expect } from './coverage';
import { uniquePdf } from './unique-upload';
import { TIMEOUT } from './timeouts';
import { API_BASE } from './helpers/api';
import { finalizeFromReview } from './finalize-helper';

// A model alone can't tell two units of one model apart, so a fleet with
// several FACSAria IIIs used to send every upload to the manual pick. The
// serial number printed on the document now picks the unit. In stub mode the
// "reader" finds a serial when the uploaded file's own name contains one
// (classification.py::_stub_serial_read), which is what this test uses.
test('a document naming a serial number is assigned to that unit even when its model has several', async ({ page, request }) => {
  const serial = `SM-${Date.now()}`;
  const created = await request.post(`${API_BASE}/instruments`, {
    // Its lab manager is a marker: the report the upload makes shows it once it is on this unit.
    data: { name: `Aria serial test ${serial}`, model: 'FACSAria III', manufacturer: 'BD', serial_number: serial, lab_manager: `Serial ${serial}` },
  });
  expect(created.status()).toBe(201);
  const instrumentId = (await created.json()).id as string;

  // A second FACSAria III left in the fleet would make every later upload of that
  // model need a manual pick (and shift the first FACSAria III in lists), so the
  // unit and its report are removed whatever the outcome (deleting an instrument
  // deletes its reports).
  try {
    await page.goto('/#/new');
    await page.getByTestId('tab-new').click();
    await page.locator('input[type="file"]').setInputFiles({
      name: `service_${serial}.pdf`,
      mimeType: 'application/pdf',
      buffer: uniquePdf('%PDF-1.4 serial test'),
    });
    await page.click('button:has-text("Upload & classify")');

    // Straight through to review: no manual pick, even though two FACSAria IIIs exist.
    await expect(page.locator('#review-report-date')).toBeVisible({ timeout: TIMEOUT.flow });
    await expect(page.locator('#serial-notice')).toContainText(`Matched to FACSAria III (${serial})`);

    await finalizeFromReview(page);
    await expect(page.locator('.success-panel')).toBeVisible({ timeout: TIMEOUT.ui });

    // The report belongs to that unit, not to the other Aria.
    await page.getByTestId('tab-reports').click();
    await page.locator('input[aria-label="Lab manager"]').fill(`Serial ${serial}`);
    await expect(page.getByTestId('report-row')).toHaveCount(1);
    await expect(page.getByTestId('report-row')).toContainText(`FACSAria III (${serial})`);
  } finally {
    await request.delete(`${API_BASE}/instruments/${instrumentId}`);
  }
});

// On the confirm screen the model and the serial are separate reads, each with
// its own state, and a serial that belongs to another model shows up as two
// fields that disagree rather than being folded into one dropdown label.
test('the confirm screen shows the model and the serial as separate fields', async ({ page }) => {
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  // The sample work order reads as an LSRFortessa; this serial is the FACSAria III's.
  await page.locator('input[type="file"]').setInputFiles({
    name: 'sample-work-order-P900001A0003.pdf',
    mimeType: 'application/pdf',
    buffer: uniquePdf('%PDF-1.4 x'),
  });
  await page.click('button:has-text("Upload & classify")');
  await page.waitForSelector('.class-row', { timeout: TIMEOUT.flow });

  await expect(page.locator('#read-model')).toContainText('LSRFortessa');
  await expect(page.locator('#read-serial')).toContainText('P900001A0003');
  await expect(page.locator('#read-serial .badge')).toHaveText('demo value');
  await expect(page.locator('#read-serial')).toContainText('different model');
});
