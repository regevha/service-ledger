# Azure setup for a few testers

Scripts that create the Azure side of ServiceLedger. The plan and the reasons
behind each choice are in the project doc `claude/proposal-azure-deployment.md`.

**Status: written but never run against a real Azure subscription.** It was
dry-run with a stand-in `az` command to check the flow and the generated YAML,
and it needs a first real run with the project owner watching.

## What `deploy.sh` creates (one resource group, `rg-<name>`)

- PostgreSQL Flexible Server (Burstable B1ms, version 16), database `service_ledger`; reachable from Azure services only
- Storage account with an Azure Files share, mounted at `/data` in the API and the worker (`ATTACHMENT_STORAGE_DIR=/data/attachments`, so no code change)
- Container registry, Container Apps environment, log workspace
- A manual job that runs `alembic upgrade head`; the script starts it and waits for it to succeed before it creates the API and worker (after a new release, start it again by hand)
- A manual job that seeds the demo instruments and the six report templates (`python -m app.seed_instruments`, then `python -m app.seed_templates`); `deploy.sh` runs it once, after the migration, and never again
- The API app (`uvicorn app.main:app`, serving the built frontend and asking for the shared password) and the worker. By default (`WORKER_MODE=job`) the worker is two on-demand jobs that run only when there is work (below); with `WORKER_MODE=app` it is an app (`python -m app.worker`) that is always on and polls, which bills around the clock
- Secrets (database URL, API key, registry password) as Container Apps secrets; nothing is written to a file in the repo

### The worker: on-demand by default (`WORKER_MODE=job`), always-on as a fallback (`WORKER_MODE=app`)

Cost is the reason for the default: an always-on worker bills around the clock, an on-demand one only while it runs. `./deploy/azure/deploy.sh <name>` with no `WORKER_MODE` creates the on-demand worker. Regev reported on 2026-12-06 that an on-demand deployment works as expected; it has not been run against real Azure by the scripts' authors (see "What was not verified" below).

On demand (`WORKER_MODE=job`, the default): there is no always-on worker; instead:

- `job-worker-<name>`: a manual job running `python -m app.worker --once`. The API starts it (Azure REST call with the API's own managed identity, `WORKER_TRIGGER=azure_job`, `AZURE_WORKER_JOB_ID`) each time a job is queued: after a classify, extract or translate request, and after a prompt approval. It works the queue, waits 30 seconds for more (a classify is usually followed by an extract), and exits.
- `job-sweep-<name>`: the same job on a schedule (every 15 minutes), the safety net when a start fails (for example the role below has not applied yet, or the Azure API is down). A run that finds nothing exits after the 30 seconds.
- Only one run works the queue at a time (a Postgres advisory lock); a second run waits up to 10 seconds, then leaves the queue to the first.
- The API's identity gets the Contributor role on the worker job only (not on the resource group). The person running `deploy.sh` needs the right to create role assignments on the subscription (Owner, or User Access Administrator). A new role can take a few minutes to apply.
- Billing is per second while a run is working, so a few uploads a day cost close to nothing for the worker. The API and the database still run all the time.
- Email intake needs the separate scheduled poller job (below) to start the worker job: give it the worker trigger settings and an identity allowed to start `job-worker-<name>`. Two separate jobs, two containers, neither running when idle.
- `update.sh`, `set-secrets.sh`, `pause.sh`, `resume.sh` and `restore.sh` detect the mode by themselves. While paused, the scheduled job still fires every 15 minutes and fails against the stopped database; that is harmless. Look at runs with `az containerapp job execution list -g rg-<name> -n job-worker-<name> -o table`.

Always on (`WORKER_MODE=app ./deploy/azure/deploy.sh <name>`, the fallback): `worker-<name>` is an app with one replica that polls the job table. It starts every job at once (no cold start), and it bills continuously. `deploy.sh` prints a one-line note about that, and the Admin screen shows a red notice once the worker has been up for more than `ALWAYS_ON_WORKER_WARN_HOURS` (default 24, set on the API app; the worker records its start time in the shared `/data/worker-state/always-on.json`). The notice is a hint, not a guarantee: it needs the API and the worker up, a restart starts the count again, and nobody is looking at Admin at night. The Azure Monitor alert below is the safety net.

### Alert on an always-on worker (Azure Monitor)

Only for `WORKER_MODE=app`. This is an out-of-app safety net, and it is an **"an always-on worker exists" alert evaluated hourly, not a 24-hour timer**. The condition below looks at the app's replica count over a 24-hour window and fires when the minimum is above 0. A metric alert only aggregates the datapoints that exist in its window, so it may fire within about an hour of creation, even for a worker that has been up for minutes. After that it stays active while the worker runs and keeps replicas above zero. **Its exact firing and resolving behaviour (including what happens when the app is deleted or scaled to zero) is not verified on Azure.** The 24-hour signal is the Admin notice (`ALWAYS_ON_WORKER_WARN_HOURS`); the alert is what still reaches you when nobody opens Admin.

Who runs it: someone with Owner or Contributor on `rg-<name>`. The email address is passed at run time and is never stored in the repo (it is a public repo).

Either let `deploy.sh` do it (off unless the variable is set; it is ignored with a warning when `WORKER_MODE=job`, and the address is not printed): `WORKER_MODE=app ALERT_EMAIL=<address> ./deploy/azure/deploy.sh <name>`, or run the same commands for an existing environment:

```bash
NAME=<name>; RG=rg-$NAME; ALERT_EMAIL=<address>          # type the address here; do not commit it
az monitor action-group create -g "$RG" -n "ag-$NAME-worker" --short-name slworker \
  --action email worker-owner "$ALERT_EMAIL"
az monitor metrics alert create -g "$RG" -n "alert-$NAME-worker-always-on" \
  --description "The always-on worker app has replicas above zero. It bills continuously." \
  --scopes "$(az containerapp show -g "$RG" -n "worker-$NAME" --query id -o tsv)" \
  --condition "min Replicas > 0" --window-size 24h --evaluation-frequency 1h --severity 2 \
  --action "ag-$NAME-worker"
```

Test it on Azure before relying on it:

1. Confirm the metric exists: `az monitor metrics list-definitions --resource <worker app id> -o table` (Container Apps list `Replicas`). If the command above is refused, start here.
2. Use a short window to see it fire: `az monitor metrics alert update -g "$RG" -n "alert-$NAME-worker-always-on" --window-size 15m --evaluation-frequency 5m`, wait for the mail (a few minutes), then put back `--window-size 24h --evaluation-frequency 1h`.
3. Check what happens when the worker is stopped or deleted: does the alert resolve, and is a "resolved" mail sent?
4. To test the Admin notice instead, set `ALWAYS_ON_WORKER_WARN_HOURS=0.1` on the API app (`az containerapp update -g "$RG" -n "api-$NAME" --set-env-vars ALWAYS_ON_WORKER_WARN_HOURS=0.1`) and open Admin after 6 minutes; set it back afterwards.

If the metric alert behaves differently from the above, a Log Analytics scheduled-query alert on the Container Apps logs or system logs (the environment writes to `log-<name>`) is the alternative. Remove the alert with `az monitor metrics alert delete` and `az monitor action-group delete` when the environment moves to on-demand (`destroy.sh` removes them with the resource group).

Optional backstop: a Cost Management budget on `rg-<name>` (Cost Management, Budgets, scope the resource group, alert at 80% and 100%, recipients: the same address, entered in the portal). Cost data lags by many hours up to a day, so it protects the total bill, not the 24-hour case; it is not a replacement for the alert above.

### Moving an existing always-on environment to on-demand

An environment created with `WORKER_MODE=app` keeps working unchanged: `update.sh`, `pause.sh` and the rest detect the worker app. `deploy.sh` refuses to touch a running environment, so the move is manual. Two ways:

1. Safest, costs a short outage: `./deploy/azure/backup.sh <name>`, `./deploy/azure/destroy.sh <name>`, `./deploy/azure/deploy.sh <name>` (on-demand now), then `./deploy/azure/restore.sh <name> <backup folder>` (the folder `backup.sh` printed). Nothing to hand-edit; the cost is the downtime and a new API address if the ingress name changes.
2. In place (not run against Azure): (a) create `job-worker-<name>` and `job-sweep-<name>` with the same image, secrets, environment variables and `/data` mount as `worker-<name>`, as `write_job_yaml` in `deploy.sh` does (manual trigger with command `python -m app.worker --once`, and a schedule `*/15 * * * *`); (b) give the API app `WORKER_TRIGGER=azure_job` and `AZURE_WORKER_JOB_ID=<full resource id of job-worker-<name>>` (`az containerapp update ... --set-env-vars`); (c) turn on its system-assigned identity (`az containerapp identity assign --system-assigned`) and give it the Contributor role on that one job (`az role assignment create --assignee-object-id <principal id> --assignee-principal-type ServicePrincipal --role Contributor --scope <job id>`; allow a few minutes); (d) upload a test file, and look for a run in `az containerapp job execution list`; (e) only then delete the worker app: `az containerapp delete -g rg-<name> -n worker-<name> --yes`; (f) delete the always-on alert and action group if you created them; (g) if email intake is on, give the poller job the same `WORKER_TRIGGER` and `AZURE_WORKER_JOB_ID` settings and an identity allowed to start the job. Until (e) both workers exist and both would take jobs; that is safe (a job is claimed by one), but costs money.

### What was not verified (worker mode, alert, migration)

Nothing in this section was run against Azure by its author: that the Monitor alert is created and emails, that the `Replicas` metric behaves as assumed, the in-place migration steps, and the poller starting the on-demand worker. Regev's own on-demand deploy (2026-12-06) is the only real run.

## Email intake

The Gmail API deployment uses a dedicated mailbox, an Azure Key Vault secret,
and a scheduled Container Apps Job. Provision the intake job and its secret
references separately from `deploy.sh` and maintain its image alongside the
API image on each release.

### Authorize the mailbox for Azure

1. In the approved Google Cloud project, enable Gmail API and create a **Web
   application** OAuth client with the authorized redirect URI
   `http://localhost:8765/oauth2/callback`. Use an OAuth audience eligible for
   the intended deployment. Personal mode is for the sole use of the account
   that created the project. The External Testing audience expires its Gmail
   grant after seven days. [Google OAuth audience options](https://support.google.com/cloud/answer/15549945)
2. Download the OAuth client JSON to a trusted, browser-capable workstation and
   keep it outside the checkout. Sign the Azure CLI into the intended tenant
   and subscription. The operator needs permission to set secrets in the
   target vault, and the workstation must be able to reach its data endpoint.
3. From the repo root on that workstation, run the enrollment helper. In the
   browser, grant access as the dedicated mailbox. The callback is local to
   the workstation. Azure only uses the resulting refresh credential.

   ```text
   az login
   az account set --subscription <subscription>
   python deploy/azure/enroll_gmail_oauth.py --client-json <path-to-client-json> --mailbox <dedicated-address> --vault <vault-name>
   ```

   The [enrollment helper](enroll_gmail_oauth.py) requests offline access with
   `gmail.modify`, checks the authorized mailbox, and writes a new version of
   `serviceledger-gmail-oauth` directly to Key Vault. The value contains
   `client_id`, `client_secret`, `refresh_token`, and `mailbox`. Use fresh
   enrollment for a cutover or credential renewal.

### Configure the API and polling job

1. Pause polling in any other environment that uses this mailbox. For an
   existing Azure intake environment, turn off automatic polling in **Admin →
   Email intake → Edit schedule** and allow any in-flight check to finish.
2. Deploy the Gmail API release and wait for `alembic upgrade head` to succeed.
   The repository's `update.sh` runs the migration before updating the API and
   report worker.
3. Give the API and intake job managed identities with access to read the
   Key Vault secret. Use the **Key Vault Secrets User** role for RBAC vaults.
   Add a Key Vault-backed secret on each resource and inject its reference as
   `EMAIL_GMAIL_OAUTH`. Record the secret version and app/job configuration for
   rotation and rollback. [Container Apps Key Vault references](https://learn.microsoft.com/en-us/azure/container-apps/manage-secrets)
4. Set the same values on the API and the intake job. Use the dedicated mailbox
   address from enrollment.

   ```text
   EMAIL_INTAKE_ENABLED=true
   EMAIL_MAILBOX=gmail
   EMAIL_SENDER=gmail
   EMAIL_INTAKE_ADDRESS=<dedicated-address>
   EMAIL_TRUSTED_AUTHSERV_ID=mx.google.com
   EMAIL_GMAIL_OAUTH=<Container Apps secret reference>
   ```

   For report links, set `EMAIL_REPORT_BASE_URL` to a protected HTTPS URL the
   recipients can reach. For receipt opt-out, set `EMAIL_UNSUBSCRIBE_BASE_URL`
   to the recipient-reachable HTTPS origin that routes `GET /email-unsubscribe`
   and `POST /email-unsubscribe` to the API. Set both values on the API and job
   and keep the report and Admin routes behind the usual access controls.
5. Create or update a scheduled job in the same Container Apps environment,
   using the API release image and `python -m app.email_poller --scheduled`
   with the UTC cron expression `* * * * *`. The job uses the API's database
   and attachment mount (`ATTACHMENT_STORAGE_DIR=/data/attachments` in the
   standard deployment). If reports use an on-demand worker, give the poller
   the worker trigger settings and an identity authorized to start that job.
   Each execution consults the interval and on/off setting in Admin.
   [Azure Container Apps Jobs](https://learn.microsoft.com/en-us/azure/container-apps/jobs)

### Verify and roll back

Run the [live Gmail acceptance](../../docs/features/email-intake/DEMO.md#live-gmail-acceptance-check)
with a dedicated test inbox. First verify **Check for new mail** in Admin, then
enable automatic polling and check a separate scheduled execution. Verify a
receipt in the sender's original thread, its report link, and opt-out from a
recipient's device. Configure Azure Monitor for repeated `activity=automatic`
failures, missing automatic successes while polling is enabled, and persistent
`activity=receipt` failures. Record the tested revision and job execution.

For rollback, turn automatic polling off and let any in-flight check finish.
Restore the previous API revision and intake-job configuration and their secret
references, then verify the restored mailbox with a manual check before
re-enabling polling. The OAuth rollout still needs live acceptance on Azure.

## What it does not do

1. **Build or test the image on the official base.** `backend/Dockerfile` was tested on a stand-in base only. Run the script with `BUILD_IMAGE=1` (it builds the frontend with `npm`, then the image in the registry), or build and push it yourself. Still unchecked: that the container user (id 10001) can write to the mounted Azure Files share.
2. **Accounts.** The app has one shared password (HTTP Basic, any user name): it keeps strangers out, it does not say who did what, and changing it locks everyone out at once. The script generates a password if you do not pass `SHARED_PASSWORD` (12 characters at least) and prints it once. Ingress stays **internal** unless you pass `INGRESS=external`, which asks for confirmation.
3. **Rate limiting.** There is none; the password length is the protection against guessing. Wrong attempts are logged.

## Decision: internal ingress now, external only after a rate limit

The app is deployed with **internal** ingress (the default), so it is reachable only from inside the virtual network. That is deliberate and stays so until all of these are true:

- Failed password attempts are rate limited (per client address, with a lockout that grows), in the app or at the edge. Today there is none (point 3 above).
- Someone has checked that the daily job cap (`DAILY_JOB_CAP`, default 60) and the per-document failure limit are set to values you accept, because a leaked shared password would otherwise let a stranger spend the Claude budget up to that cap.
- Per-user sign-in (the separate Phase 4 of the remediation plan) is either done, or you have accepted in writing that one shared password is the only gate.

`deploy.sh` still asks for confirmation when you pass `INGRESS=external`; that prompt is a reminder of this list, not a substitute for it.

The image has a Docker `HEALTHCHECK` on `/health` (it passes at once for the worker command); Container Apps ignores it, so the apps' own probes are unchanged.

Settings that matter for a deployment: `FRONTEND_DIST_DIR` (set by the image; it also closes cross-origin access, and `CORS_ALLOWED_ORIGINS` adds exceptions), `USE_LIVE_CLAUDE` (the API and worker log a warning at startup when it is off), `DAILY_JOB_CAP`, `MAX_FAILED_ATTEMPTS_PER_ATTACHMENT`.

## Use

```
az login
./deploy/azure/deploy.sh sl-test            # from the repository root
ANTHROPIC_API_KEY=... ./deploy/azure/deploy.sh sl-test   # live Claude (environment variable only)
./deploy/azure/destroy.sh sl-test           # stop paying; deletes the database and attachments
```

Optional: `LOCATION` (default `westeurope`, a decision for the project owner), `IMAGE_TAG`, `INGRESS`, `BUILD_IMAGE`, `WORKER_MODE` (`job`, the default, or `app`, always on and billed continuously; see above), `ALERT_EMAIL` (with `WORKER_MODE=app`: create the always-on-worker alert).

**If a first run stops half way** (a build error, a timeout), fix the cause and run the same command again. It keeps what already exists (environment, storage and share, Postgres server and database, registry), sets a new database admin password (the earlier one was never stored), replaces the migration job and carries on. It refuses once `api-<name>` or `worker-<name>` exists: a running environment is changed only through `update.sh`, `set-secrets.sh` or `restore.sh`. If the API app was created but the worker was not, run `destroy.sh` and start again.

Not covered by the base deployment script: custom domain, automatic backups of the file share (use `backup.sh` below), and provisioning the email intake job and its Key Vault references.

## Changing the API key or the shared password

```
./deploy/azure/set-secrets.sh sl-test key        # new Anthropic key; turns live Claude on (API and worker)
./deploy/azure/set-secrets.sh sl-test key-off    # back to stub mode, no model calls
./deploy/azure/set-secrets.sh sl-test password   # new shared password (API); empty answer = generate one
```

The value comes from `ANTHROPIC_API_KEY` / `SHARED_PASSWORD` if set, otherwise you type it (hidden). Nothing is written to a file or printed back, except a generated password, shown once. Each change creates a new revision, so the old value stops working a few seconds later. The password must be at least 12 characters. Not yet run against real Azure.

## Seeding: once, at the first deploy

The apps run with `SEED_ON_STARTUP=false`, so starting the API (an update, a restart, `resume.sh`, a new replica, after `restore.sh`) never seeds. A demo template or instrument you delete in the app stays deleted, and an edit to one of the six seeded templates stays. (Without this setting the API seeds on every start: it re-inserts anything missing. Seeding never overwrites or deletes a template.)

Consequences to know:
- A change to the seeded templates in the code (a new field, new notes) does **not** reach an existing environment by itself. Seeding is insert-only, so only a new database gets it. In an existing environment make the change in the Templates tab, with a template export and import, or with a migration. Starting the seed job on purpose (below) only adds back what is missing: demo instruments, templates and field alias groups.
- If you delete the generic "any model" template of a report type, a model without a template of its own reaches a dead end at intake; nothing re-creates it.

To seed again on purpose: `az containerapp job start -g rg-<name> -n job-seed-<name>` (`update.sh` keeps that job on the current image). Environments created before this change have no such job; `update.sh` still sets `SEED_ON_STARTUP=false` on their apps.

Local development, WSL and the tests keep the default (`SEED_ON_STARTUP=true`).

## Updating a running environment

After a code change (merged or on your branch), roll it out without recreating anything:

```
./deploy/azure/update.sh sl-test
```

It builds the frontend and a new image (tagged with the commit and the time), runs the migration with that image and waits for it, then points the API and the worker at the new image (and sets `SEED_ON_STARTUP=false` on them; nothing is seeded). The database, attachments, password and API key are untouched. If the migration fails, the apps keep running the old image. To go back, check out the earlier commit and run it again. Not yet run against real Azure.

## Pausing between test rounds

```
./deploy/azure/pause.sh sl-test              # stops the API, the worker, and the database
./deploy/azure/pause.sh sl-test --keep-db    # apps only; the database keeps running
./deploy/azure/resume.sh sl-test             # database first (if stopped) and waits for it, then the apps
```

Nothing is deleted. The apps are stopped with the Container Apps stop operation (the same one `restore.sh` uses, in `_apps.sh`), so while paused the address answers nothing: a stopped app does not wake on a request. Jobs the worker was running are recovered when it starts again. Stopping the database does not touch its data; Azure starts a stopped database again by itself after 7 days, so a long pause may need `pause.sh` run again. Still charged regardless: the database's storage, the file share, the registry and the log workspace. Run against real Azure so far: `pause.sh` for the apps (confirmed with a 404 on the app's address); not yet the database stop, or `resume.sh`.

## Backing up and restoring

```
./deploy/azure/backup.sh sl-test                         # -> backups/sl-test-<UTC time>/
./deploy/azure/restore.sh sl-test backups/sl-test-20261025-203000Z
BACKUP_FIRST=1 ./deploy/azure/update.sh sl-test          # backup, then release
```

`backup.sh` writes a folder with `database.dump` (the whole database), `attachments/` (every scanned file from the share), `MANIFEST.txt` (migration version and row counts) and `SHA256SUMS`. Keep the folder together: the database stores only the paths of the scans. The database allows Azure services only, so the script opens it to this machine's address for the length of the run and closes it again. It needs the Azure CLI, `pg_dump`/`pg_restore`/`psql` version 16 or newer, and `curl`. `NO_FILES=1` skips the scans.

`restore.sh` checks the checksums, shows the manifest, asks you to type the environment name, takes a safety backup of the current state (`backups/<name>-before-restore-...`), stops the API and worker, replaces the database in one transaction (a failure leaves it as it was), copies the scans back, and starts the apps again. Anything saved after the backup is lost. If the backup is older than the deployed code, run `update.sh` afterwards so the migration brings the schema up to date.

The dump is **not encrypted** and holds real lab data; `backups/` is ignored by git, but store the folder somewhere private. Azure also keeps its own automatic database backups (7 days by default; raise with `az postgres flexible-server update --backup-retention 35`). Not yet run against real Azure; the dump and restore commands were tried against a local PostgreSQL.

Before releasing migration 0016 (relative attachment paths), follow the restore test and rollout steps in [`RUNBOOK-0016.md`](RUNBOOK-0016.md).
