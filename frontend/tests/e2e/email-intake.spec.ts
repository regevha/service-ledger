import type { APIRequestContext, Page, Route } from '@playwright/test';
import type { AllowedSender, EmailLogRow, HeldFile } from '../../src/api/emailIntake';
import type { Report, ReportSource } from '../../src/api/types';
import { test, expect } from './coverage';
import { API_BASE, listReportIds, okJson, seedReport } from './helpers/api';

const receivedAt = '2026-11-02T10:00:00Z';
const mailbox = {
  enabled: true,
  mailbox_setup: 'configured',
  mailbox: 'folder',
  sender: 'folder',
  intake_address: 'reports@example.org',
  max_pdfs_per_message: 10,
  max_pdf_megabytes: 20,
  poll_interval_seconds: 60,
  automatic_enabled: true,
  automatic_status: 'never_run',
  automatic_check: null,
  manual_check: null,
  receipt_check: null,
  receipt_links_enabled: false,
};

const corsHeaders = {
  'access-control-allow-origin': '*',
  'access-control-allow-headers': 'content-type',
  'access-control-allow-methods': 'GET, POST, PATCH, PUT, DELETE, OPTIONS',
};

function emailRoute(page: Page, path: RegExp, handler: (route: Route) => Promise<void>) {
  return page.route(path, (route) => route.request().method() === 'OPTIONS'
    ? route.fulfill({ status: 204, headers: corsHeaders })
    : handler(route));
}

function json(route: Route, data: unknown, status = 200) {
  return route.fulfill({ json: data, status, headers: corsHeaders });
}

async function mockMailbox(page: Page, enabled = true) {
  await emailRoute(page, /\/email-intake\/status$/, (route) => json(route, { ...mailbox, enabled, mailbox_setup: enabled ? 'configured' : 'off' }));
  await emailRoute(page, /\/email-intake\/held$/, (route) => json(route, []));
}

