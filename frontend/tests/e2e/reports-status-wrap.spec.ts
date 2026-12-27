import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect } from './coverage';
import { API_BASE, okJson, seedReport } from './helpers/api';
import { openReports } from './helpers/ui';
import { TIMEOUT } from './timeouts';

// SL-200 (UX review should-fix 1): on a narrow Reports list the Status column was too small for the status pill
// and the photo count side by side, and the count was cut off. The cell now wraps its pills onto a second line.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
// An invented image (photo-fixtures/LICENSES.md).
const NO_FACE = path.join(__dirname, 'photo-fixtures', 'no_face.jpg');

for (const [name, size] of [
  ['iPad mini, upright', { width: 768, height: 1024 }],
  ['phone', { width: 390, height: 844 }],
  ['desktop', { width: 1280, height: 800 }],
] as const) {
  test(`${name}: the whole photo count shows inside the Status cell`, async ({ page, request }) => {
    await page.setViewportSize(size);
    const marker = `E2E-Status-Wrap-${Date.now()}`;
    const { reportId } = await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker });
    for (let i = 0; i < 2; i += 1) {
      await okJson(
        await request.post(`${API_BASE}/reports/${reportId}/photos`, { data: readFileSync(NO_FACE), headers: { 'Content-Type': 'image/jpeg' } }),
        'add photo'
      );
    }

    await openReports(page);
    const row = page.locator(`[data-testid="report-row"]:has-text("${marker}")`);
    await expect(row).toHaveCount(1, { timeout: TIMEOUT.ui });
    const cell = row.locator("span[data-label='Status']");
    const pill = cell.getByTestId('photo-count-pill');
    await expect(pill).toHaveText('2 photos');
    const [pillBox, cellBox, tableBox] = await Promise.all([pill.boundingBox(), cell.boundingBox(), page.locator('.report-table').boundingBox()]);
    expect(pillBox!.x + pillBox!.width, 'the photo count ends inside its cell').toBeLessThanOrEqual(cellBox!.x + cellBox!.width + 1);
    expect(pillBox!.x + pillBox!.width, 'the photo count ends inside the table').toBeLessThanOrEqual(tableBox!.x + tableBox!.width - 1);
  });
}
