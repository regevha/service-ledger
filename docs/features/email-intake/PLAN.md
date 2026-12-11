# Email intake status and rollout

The [product brief](PRODUCT.md) defines acceptance. See the [API](API.md), [data model](DATA_MODEL.md), and [design](DESIGN.md) for the contracts. Use the [runbook](DEMO.md) to repeat the live acceptance check.

## Status as of 2026-11-30

[PR #393](https://github.com/regevha/service-ledger/pull/393) is open against `main`. The existing head `8338d20` passed [scope and migration-head checks](https://github.com/regevha/service-ledger/actions/runs/46190302093) and [full GitHub CI](https://github.com/regevha/service-ledger/actions/runs/46190302112). The completion changes add automatic poll health, separate receipt status, and expanded acceptance coverage.

### Verified

- The November 30 clean candidate passed the scope and migration checks, Ruff, the mypy baseline, OpenAPI generation, and the frontend build. It passed 1,640 backend tests with 11 expected failures and 95.10% coverage, 118 frontend unit tests, and 11 Email Intake browser tests across desktop and phone. A separate 188-test run covered email intake, PDF rendering, and shared access. Tests cover replay, concurrent polls, limits, retries, rollback, stale automatic status and recovery. A successful manual poll leaves automatic failures visible.
- In a dedicated Gmail inbox, the unlisted sender's message was moved to Trash after being recorded as `unknown_sender`. It created no attachment, report, or receipt. The sender's allowlist entry was restored.
- The same sender's authorized message was processed through the Admin **Check for new mail** button. The recognized PDF reached human review after live classification and extraction. The unsupported text attachment was rejected without storage.
- The local watcher recorded an empty check, then picked up a synthetic scan on a later cycle with a configured 60-second interval. The scan was held for review. Releasing it created one email-sourced draft with the original PDF attached.
- Admin showed a recent automatic success while the watcher was active and a stale status after it stopped. The recognized report opened with email provenance.
- The two authorized messages each received one Gmail receipt on their original threads. An empty follow-up check processed zero messages.
- The revised Admin layout groups mailbox controls and health above the management views. It was verified in Chromium at desktop and phone widths.

### Automatic polling and mailbox setup

- Admin saves a shared on/off switch and a 1–60 minute interval. A manual check remains available when automatic polling is paused.
- **No recent check** flags an enabled schedule with no recent attempt. **Mailbox setup required** flags incomplete deployment configuration. Mailbox check failures and receipt delivery failures appear separately.
- Receipts can open a specific report when the protected URL is configured. Verify the link from a recipient's network and login before rollout.
- The backend tests verify that pausing leaves a synthetic inbox message untouched, manual checks still process it, and automatic checks process subsequent messages only when due. The desktop and phone browser tests verify saving, cancelling, invalid intervals, retrying a failed save, and restoring the saved schedule after reload.
- A connection-only diagnostic and a sender-controlled way to resume receipts are open follow-ups. Verify Azure alerts during both a deliberate pause and an outage.
- Receipts can link to a confirmation page. Confirming turns receipts off for the addressed sender. Local Gmail can use a loopback HTTP URL. Production requires a recipient-reachable HTTPS origin for the confirmation route. A prepared email remains the fallback when a confirmation URL is unavailable. The IMAP fallback test uses simulated Gmail. Live production unsubscribe remains unverified.

### Address-only allowlist

- The allowlist grants access only to individual addresses. Legacy domain entries stay in the database without granting access. Each allowed address has a receipt preference, and pending retries follow the current preference. Sender unsubscribe is still honored.
- The Add and Edit dialogs were verified on desktop and mobile, including focus restoration on cancel and save, retaining changes after a failed save, and the receipt switch.

### Held PDF review

- The local preview shows the saved filename, verified sender, and hold reason. Draft creation requires a preview of that file. The original name follows the resulting report in its source details and stays out of report fields and exports.
- **Create draft** opens the report directly after a successful save. Browser Back returns to the remaining queue. Multi-page PDFs offer a page selector and adjacent-page buttons. The desktop dialog centers around the fitted page and keeps the review controls beside it.
- Tests verify the original bytes, inline response, release, deletion, migration round trip, and pruning. Two Gmail-delivered scans and one locally staged ambiguous PDF were previewed and left in the queue. A fresh Gmail acceptance run on the final PR revision remains part of the merge gate.
- The final UI checks exercised the page selector, failed-save recovery, direct draft navigation, and returning to the queue. At 1440×900 the fitted page stayed 842 CSS pixels tall while its surrounding side space dropped from about 210 to 25 CSS pixels per side.

### Before merging

Record the tested revision and all four [live Gmail cases](DEMO.md#live-gmail-acceptance-check) in the PR, and update its description and test checklist. Describe attachment protection as [structural PDF checks](ATTACHMENT_SECURITY.md). Verify scope, Alembic, and CI on the final PR revision. Merge into `main` after review, acceptance, and the product owner's explicit approval.

### Acceptance audit

- The browser confirmation tests start from links in real application receipts written to the isolated outbox. They cover desktop HTTPS configuration and phone-sized localhost HTTP, opening without an opt-out, retrying a failure, confirming, and processing a later report without a receipt. The email fallback is covered through the IMAP adapter with a simulated Gmail connection.
- The scheduled poll regression combines a recognized PDF that reaches human review and an ambiguous PDF that stays in Held. A damaged stored preview returns an error and yields no release key.
- The live runbook now uses one mixed automatic message and one post-opt-out message. This checks automatic draft creation, held review, and receipt suppression in the same acceptance run with four emails.
- Mail delivery, unlisted-sender rejection, manual report reading, and automatic holding were observed in earlier live Gmail runs. The November 30 audit used an isolated outbox and browser relay. Run the full checklist on the publication revision, including recognition via the live watcher and confirmation followed by silent intake. The full frontend browser matrix and GitHub CI still need to run on that revision.
- [PR #393](https://github.com/regevha/service-ledger/pull/393) also lists open attachment decisions. Malware scanning, parser process isolation, JavaScript-bearing vendor forms, email support for other formats, and inline-signature filtering remain tracked separately from this PDF-only intake workflow.

## Production rollout

Use a dedicated Gmail inbox and run `python -m app.email_poller --scheduled` once per minute in a scheduled Azure Container Apps Job in the ServiceLedger environment. Each job execution checks the saved Admin schedule before polling. The API can keep internal ingress for recipients who can reach it. Verify the job, receipt links, and alerts in the target environment. [Azure Container Apps Jobs](https://learn.microsoft.com/en-us/azure/container-apps/jobs)

- Keep intake disabled until the job, mailbox, and alerts are verified. Store the Gmail app password in Azure Key Vault, read it using the job's managed identity, and bind `EMAIL_APP_PASSWORD` through a Container Apps secret reference. If the production mailbox is Exchange Online, evaluate a mailbox-scoped Microsoft Graph integration separately. [Azure secrets](https://learn.microsoft.com/en-us/azure/container-apps/manage-secrets) · [Exchange Online application RBAC](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac)
- **Admin → Email intake** shows the last automatic check, last manual check, and receipt delivery status separately. Configure Azure Monitor against the poller's structured logs for repeated automatic failures, missing automatic successes while polling is enabled, and persistent receipt failures. Verify failure and recovery in the target environment. [Azure Monitor alerts](https://learn.microsoft.com/en-us/azure/azure-monitor/alerts/alerts-types)
- Role-based access and malware scanning remain production requirements in the [product brief](PRODUCT.md).
