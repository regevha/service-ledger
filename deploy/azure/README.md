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
- The API app (`uvicorn app.main:app`, serving the built frontend and asking for the shared password) and the worker app (`python -m app.worker`), one replica each, always on (the worker polls)
- Secrets (database URL, API key, registry password) as Container Apps secrets; nothing is written to a file in the repo

### Worker as on-demand jobs (`WORKER_MODE=job`, optional, not yet run against real Azure)

By default the worker is an app that is always on and polls the job table. With `WORKER_MODE=job ./deploy/azure/deploy.sh <name>` there is no always-on worker; instead:

- `job-worker-<name>`: a manual job running `python -m app.worker --once`. The API starts it (Azure REST call with the API's own managed identity, `WORKER_TRIGGER=azure_job`, `AZURE_WORKER_JOB_ID`) each time a job is queued: after a classify, extract or translate request, and after a prompt approval. It works the queue, waits 30 seconds for more (a classify is usually followed by an extract), and exits.
- `job-sweep-<name>`: the same job on a schedule (every 15 minutes), the safety net when a start fails (for example the role below has not applied yet, or the Azure API is down). A run that finds nothing exits after the 30 seconds.
- Only one run works the queue at a time (a Postgres advisory lock); a second run waits up to 10 seconds, then leaves the queue to the first.
- The API's identity gets the Contributor role on the worker job only (not on the resource group). The person running `deploy.sh` needs the right to create role assignments on the subscription (Owner, or User Access Administrator). A new role can take a few minutes to apply.
- Billing is per second while a run is working, so a few uploads a day cost close to nothing for the worker. The API and the database still run all the time.
- `update.sh`, `set-secrets.sh`, `pause.sh`, `resume.sh` and `restore.sh` detect the mode by themselves. While paused, the scheduled job still fires every 15 minutes and fails against the stopped database; that is harmless. Look at runs with `az containerapp job execution list -g rg-<name> -n job-worker-<name> -o table`.
- Switching an existing deployment between the two modes is not supported: `destroy.sh` and deploy again.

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

Optional: `LOCATION` (default `westeurope`, a decision for the project owner), `IMAGE_TAG`, `INGRESS`, `BUILD_IMAGE`.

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

The apps run with `SEED_ON_STARTUP=false`, so starting the API (an update, a restart, `resume.sh`, a new replica, after `restore.sh`) never seeds. A demo template or instrument you delete in the app stays deleted, and an edit to one of the six seeded templates stays. (Without this setting the API seeds on every start: it re-inserts anything missing and overwrites the field lists of the six templates.)

Consequences to know:
- A change to the seeded templates in the code (a new field, new notes) does **not** reach an existing environment by itself. Make it in the Templates tab, with a migration, or by starting the seed job on purpose (below), which overwrites those six templates and re-creates deleted demo instruments and templates.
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