test('disabled email intake shows its status', async ({ page }) => {
  await mockMailbox(page, false);

  await page.goto('/#/admin/email/allowed');
  await expect(page.getByText('Email intake is off.', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Add a sender' })).toHaveCount(0);
});

test('incomplete mailbox setup is distinct from a failed check', async ({ page }) => {
  await emailRoute(page, /\/email-intake\/status$/, (route) => json(route, { ...mailbox, enabled: false, mailbox_setup: 'required' }));
  await page.goto('/#/admin/email/allowed');
  await expect(page.getByRole('alert').filter({ hasText: 'Mailbox setup required' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Check for new mail' })).toHaveCount(0);
});

for (const tag of ['', ' @phone']) {
  test(`a disconnected Gmail mailbox shows a reconnect message${tag}`, async ({ page }) => {
    await emailRoute(page, /\/email-intake\/status$/, (route) => json(route, {
      ...mailbox,
      mailbox: 'gmail',
      sender: 'gmail',
      automatic_status: 'failing',
      automatic_check: { checked_at: receivedAt, succeeded_at: null, error_code: 'gmail_reconnect' },
    }));
    await emailRoute(page, /\/email-intake\/(allowed-senders|held)$/, (route) => json(route, []));
    await page.goto('/#/admin/email/allowed');
    const automatic = page.locator('.ei-check').filter({ has: page.getByRole('heading', { name: 'Automatic polling' }) });
    await expect(automatic.getByText('The Gmail mailbox needs to be reconnected.')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Check for new mail' })).toBeVisible();
  });

  test(`admin can pause and resume automatic polling and set its interval${tag}`, async ({ page }) => {
    let settings = { enabled: true, interval_minutes: 1 };
    let rejectSave = false;
    const attempts: (typeof settings)[] = [];
    const status = () => ({
      ...mailbox, automatic_status: settings.enabled ? 'stale' : 'off',
      automatic_enabled: settings.enabled, poll_interval_seconds: settings.interval_minutes * 60,
    });
    await emailRoute(page, /\/email-intake\/status$/, (route) => json(route, status()));
    await emailRoute(page, /\/email-intake\/(allowed-senders|held)$/, (route) => json(route, []));
    await emailRoute(page, /\/email-intake\/automatic-polling$/, (route) => {
      expect(route.request().method()).toBe('PUT');
      attempts.push(route.request().postDataJSON());
      if (rejectSave) return json(route, { detail: 'Unavailable' }, 503);
      settings = route.request().postDataJSON();
      return json(route, status());
    });
    await page.goto('/#/admin/email/allowed');
    await expect(page.getByText('No recent check', { exact: true })).toBeVisible();
    const edit = page.getByRole('button', { name: 'Edit schedule' });
    const form = page.getByRole('form', { name: 'Polling schedule' });
    const toggle = page.getByRole('switch', { name: 'Automatic polling' });
    const interval = page.getByRole('spinbutton', { name: 'Interval (minutes)' });
    const save = form.getByRole('button', { name: 'Save', exact: true });

    await edit.click();
    await expect(toggle).toBeFocused();
    await expect(save).toBeDisabled();
    await expect(page.locator('.ei-check').filter({ has: page.getByRole('heading', { name: 'Automatic polling' }) })
      .getByRole('form', { name: 'Polling schedule' })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await interval.fill('15');
    await form.getByRole('button', { name: 'Cancel' }).click();
    await expect(edit).toBeFocused();
    expect(attempts).toEqual([]);

    await edit.click();
    await expect(interval).toHaveValue('1');
    await interval.fill('61');
    await save.click();
    expect(attempts).toEqual([]);
    expect(await interval.evaluate((input) => (input as HTMLInputElement).validity.rangeOverflow)).toBe(true);
    await interval.fill('5');
    rejectSave = true;
    await save.click();
    await expect(form.getByRole('alert')).toContainText('Could not save polling settings');
    await expect(interval).toHaveValue('5');
    await expect(page.getByText('Every minute', { exact: true })).toBeVisible();
    rejectSave = false;
    await save.click();
    await expect(page.getByText('Every 5 min', { exact: true })).toBeVisible();
    await expect(edit).toBeFocused();
    expect(attempts).toEqual([{ enabled: true, interval_minutes: 5 }, { enabled: true, interval_minutes: 5 }]);

    await edit.click();
    await toggle.uncheck();
    await expect(interval).toHaveCount(0);
    await save.click();
    await expect(page.getByText('Off', { exact: true })).toBeVisible();
    await expect(page.getByText('No recent check', { exact: true })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Check for new mail' })).toBeEnabled();
    expect(attempts.at(-1)).toEqual({ enabled: false, interval_minutes: 5 });
    await page.reload();
    await edit.click();
    await expect(toggle).not.toBeChecked();
    await expect(interval).toHaveCount(0);
    await toggle.check();
    await expect(interval).toHaveValue('5');
    await save.click();
    await expect(page.getByText('Every 5 min', { exact: true })).toBeVisible();
    expect(attempts.at(-1)).toEqual({ enabled: true, interval_minutes: 5 });
  });
}

test('manual check refreshes status without masking an automatic failure', async ({ page }) => {
  const failedCheck = { checked_at: receivedAt, succeeded_at: null, error_code: 'mailbox_unavailable' };
  const successfulCheck = { checked_at: receivedAt, succeeded_at: receivedAt, error_code: null };
  let manualCheck = false;
  let automaticFailed = true;
  await emailRoute(page, /\/email-intake\/status$/, (route) => json(route, {
    ...mailbox,
    automatic_status: automaticFailed ? 'failing' : 'healthy',
    automatic_check: automaticFailed ? failedCheck : successfulCheck,
    manual_check: manualCheck ? successfulCheck : null,
  }));
  await emailRoute(page, /\/email-intake\/(allowed-senders|held)$/, (route) => json(route, []));
  await emailRoute(page, /\/email-intake\/poll$/, (route) => {
    manualCheck = true;
    return json(route, { handled: 0 });
  });

  await page.goto('/#/admin/email/allowed');
  const automatic = page.getByRole('alert').filter({ has: page.getByRole('heading', { name: 'Automatic polling' }) });
  await expect(automatic).toContainText('Failed');
  await page.getByRole('button', { name: 'Check for new mail' }).click();
  await expect(page.getByText('No new emails to process.')).toBeVisible();
  await expect(page.getByText('Manual check', { exact: true })).toBeVisible();
  await expect(automatic).toContainText('The inbox could not be reached or read.');

  automaticFailed = false;
  await page.reload();
  await expect(page.getByText('Working', { exact: true })).toBeVisible();
  await expect(page.getByText('Last attempt', { exact: false })).toHaveCount(0);
});

async function exerciseAllowedSenderSettings(page: Page) {
  await mockMailbox(page);
  let sender: AllowedSender | undefined;
  let sendersAvailable = false;
  let rejectFirstSave = true;
  await emailRoute(page, /\/email-intake\/allowed-senders(?:\/address-1)?$/, async (route) => {
    switch (route.request().method()) {
      case 'POST': {
        const data = route.request().postDataJSON();
        expect(data).toEqual({ kind: 'address', value: 'lab@example.org', label: 'Lab team', send_receipts: false });
        if (rejectFirstSave) {
          rejectFirstSave = false;
          return json(route, { detail: 'Unavailable' }, 503);
        }
        sender = { ...data, id: 'address-1', created_at: receivedAt, receipts_opted_out: false };
        return json(route, sender, 201);
      }
      case 'PATCH': {
        const data = route.request().postDataJSON();
        expect(data).toEqual({ label: 'Field team', send_receipts: true });
        sender = { ...sender!, ...data };
        return json(route, sender);
      }
      case 'DELETE':
        sender = undefined;
        return route.fulfill({ status: 204, headers: corsHeaders });
      default:
        if (!sendersAvailable) {
          return json(route, { detail: 'Unavailable' }, 503);
        }
        return json(route, sender ? [sender] : []);
    }
  });

  await page.goto('/#/admin/email/allowed');
  await expect(page.getByText('reports@example.org', { exact: true })).toBeVisible();
  await expect(page.getByText('Test mailbox', { exact: true })).toBeVisible();
  const loadError = page.getByRole('alert').filter({ hasText: 'Could not load the allowed senders' });
  await expect(loadError).toBeVisible();
  sendersAvailable = true;
  await loadError.getByRole('button', { name: 'Try again' }).click();
  const add = page.getByRole('button', { name: 'Add a sender' });
  const addDialog = page.getByRole('dialog', { name: 'Add sender', exact: true });
  await add.click();
  await expect(addDialog).toBeVisible();
  const narrow = (await page.viewportSize())!.width <= 620;
  const address = addDialog.getByRole('textbox', { name: 'Email address' });
  await expect(narrow ? addDialog.getByRole('heading') : address).toBeFocused();
  await page.keyboard.press('Tab');
  expect(await addDialog.evaluate((dialog) => dialog.contains(document.activeElement))).toBe(true);
  await page.keyboard.press('Escape');
  await expect(addDialog).toHaveCount(0);
  await expect(add).toBeFocused();
  await add.click();
  const role = addDialog.getByRole('textbox', { name: 'Team or role' });
  const receipts = addDialog.getByRole('switch', { name: 'Send automatic receipts' });
  await expect(page.getByText('A whole domain', { exact: true })).toHaveCount(0);
  await expect(receipts).toBeChecked();
  await page.getByRole('button', { name: 'Add sender' }).click();
  await expect(address).toHaveAttribute('aria-invalid', 'true');
  await expect(role).toHaveAttribute('aria-invalid', 'true');
  await address.fill('example.org');
  await role.fill('Lab team');
  await page.getByRole('button', { name: 'Add sender' }).click();
  await expect(address).toHaveAttribute('aria-invalid', 'true');
  await address.fill('LAB@EXAMPLE.ORG');
  await receipts.uncheck();
  await expect(receipts).toHaveAccessibleDescription('Reports still come through. No receipts are sent.');
  await addDialog.getByRole('button', { name: 'Add sender' }).click();
  await expect(addDialog.getByRole('alert')).toContainText('Could not save the sender.');
  await expect(address).toHaveValue('LAB@EXAMPLE.ORG');
  await expect(receipts).not.toBeChecked();
  await addDialog.getByRole('button', { name: 'Add sender' }).click();
  await expect(addDialog).toHaveCount(0);
  await expect(add).toBeFocused();

  const row = page.getByRole('row').filter({ hasText: 'lab@example.org' });
  await expect(row).toContainText('Lab team');
  const receiptSetting = row.locator('[data-label="Receipts"]');
  await expect(receiptSetting).toHaveText('Off');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.reload();
  const edit = row.getByRole('button', { name: 'Edit lab@example.org' });
  const editDialog = page.getByRole('dialog', { name: 'Edit sender', exact: true });
  const editRole = editDialog.getByRole('textbox', { name: 'Team or role' });
  const editReceipts = editDialog.getByRole('switch', { name: 'Send automatic receipts' });
  const save = editDialog.getByRole('button', { name: 'Save changes' });
  await edit.click();
  await expect(editDialog.getByText('lab@example.org', { exact: true })).toBeVisible();
  await expect(editDialog.getByRole('textbox', { name: 'Email address' })).toHaveCount(0);
  await expect(editReceipts).not.toBeChecked();
  await expect(save).toBeDisabled();
  await editRole.fill('Discarded label');
  await editDialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(edit).toBeFocused();
  await edit.click();
  await expect(editRole).toHaveValue('Lab team');
  await editRole.fill('Field team');
  await editReceipts.check();
  await save.click();
  await expect(editDialog).toHaveCount(0);
  await expect(edit).toBeFocused();
  await expect(row).toContainText('Field team');
  await expect(receiptSetting).toHaveText('On');
  sender = { ...sender!, receipts_opted_out: true };
  await page.reload();
  await expect(receiptSetting).toContainText('Sender unsubscribed');
  await expect(receiptSetting).toContainText('Off');
  await edit.click();
  await expect(editReceipts).not.toBeChecked();
  await expect(editReceipts).toBeDisabled();
  await editDialog.getByRole('button', { name: 'Cancel' }).click();

  await row.getByRole('button', { name: 'Remove lab@example.org' }).click();
  await page.getByRole('alertdialog', { name: 'Confirm remove sender' }).getByRole('button', { name: 'Confirm remove' }).click();
  await expect(row).toHaveCount(0);
  await expect(page.getByText('No allowed senders yet.', { exact: false })).toBeVisible();
}

test('admin manages address-only senders and their receipt preference', ({ page }) => exerciseAllowedSenderSettings(page));
test('admin manages address-only senders and their receipt preference @phone', ({ page }) => exerciseAllowedSenderSettings(page));

async function exerciseHeldReview(page: Page, request: APIRequestContext, layout: 'desktop' | 'phone') {
  await mockMailbox(page);
  const draft = await okJson<Report>(await request.post(API_BASE + '/reports', { data: {} }), 'seed the draft destination');
  const source: ReportSource = {
    channel: 'email', sender_label: 'Field team', sender_address: 'lab@example.org', received_at: receivedAt,
    original_filename: 'pump-inspection.pdf', read_state: 'queued', needs_report_type: false,
  };
  await emailRoute(page, new RegExp('/reports/' + draft.id + '$'), (route) => json(route, { ...draft, source }));
  let held: HeldFile[] = [
    { id: 'held-1', received_at: receivedAt, sender_label: 'Field team', sender_address: 'lab@example.org',
      original_filename: 'pump-inspection.pdf', position: 1, reason: 'Unknown form', page_count: 3, size_bytes: 1024 },
    { id: 'held-2', received_at: receivedAt, sender_label: null, sender_address: null,
      original_filename: null, position: 2, reason: 'Low confidence', page_count: null, size_bytes: 2097152 },
  ];
  const firstKey = '9d1bbf45-1a5e-4fa9-afd2-24c530c81def';
  let firstPreviewWorks = false;
  let releaseWorks = false;
  let releases = 0;
  let deletes = 0;
  const png = Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
    'base64',
  );
  await emailRoute(page, /\/email-intake\/held\/held-[12]\/pages\/[123]$/, (route) => {
    if (!firstPreviewWorks || new URL(route.request().url()).pathname.includes('/held-2/')) {
      return json(route, { detail: 'Could not preview this PDF.' }, 422);
    }
    return route.fulfill({
      status: 200, contentType: 'image/png', body: png, headers: {
        ...corsHeaders, 'x-held-preview-key': firstKey, 'access-control-expose-headers': 'X-Held-Preview-Key',
      },
    });
  });
  await emailRoute(page, /\/email-intake\/held(?:\/held-[12](?:\/release)?)?$/, (route) => {
    switch (route.request().method()) {
      case 'POST':
        expect(new URL(route.request().url()).pathname).toBe('/email-intake/held/held-1/release');
        expect(route.request().postDataJSON()).toEqual({ preview_key: firstKey });
        if (!releaseWorks) return json(route, { detail: 'Temporarily unavailable' }, 503);
        releases += 1;
        held = held.filter(({ id }) => id !== 'held-1');
        return json(route, { report_id: draft.id, read_state: 'queued' });
      case 'DELETE':
        expect(new URL(route.request().url()).pathname).toBe('/email-intake/held/held-2');
        deletes += 1;
        held = held.filter(({ id }) => id !== 'held-2');
        return route.fulfill({ status: 204, headers: corsHeaders });
      default:
        return json(route, held);
    }
  });

  await page.goto('/#/admin/email');
  const first = page.getByRole('button', { name: 'Review PDF: pump-inspection.pdf' });
  const queue = page.getByRole('list', { name: 'Held PDFs' });
  await expect(queue.getByText('Field team · lab@example.org')).toBeVisible();
  await expect(queue.getByText('3 pages · 1 KB')).toBeVisible();
  await expect(queue.getByText('Attachment 2')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Create draft' })).toHaveCount(0);
  await first.click();
  const dialog = page.getByRole('dialog', { name: 'pump-inspection.pdf' });
  const create = dialog.getByRole('button', { name: 'Create draft' });
  await expect(dialog.getByRole('heading')).toBeFocused();
  await expect(dialog.getByRole('alert')).toHaveText('Could not load this page.Retry preview');
  await expect(create).toBeDisabled();
  // A held PDF is never handed to the browser's PDF viewer: only the sandboxed page images are shown.
  await expect(dialog.getByRole('link', { name: 'Open in browser' })).toHaveCount(0);
  await expect(dialog.getByRole('link')).toHaveCount(0);
  expect(releases).toBe(0);

  firstPreviewWorks = true;
  await dialog.getByRole('button', { name: 'Retry preview' }).click();
  await expect(create).toBeEnabled();
  const [dialogBox, previewBox, closeBox, createBox] = await Promise.all([
    dialog.boundingBox(),
    dialog.getByRole('region', { name: 'PDF preview' }).boundingBox(),
    dialog.getByRole('button', { name: 'Close', exact: true }).boundingBox(),
    create.boundingBox(),
  ]);
  if (!dialogBox || !previewBox || !closeBox || !createBox) throw new Error('The PDF review layout is not visible');
  if (layout === 'desktop') {
    const viewport = page.viewportSize()!;
    const rightMargin = viewport.width - dialogBox.x - dialogBox.width;
    expect(dialogBox.x).toBeGreaterThan(32);
    expect(Math.abs(dialogBox.x - rightMargin)).toBeLessThan(16);
    expect(previewBox.height).toBeGreaterThanOrEqual(dialogBox.height - 4);
    expect(previewBox.x + previewBox.width).toBeLessThanOrEqual(Math.min(closeBox.x, createBox.x));
  } else {
    expect(previewBox.width).toBeGreaterThanOrEqual(dialogBox.width - 4);
    expect(closeBox.y + closeBox.height).toBeLessThan(previewBox.y);
    expect(previewBox.y + previewBox.height).toBeLessThan(createBox.y);
  }
  const pagePicker = dialog.getByRole('combobox', { name: 'Go to page' });
  await expect(pagePicker).toHaveValue('1');
  await pagePicker.selectOption('3');
  await expect(dialog.getByRole('img', { name: 'Page 3 of 3' })).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Next page' })).toBeDisabled();
  await dialog.getByRole('button', { name: 'Previous page' }).click();
  await expect(pagePicker).toHaveValue('2');
  await expect(dialog.getByRole('img', { name: 'Page 2 of 3' })).toBeVisible();
  await expect(create).toBeEnabled();
  await dialog.getByRole('button', { name: 'Zoom in' }).click();
  await expect(dialog.getByText('150%')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(first).toBeFocused();

  await first.click();
  await expect(create).toBeEnabled();
  await create.click();
  await expect(dialog.getByRole('alert')).toHaveText('Could not create a draft. Try again.');
  await expect(page).toHaveURL(/#\/admin\/email\/held$/);
  expect(releases).toBe(0);
  releaseWorks = true;
  await create.click();
  await expect(page).toHaveURL(new RegExp('#/reports/' + draft.id + '$'));
  await expect(page.getByText('Being read now.', { exact: true })).toBeVisible();
  expect(releases).toBe(1);

  await page.goBack();
  await expect(page).toHaveURL(/#\/admin\/email\/held$/);
  await expect(page.getByRole('link', { name: 'Held PDFs 1' })).toBeVisible();
  await expect(first).toHaveCount(0);
  await page.getByRole('button', { name: 'Review PDF: Attachment 2' }).click();
  const second = page.getByRole('dialog', { name: 'Attachment 2' });
  await expect(second.getByRole('group', { name: 'PDF pages' })).toHaveCount(0);
  await expect(second.getByRole('button', { name: 'Create draft' })).toBeDisabled();
  const remove = second.getByRole('button', { name: 'Delete PDF' });
  await remove.click();
  const confirm = second.getByRole('button', { name: 'Confirm delete' });
  await expect(second.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused();
  await second.getByRole('button', { name: 'Cancel', exact: true }).click();
  await expect(remove).toBeFocused();
  expect(deletes).toBe(0);
  await remove.click();
  await confirm.click();
  await expect(page.getByText('Nothing to check.')).toBeVisible();
  expect(deletes).toBe(1);
}

test('admin reviews each PDF before creating a draft', ({ page, request }) => exerciseHeldReview(page, request, 'desktop'));
test('admin reviews each PDF before creating a draft @phone', ({ page, request }) => exerciseHeldReview(page, request, 'phone'));

test('admin can browse the email log', async ({ page }) => {
  await mockMailbox(page);
  const recent: EmailLogRow = {
    id: 'email-1', received_at: receivedAt, sender_label: 'Field team', sender_address: 'lab@example.org',
    outcome: 'processed', reason: null, file_count: 2, files_loaded: 1, files_held: 1, files_refused: 0,
    files_skipped: 0, reply_status: 'sent',
  };
  await emailRoute(page, /\/email-intake\/log\?/, (route) => {
    const older = new URL(route.request().url()).searchParams.get('offset') === '50';
    const entry = older
      ? { ...recent, id: 'email-2', sender_label: null, sender_address: null, outcome: 'sender_not_verified',
          file_count: 0, files_loaded: 0, files_held: 0, reply_status: 'failed' }
      : recent;
    return json(route, { total: 51, items: [entry] });
  });
  await page.goto('/#/admin/email/log');
  const log = page.getByRole('region', { name: 'Email log' });
  await expect(log).toContainText('2 attachments: 1 loaded, 1 held');
  await expect(log.getByRole('cell', { name: 'Sent', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Older' }).click();
  await expect(log).toContainText('Dropped: sender could not be confirmed');
  await expect(log).toContainText('Tried 3 times');
  await expect(page.getByRole('button', { name: 'Older' })).toBeDisabled();
  await page.getByRole('button', { name: 'Newer' }).click();
  await expect(log).toContainText('Handled');
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(log).toContainText('Handled');
});

test('email draft waits for reading and continues the same report when it needs a report type', async ({ page, request }) => {
  const { reportId, attachmentId } = await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', extract: false });
  const report = await okJson<Report>(await request.get(API_BASE + '/reports/' + reportId), 'read draft');
  let source: ReportSource = {
    channel: 'email', received_at: receivedAt, sender_label: 'Field team', sender_address: 'lab@example.org',
    read_state: 'waiting_for_limit', needs_report_type: false,
  };
  await emailRoute(page, new RegExp('/reports/' + reportId + '$'), (route) =>
    json(route, { ...report, status: 'draft', instrument_id: null, template_id: null, source }));
  await emailRoute(page, new RegExp('/reports/' + reportId + '/intake-state$'), (route) =>
    json(route, {
      report_id: reportId, status: 'draft', attachment_id: attachmentId,
      translation_status: null, translation_required: false,
      latest_jobs: { translate: null, classify: null, extract: null }, source,
    }));

  const ids = await listReportIds(request);
  await page.goto('/#/reports/' + reportId);
  await expect(page.getByText('Received by email · Field team', { exact: false })).toBeVisible();
  await expect(page.getByText('Waiting for the daily limit.', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Continue', exact: true })).toHaveCount(0);

  source = { ...source, read_state: 'queued' };
  await page.reload();
  await expect(page.getByText('Being read now.', { exact: true })).toBeVisible();
  source = { ...source, read_state: 'needs_person', needs_report_type: true };
  await page.getByRole('button', { name: 'Check again' }).click();
  await expect(page.getByText('Needs a report type.', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Continue', exact: true }).click();
  await expect(page).toHaveURL(new RegExp('#/new/' + reportId + '$'));
  await expect(page.getByText('The app did not recognise this kind of report.', { exact: false })).toBeVisible();
  expect(await listReportIds(request)).toEqual(ids);
});
