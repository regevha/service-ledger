# Email intake setup and testing

Use an isolated local database and synthetic reports. The app creates a
draft and a receipt. A person still approves the report in ServiceLedger.

Use the folder inbox to exercise the flow locally. For approval of a change
to email intake, also complete the [live Gmail acceptance check](#live-gmail-acceptance-check).

## Start with the folder inbox

Follow the [local backend setup](../../../backend/README.md). In WSL or
Linux, activate the backend virtual environment and run
`alembic upgrade head` against the demo database. Set the following in the
ignored `backend/.env` file.

```dotenv
EMAIL_INTAKE_ENABLED=true
EMAIL_MAILBOX=folder
EMAIL_SENDER=folder
EMAIL_INTAKE_ADDRESS=intake@example.invalid
EMAIL_FAKE_INBOX_DIR=./storage/email/inbox
EMAIL_FAKE_OUTBOX_DIR=./storage/email/outbox
USE_LIVE_CLAUDE=false
```

Start the API and frontend. Start `python -m app.worker` in a separate
terminal, or set `WORKER_TRIGGER=local` in `backend/.env` for on-demand
reading. In **Admin → Email intake → Allowed senders**, add
`flow-team@example.org` with a team label. Then run these commands from
`backend/` with the same environment.

```bash
python -m app.tools.email_demo_send --from flow-team@example.org /path/to/synthetic-report.pdf
python -m app.email_poller --once
```

Use `python -m app.email_poller --watch` to read repeatedly during a local
demo. The watcher is separate from the report worker. Each handled
`.eml` is removed from the inbox after commit. Notifications are written
to `EMAIL_FAKE_OUTBOX_DIR`; the demo does not open an SMTP connection.
Unknown senders are logged without an address and receive no reply.

Open **Reports**, then a draft marked **By email**. A known text PDF with
a matching unit and template can be read automatically. If it requires a
template or translation, use **Continue**. Review the data and finalize
in the app. Files with no readable text appear under **Held PDFs**.
Choose **Review PDF**, wait for the preview, and select **Create draft** or
**Delete PDF**. The draft's source details keep the email attachment's name.

## Connect the dedicated Gmail inbox

1. Create a dedicated Gmail account, turn on 2-Step Verification, and
   create a Gmail app password named **ServiceLedger demo**. Use the
   [Google app-password help](https://support.google.com/mail/answer/185833)
   if the option is missing. For a managed account, the organization must
   allow the selected method. For the first live test, use a standalone
   demo account and send directly from one approved test address.
2. Set the app password in the ignored `backend/.env` file or the
   runtime's secret store. Keep it out of chat, Git, and logs. Reuse the
   app's internal shared password or set a new one for the demo.
3. In **Admin → Email intake → Allowed senders**, allowlist the test sender's
   exact **From** address. Use the live acceptance check below to send and
   verify the test messages.

```dotenv
EMAIL_INTAKE_ENABLED=true
EMAIL_MAILBOX=imap
EMAIL_SENDER=smtp
EMAIL_INTAKE_ADDRESS=your-dedicated-address@example.invalid
EMAIL_USERNAME=your-dedicated-address@example.invalid
EMAIL_APP_PASSWORD=<Gmail app password>
EMAIL_TRUSTED_AUTHSERV_ID=mx.google.com
EMAIL_IMAP_HOST=imap.gmail.com
EMAIL_IMAP_PORT=993
EMAIL_IMAP_FOLDER=INBOX
EMAIL_IMAP_TRASH_FOLDER=[Gmail]/Trash
EMAIL_SMTP_HOST=smtp.gmail.com
EMAIL_SMTP_PORT=465
SHARED_PASSWORD=<internal ServiceLedger password>
```

For local development without the ServiceLedger password, set
`EMAIL_INTAKE_LOCAL_NO_AUTH=true` in `backend/.env` and leave
`SHARED_PASSWORD` and `FRONTEND_DIST_DIR` unset. Start Uvicorn on
`127.0.0.1` with `--no-proxy-headers` and keep Vite on `127.0.0.1` too.
The Vite same-origin proxy is supported. Use this mode without public tunnels
or reverse proxies that expose the local servers.
Start the report worker with a live provider for the acceptance check. On
Nir's Codex preview, both the API and worker use
`USE_LIVE_CLAUDE=true` and `USE_LOCAL_CODEX=true`.

Use an empty inbox. The poller handles mail already present as well as new
mail. The IMAP adapter moves handled messages to Trash after commit. It
uses IMAP UID MOVE or UIDPLUS with deletion scoped to that message. Confirm the Trash folder name if Gmail
uses a localized name. SMTP delivery can be ambiguous after a disconnect.
Retries use the same Message-ID, and the intake log records failed sends.

Receipts reply in the original thread when the incoming message has a usable
Message-ID. They include a plain-text fallback and an HTML layout with each
attachment's outcome. The receipt shows the report type if it has already
been assigned, plus the instrument model and service date when available. With live
reading, the poller gives queued reports up to eight seconds per batch to finish
before sending the details it has. To include report links, set `EMAIL_REPORT_BASE_URL` to the
HTTPS address of the ServiceLedger instance protected by `SHARED_PASSWORD`.
Use a URL reachable by recipients and set it on both the API and email poller.
Report links open the specific report through the app's normal access controls.
For local Gmail mode, set `EMAIL_REPORT_BASE_URL=http://127.0.0.1:5173` (or
the loopback URL of your frontend). The recipient opens that link on the
machine running ServiceLedger.
The preferred receipt link opens a confirmation page. Selecting **Turn off receipts**
records the opt-out for that address. Reports still go through intake and **Allowed senders**
shows **Off** with **Sender unsubscribed**. In local Gmail mode the link can reuse the
loopback URL in `EMAIL_REPORT_BASE_URL` over HTTP. Open it on the machine running the preview.

If the confirmation URL is unavailable, the fallback prepares an email to the intake mailbox. Send it from
the same allowed address that received the receipt. When the next poll verifies
the message and processes the request, receipts stop for that address.
Reports from allowed senders still go through intake. The Admin screen has
no resubscribe control.
For the email fallback, the application records the opt-out, logs the action, and acknowledges the
message after the database commit. It sends no confirmation email.
The IMAP integration test uses a simulated Gmail transport. A live Gmail
unsubscribe remains a separate acceptance check.

Admins can also turn off **Send automatic receipts** for an allowed address.
Reports still load and pending receipt retries for that address are suppressed.
Before upgrading a deployment with legacy domain entries, identify the individual
addresses that should retain access. Upgrade the API and poller before resuming intake
so both enforce the new allowlist and receipt settings.

## Live Gmail acceptance check

Before approving a PR that changes email intake, run this check on the PR
revision in an isolated preview. GitHub CI runs the existing synthetic
`.eml` and browser checks. The live check uses a dedicated Gmail test inbox,
the configured Gmail transport, and the live report worker. For the OAuth
rollout, confirm that both `mailbox` and `sender` report `gmail` before testing.

1. Record the PR SHA and any local provider integration revision. Start the
   API, worker and frontend with a fresh test database seeded with the demo
   fleet and templates. Verify the enabled inbox and the exact allowlisted
   sender. Use a dedicated inbox containing only messages approved for this
   test. A poll handles messages already in the inbox and moves them to
   Trash after commit.
2. Identify a run ID, such as `SL-122-<short SHA>-<timestamp>`, and include
   it in the four subjects below. Use the same authorized Gmail test account
   in the disposable preview for all four messages. Give each recognized
   fixture a distinct byte digest so deduplication does not hide the result.
   For example, append a short PDF comment containing the run ID and case
   suffix after the final `%%EOF` of each synthetic copy. This preserves the
   text layer, as the browser tests' `uniquePdf` helper does.

   | Subject suffix | Attachments | Expected result |
   | --- | --- | --- |
   | `unlisted` | Same synthetic BD PDF as the recognized case | Gmail moves the message to Trash after it is recorded as `unknown_sender`. The log stores no sender address, and the message creates no attachment, report, or receipt. |
   | `recognized` | [Synthetic BD report](../../../frontend/tests/e2e/fixtures/synthetic-confident-scan.pdf) and a harmless `unsupported.txt` | The PDF automatically becomes one email-sourced report and the worker reads it to human review. The text file is logged as `unsupported_type` and creates no stored attachment or report. |
   | `automatic` | A second copy of the recognized synthetic BD PDF and the [synthetic scan without a text layer](../../../frontend/tests/e2e/fixtures/synthetic-sample-work-order.pdf) | The scheduled poll creates and reads the recognized PDF to human review without a release. The scan appears in **Held PDFs** with its name, verified sender, and reason. Use **Review PDF → Create draft** on the scan and verify its filename in the draft's source details. |
   | `after-opt-out` | A third copy of the recognized synthetic BD PDF | After confirming the receipt opt-out in step 5, the PDF still reaches human review. The email log records a processed message with no receipt. |

3. Stop the automatic poller. With the owner's approval, temporarily remove
   only the test account's allowlist rule. Send the unlisted case and process it with **Admin → Email
   intake → Check for new mail**. Verify the negative result and restore the
   original sender rule after the check, including if the check fails.
   Send the recognized case and use the same button again. Verify its
   success message and wait for the worker to take the report to human review.
4. Verify automatic polling separately. Start `python -m app.email_poller --watch`
   from `backend/` and wait for an empty check. Send the automatic case afterward.
   Confirm a later cycle handles it without a button click, using the poller
   log and **Email log**. Stop the local watcher when finished. If using an
   Azure test deployment, use the scheduled Container Apps Job instead and
   record the execution that handled the message. Verify the local watcher
   and Azure schedule as separate environments.
5. In the sender's Gmail inbox, verify one receipt on the recognized and
   automatic messages' original threads and zero for the unlisted message.
   Check the attachment outcomes and open the protected report link. Open
   **Turn off receipt emails** and verify that opening it leaves receipts
   enabled. Confirm on the page, then verify **Allowed senders** shows **Off**
   with **Sender unsubscribed**. Send and process the after-opt-out case and
   verify the draft and absence of a receipt. Use the receipt body link for
   localhost HTTP and the recipient-reachable HTTPS link on a deployment.
6. Confirm the four test messages left the intake inbox. Run one more check
   on the empty inbox and confirm it creates no reports or receipts. Record
   the tested SHA, run ID, provider, poll trigger, and observed result for
   each case in the PR. Keep addresses, headers, message bodies and credentials
   out of the public PR. If a required check fails or cannot be run, record the
   failure or blocker and leave acceptance pending.
   Existing automated tests cover replay, concurrent polls, limits and
   isolated failure recovery. For changes to connection health or alerting,
   also verify that a controlled outage and recovery are reflected in Admin.

A Codex or Claude session with an authorized mail connection can send the
synthetic fixtures, run the local poll, and verify the receipts. Confirm the
test sender, recipient and permitted inbox contents with the owner before
sending or polling if they have not already approved them. If the session
lacks a mail connection, ask the owner to send the messages and verify the
receipts. Record which checks the owner completed.

## Local Gmail API preview

Select only the Gmail OAuth scope `https://www.googleapis.com/auth/gmail.modify` and grant offline access from the dedicated mailbox. Configure both `EMAIL_MAILBOX=gmail` and `EMAIL_SENDER=gmail`, keep `EMAIL_TRUSTED_AUTHSERV_ID=mx.google.com`, and inject `EMAIL_GMAIL_OAUTH` as secret JSON containing `client_id`, `client_secret`, `refresh_token` and `mailbox`. The authenticated profile must match `EMAIL_INTAKE_ADDRESS` before the adapter reads anything.

The Windows enrollment helper can store the credential encrypted for the current user outside the checkout. Before processing any mail, verify the OAuth profile and complete the local runtime readiness checks. Repeat the live Gmail checklist on the Gmail API transport. The acceptance result must record transport, consent audience, and check outcomes without printing credentials, addresses or message contents.

The Gmail API adapter moves a handled message to Trash after the intake transaction commits. The sender authentication rules still apply. If Google rejects the client, revokes access or returns insufficient scope, Admin shows that the mailbox needs reconnecting. A pending receipt keeps its Gmail thread ID so it can resume after reconnection.

Gmail replies use the original thread when the source has a usable Message-ID and subject. Receipts for missing or truncated subjects may arrive separately. Delivery remains at least once if the provider accepts a receipt but the connection drops before acknowledging it.

## Schedule a deployed instance

Follow the [Azure email intake guide](../../../deploy/azure/README.md#email-intake)
for OAuth enrollment, Key Vault, the scheduled job, receipt URLs, and rollback.
The local watcher and the Azure job both read the saved on/off state and the
1–60 minute interval from **Admin → Email intake → Edit schedule**. Manual
checks remain available while automatic polling is off.

Check the automatic, manual, and receipt statuses independently in Admin. The
poller logs `email_intake_check activity=automatic result=success` or a failure
code, and uses `activity=receipt` for receipt delivery. Verify an actual
receipt to exercise sending. Test Azure alert failures and recovery on the
dedicated test job.

Keep `EMAIL_INTAKE_ENABLED=false` on deployments that have not been
configured and tested. The current shared-password demo is for trusted
operators. Production rollout needs a production mailbox, role-based
access and a malware scan in addition to the structural PDF check.
