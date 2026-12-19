# ServiceLedger on Azure

These scripts create and run a ServiceLedger environment on Azure Container Apps for a small group of testers. Azure is the only deployment; the move to GCP is on hold. The reasons behind each choice are in the project doc `claude/proposal-azure-deployment.md`.

Run every script from the repository root, after `az login`. Each takes the environment name you chose at the first deploy (3 to 14 characters: lowercase letters, digits, hyphens, starting with a letter), for example `sl-test`. Everything it creates lives in the resource group `rg-<name>`.

## Status (2026-12-09)

| Script | Run on real Azure |
| --- | --- |
| `deploy.sh` | Yes, including the rerun after a half-finished first run. The on-demand worker (`WORKER_MODE=job`, now the default) was deployed on 2026-12-01 and reported working on 2026-12-06; its checks are still open (project doc `checklist-on-demand-worker-azure-verification.md`). |
| `update.sh` | Yes, in the always-on worker mode (`WORKER_MODE=app`). Not confirmed in `WORKER_MODE=job`. |
| `backup.sh`, `restore.sh` | Yes, including restore's stop and start of the apps. The database was restored from a backup again on 2026-12-01. |
| `pause.sh`, `resume.sh` | Yes, for the apps and the database. |
| `set-secrets.sh` | Not confirmed. |
| `setup-email-intake.sh` | No. Checked only against a stand-in for the Azure CLI (2026-12-13). |
| `destroy.sh` | Not confirmed. |

Not tried: running `deploy.sh` against an environment that is already complete (it should refuse and change nothing), and `resume.sh` after `destroy.sh` (it should fail with a clear message).

## Before a release that contains migration 0016

Migration `0016_relative_attachment_paths` needs `ATTACHMENT_STORAGE_DIR` and the `/data` mount to find the stored files. The migration job used to have only `DATABASE_URL`, so in it 0016 most likely did nothing, reported success and marked itself as done. SL-125 fixed this: `deploy.sh` now creates the migration job with the same storage settings as the worker, and `update.sh` sends them to an existing job before it starts it. That fix has not run on real Azure yet.

Release only from a checkout that contains SL-125, and follow [`RUNBOOK-0016.md`](RUNBOOK-0016.md) (restore test first, then the rollout). If an environment was already updated past 0016 with the old job, check its `attachments.file_path` values: absolute paths starting with `/data/attachments/` mean 0016 did nothing there.

## What `deploy.sh` creates

| Resource | Name | Size and settings |
| --- | --- | --- |
| PostgreSQL Flexible Server 16 | `pg-<name>-<subscription>` | Burstable B1ms, 32 GB, database `service_ledger`, reachable from Azure services only |
| Storage account and Azure Files share | `<name><subscription>`, share `attachments` | Standard LRS; mounted at `/data` in the API, the worker and the migration job; scans under `/data/attachments` |
| Container registry | `<name><subscription>` | Basic |
| Container Apps environment and log workspace | `cae-<name>`, `log-<name>` | |
| API app | `api-<name>` | 0.5 CPU, 1 GiB, exactly 1 replica; serves the built page and asks for the shared password |
| Worker | two jobs (default), or the app `worker-<name>` | See "Worker modes" |
| Migration job | `job-migrate-<name>` | Manual; runs `alembic upgrade head` with the storage settings and `/data` mount; `deploy.sh` and `update.sh` start it and wait; `migrate.sh <name>` starts it by hand and prints the `alembic upgrade head` output (`migrate.sh <name> --last` shows the latest run's log without starting one) |
| Seed job | `job-seed-<name>` | Manual; seeds the demo instruments and the six templates; `deploy.sh` runs it once |

In names, `<name>` drops its hyphens where Azure allows none, and `<subscription>` is the first 6 characters of the subscription id.

Secrets (database URL, Anthropic key, shared password, registry password) are Container Apps secrets. Nothing is written to a file in the repository.

One image (`backend/Dockerfile`) holds the API, the worker and the built frontend. The page and the API share one address and one password prompt.

## Worker modes

| | `WORKER_MODE=job` (default) | `WORKER_MODE=app` (fallback) |
| --- | --- | --- |
| What runs | Job `job-worker-<name>` (`python -m app.worker --once`), plus `job-sweep-<name>` every 15 minutes | App `worker-<name>`, always on, polls the job table |
| How work starts | The API starts `job-worker-<name>` through the Azure API each time it queues a job; the sweep catches any start that failed | The worker finds it within a second |
| When it stops | 30 seconds after the last job | Never |
| Cost | Billed per second while a run works | Billed all the time |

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

## First deploy

```
./deploy/azure/deploy.sh sl-test                                  # stub mode, internal address, on-demand worker
BUILD_IMAGE=1 ./deploy/azure/deploy.sh sl-test                    # also build the frontend and the image
WORKER_MODE=app BUILD_IMAGE=1 ./deploy/azure/deploy.sh sl-test    # always-on worker (fallback; bills continuously)
ANTHROPIC_API_KEY=... ./deploy/azure/deploy.sh sl-test            # live Claude
```

| Variable | Default | Meaning |
| --- | --- | --- |
| `LOCATION` | `westeurope` | Azure region |
| `BUILD_IMAGE` | off | `1` builds the frontend with npm and the image in the registry. Without it, push `service-ledger:<IMAGE_TAG>` yourself first. |
| `IMAGE_TAG` | `latest` | Image tag to deploy |
| `WORKER_MODE` | `job` | `job` (on-demand, the default) or `app` (always on, billed continuously) |
| `ALERT_EMAIL` | none | With `WORKER_MODE=app` only: also create the always-on-worker alert (see above). Ignored with a warning in job mode. |
| `ANTHROPIC_API_KEY` | none | Turns live Claude on. Environment variable only, never a file. |
| `SHARED_PASSWORD` | generated | At least 12 characters. A generated one is printed once at the end. |
| `INGRESS` | `internal` | `external` gives a public address; the script asks you to type `open` first |
| `SKIP_SEED` | `0` | `1` creates the seed job but does not run it (no demo instruments or templates), for an environment that gets a backup with `restore.sh` next (the restore replaces the whole database anyway). |

Needs: the Azure CLI with the `containerapp` extension, `openssl`, and `npm` when `BUILD_IMAGE=1`.

**If the first run stops half way** (a build error, a timeout, "name already taken" for the database), fix the cause and run the same command again. It keeps what exists, sets a new database password, recreates the migration and seed jobs, and carries on. It refuses once `api-<name>` or a worker (`worker-<name>`, or the worker job) exists; from then on, change the environment only with the scripts below. If the API app exists but the worker does not, run `destroy.sh` and start again.

## Day to day

### Release new code

```
./deploy/azure/update.sh sl-test
BACKUP_FIRST=1 ./deploy/azure/update.sh sl-test     # back up first; do this for any migration that rewrites data
```

Run it on the commit you want to release. It builds the frontend and a new image tagged `<git hash>-<UTC time>`, runs the migration job with that image and waits for it, then moves the API and the worker to the new image. If the migration fails, the apps keep the old image. To go back, check out the earlier commit and run it again. Data, the password and the key are untouched.

### Change the API key or the password

```
./deploy/azure/set-secrets.sh sl-test key        # new Anthropic key; live Claude on (API and worker)
./deploy/azure/set-secrets.sh sl-test key-off    # remove the key; stub mode
./deploy/azure/set-secrets.sh sl-test password   # new shared password; an empty answer generates one
```

The value comes from `ANTHROPIC_API_KEY` or `SHARED_PASSWORD` when set; otherwise you type it, hidden. The Azure CLI receives it as a command argument, so run this only on a machine you trust. Each change makes a new revision; the old value stops working a few seconds later.

### Pause between test rounds

```
./deploy/azure/pause.sh sl-test              # apps and database
./deploy/azure/pause.sh sl-test --keep-db    # apps only
./deploy/azure/resume.sh sl-test             # database first, then the apps
```

Nothing is deleted. While paused the address answers nothing. Jobs that were running are recovered when the worker starts again. Azure starts a stopped database by itself after 7 days, so a long pause needs `pause.sh` again. Still charged while paused: database storage, the file share, the registry and the log workspace. In job mode the sweep still fires every 15 minutes and fails against the stopped database; that is harmless. With email intake set up, `pause.sh` holds the poller's schedule (with or without `--keep-db`) and `resume.sh` puts it back once the apps run.

### Back up and restore

```
./deploy/azure/backup.sh sl-test                              # -> backups/sl-test-<UTC time>/
./deploy/azure/restore.sh sl-test backups/sl-test-20261025-203000Z
```

A backup folder holds `database.dump`, `attachments/` (every scan, and every report photo with its thumbnail in each report's `photos/` folder), `MANIFEST.txt` (migration version, row counts) and `SHA256SUMS`. Keep the folder together: the database holds only the paths of the scans. `NO_FILES=1` skips the scans and photos.

`restore.sh` checks the checksums, shows the manifest and asks you to type the environment name. It then takes a safety backup, stops the apps, replaces the database in one transaction (it drops and recreates the schema first, so a database newer than the backup is fine; a failure leaves it as it was), copies the scans and photos back and starts the apps. With email intake set up, the poller's schedule is held for the restore and put back at the end, also when it fails; if `pause.sh` had held it, it stays held. Files on the share that are not in the backup are left in place. Anything saved after the backup is lost. If the backup is older than the deployed code, run `update.sh` afterwards to migrate it.

Both need `pg_dump`, `pg_restore` and `psql` version 16 or newer, and `curl`. The database allows Azure services only, so each script opens it to this machine's address for the run and closes it again; set `MY_IP` if the address cannot be looked up.

The dump is **not encrypted** and holds real lab data. `backups/` is ignored by git; keep the folders somewhere private. Azure also keeps its own database backups for 7 days (raise with `az postgres flexible-server update --backup-retention 35`).

A photo removed in the app, or deleted with its report, stays in every older backup folder until that folder is deleted. Delete old backup folders you no longer need.

### Turn report photos off

Photos are on by default. To turn them off for one environment, set `REPORT_PHOTOS_ENABLED=false` on the API app:

```bash
az containerapp update -g rg-sl-test -n api-sl-test --set-env-vars REPORT_PHOTOS_ENABLED=false
```

The app then hides "Add photos", every photo strip and every photo count, and photo links answer "not found". Stored photos stay on the share untouched, and deleting a report still deletes its photos. Set it back to `true` the same way to show them again. `update.sh` keeps the setting.

### Photo size limit per report

Each report holds at most 10 photos and at most 10 MB of stored photos in total (thumbnails not counted), whichever comes first. A photo that would go over the total is refused with a message that says so. To change the total for one environment, set `REPORT_PHOTOS_MAX_TOTAL_BYTES` (in bytes; the default 10485760 is 10 MB) on the API app:

```bash
az containerapp update -g rg-sl-test -n api-sl-test --set-env-vars REPORT_PHOTOS_MAX_TOTAL_BYTES=20971520
```

Photos already stored stay as they are; the limit applies to the next photo added. `update.sh` keeps the setting.

### Delete the environment

```
./deploy/azure/destroy.sh sl-test    # asks you to type the name; deletes the database and every scan
```

## Seeding happens once

The apps run with `SEED_ON_STARTUP=false`, so an update, restart, resume or restore never seeds. A demo template or instrument you delete stays deleted, and edits to the six seeded templates stay. (Without this setting the API seeds on every start, and seeding only inserts what is missing; it never overwrites or deletes a template.)

- A change to the seeded templates in the code does **not** reach a running environment. Seeding is insert-only, so only a new database gets it. In a running environment make the change in the Templates tab, with a template export and import, or with a migration. Starting the seed job on purpose (`az containerapp job start -g rg-<name> -n job-seed-<name>`) only adds back what is missing: demo instruments, templates and field alias groups. Do not start it on a database that already holds real instruments: the demo fleet uses invented serials, so it would add five extra units next to yours, and two units of one model stop a document being assigned by model alone.
- If you delete the generic "any model" template of a report type, a model with no template of its own reaches a dead end at intake. Nothing re-creates it.

Local development, WSL and the tests keep `SEED_ON_STARTUP=true`.

## Check a deployment

```
SMOKE_PASSWORD=... deploy/smoke.sh https://<address>                # health, password, page, file round trip
SMOKE_STUB=1 SMOKE_PASSWORD=... deploy/smoke.sh https://<address>   # stub mode: also a full upload and finalize
az containerapp logs show -g rg-<name> -n api-<name> --follow
az containerapp job execution list -g rg-<name> -n job-worker-<name> -o table    # job mode
```

`/health` says the process is up; `/health/ready` also checks the database and the file share. Both skip the password. The API and the worker log a warning at startup when live Claude is off.

## Email intake

Gmail API intake uses a dedicated mailbox and a separate scheduled Container Apps Job.
`deploy.sh` does not create the email poller. The documented native-secrets route
below does not use Key Vault. An existing Key Vault deployment can keep using the
legacy route. `update.sh` keeps the poller on the API's image.

### Gmail API with native Container Apps secrets (no Key Vault)

Start with a deployed, disposable ServiceLedger Azure environment, a dedicated test
mailbox and an approved Google Cloud project. Verify that the API revision and database
migration are healthy. Pause other deployments using the same mailbox, and let any
in-flight checks finish. This path stages `sl-gmail-oauth` separately on the API and
email poller; it does not create or access Key Vault.

#### 1. Get the checked files

From the [ServiceLedger repository](https://github.com/regevha/service-ledger), select
the **reviewed commit that includes SL-215**. Under `deploy/azure/`, use **Download raw
file** to save `enroll_gmail_container_apps.py` and `enroll_gmail_oauth.py` to the
same local folder, plus `setup-email-intake.sh` for the Bash stages. If a checked
ZIP for that version is available from the project, verify its provided SHA-256
and extract it instead. Do not use an older helper, run the legacy Python entry
point, or pipe a download into a shell. A Git checkout is not necessary. Never
include a client JSON, secret-bearing config, or live transcript in the bundle.

#### 2. Run the read-only Windows preflight

From PowerShell in the local helper folder, use Python 3.11+ and a signed-in Azure
CLI. If `py` is unavailable but `python` is on PATH, replace `py -3` with
`python`. Use `az login` if signed out.

```powershell
az account show --query "{subscription:name,id:id,tenant:tenantId}" -o table
py -3 .\enroll_gmail_container_apps.py
```

From the repo root, use `py -3 .\deploy\azure\enroll_gmail_container_apps.py`.
The helper uses the active subscription without changing it; if multiple
deployments match, pick the numbered target. For example, `Found one standard
ServiceLedger target: sl-test` means the bare environment is `sl-test`, not
`api-sl-test` or `rg-sl-test`. Use that value as `SL_ENV` below. Optional
`--environment NAME` and `--subscription GUID` pin one invocation.
**No mailbox chosen** is expected on a fresh API. Preflight needs no Gmail
credentials and does not open consent, read client JSON, or mutate Azure.

**Could not verify the poller / HTTP 404** means the exact `job-email-<environment>`
in `rg-<environment>` was not found or visible in the selected subscription.
Check the inventory and the exact name before creating anything. If you used
`--subscription` in the helper, use the same override in both inventory calls.

```powershell
$SlEnv = Read-Host "Environment name from the preflight"
az containerapp job list --query "[?starts_with(name, 'job-email-')].{Name:name,Group:resourceGroup,Trigger:properties.configuration.triggerType}" -o table
az containerapp job show -g "rg-$SlEnv" -n "job-email-$SlEnv" --query "{Name:name,Trigger:properties.configuration.triggerType}" -o json
```

A blank list alone is not proof if the account lacks visibility. For **403** or
missing permissions, ask the Azure operator to confirm read access. For **401**,
check Azure sign-in. Resolve alternate naming with the operator; don't create a
second poller. If the expected job exists and preflight passes, skip preparation.

#### 3. Prepare only the missing poller

On Windows without a suitable Bash shell, open [Azure Cloud Shell](https://shell.azure.com)
in the authorized account, choose **Bash**, and in **Manage files → Upload** upload
**only** the extracted `setup-email-intake.sh`, from your own computer. Run it from
Cloud Shell's home folder. Do **not** upload the OAuth JSON, `.env` or credentials.
[Microsoft's Cloud Shell Bash and upload guide](https://learn.microsoft.com/en-us/azure/cloud-shell/use-the-shell-window)
covers the UI. If first use would require provisioning new storage and you don't
want that, choose a no-storage session if offered, or use WSL. In WSL, use the
**Linux** Azure CLI installed and signed in to the same subscription; Windows
sign-in isn't automatically shared. Run Bash from the folder holding the script.

```bash
az account show --query '{subscription:name,id:id,tenant:tenantId}' -o table
read -r -p 'Bare ServiceLedger environment from Windows preflight: ' SL_ENV
az containerapp show -g "rg-$SL_ENV" -n "api-$SL_ENV" --query "{Name:name,EmailIntake:properties.template.containers[0].env[?name=='EMAIL_INTAKE_ENABLED'].value | [0]}" -o json
az containerapp job show -g "rg-$SL_ENV" -n "job-email-$SL_ENV" --query '{Name:name,Trigger:properties.configuration.triggerType}' -o json
```

Match the Windows subscription and tenant. Verify the intended API is healthy
and intake is off (an unset flag on a known fresh deployment defaults off).
Stop for an enabled API, wrong context, or permission error. For a migration,
turn the existing intake off with the documented `off` stage, let in-flight
checks finish, then recheck. Once the expected job is confirmed missing:

```bash
read -r -p 'Dedicated Gmail address: ' EMAIL_INTAKE_ADDRESS
export EMAIL_INTAKE_ADDRESS
bash ./setup-email-intake.sh "$SL_ENV" prepare-native
```

**Never omit `prepare-native`:** the no-action default is the legacy Key Vault
`apply`. The bootstrap creates a disabled scheduled job using the existing API's
image, Azure environment, database, registry and Azure Files mount; it needs Azure
read access to deployment settings/credentials and permission to create the job.
Do not use `bash -x` or debug tracing: the script uses a protected temporary
configuration for existing deployment credentials and removes it on exit.

A Container Apps extension warning alone is not a deployment failure. Check for a
successful exit and that the script reports the expected job created or already
exists. Rerunning `prepare-native` with that job present leaves the Azure
resources unchanged; it may still check or update the local CLI extension.
Use the Windows plan for a strictly read-only recheck. The disabled job can wake
on cron and exit **without mailbox access**; this is not successful mail polling.

#### 4. Configure Google and download the client JSON

1. In the [Google Cloud Console](https://console.cloud.google.com/), use the project
   picker to select the approved project. Go to **APIs & Services → Library**,
   search for **Gmail API**, and click **Enable** if needed.
2. Open **Google Auth Platform → Branding**. If it is not set up yet, click **Get
   started**; set the app name and support email, advance to **Audience**, select
   the user type, enter the developer contact email, and finish. For an existing
   app, review **Branding** and **Audience** instead. Use **Internal** only for an
   eligible Google Workspace organization and mailbox; otherwise use the approved
   **External** setup. For **External → Testing**, use **Audience → Test users →
   Add users** and add the exact dedicated mailbox. Testing refresh tokens with
   this Gmail scope generally expire after seven days; don't treat Testing as a
   production configuration. See [Google's consent instructions](https://developers.google.com/workspace/guides/configure-oauth-consent)
   and [token expiration rules](https://developers.google.com/identity/protocols/oauth2#expiration).
3. In **Data Access → Add or remove scopes**, add only
   `https://www.googleapis.com/auth/gmail.modify` for this integration and save.
   Intake uses it to read mail, send receipts, and move processed messages to Trash.
4. In **Clients → Create client**, select **Web application** (not Desktop or
   service account) and name it for this environment. Leave **Authorized
   JavaScript origins** empty. Under **Authorized redirect URIs → Add URI** enter
   exactly `http://localhost:8765/oauth2/callback`. It is the local Python
   callback: no Azure hostname, alternative host/port, or trailing slash.
5. Click **Create** and **Download JSON** immediately from the creation dialog.
   Google may not let you view or download the client secret again. If lost, follow
   the approved recovery/rotation process. Keep the original file in a private
   folder **outside the repo, ZIP (and extracted folder), and Cloud Shell**. Never
   paste the JSON, any secret/token or the callback URL into chat, screenshots,
   commands or logs. Pass only the local pathname. The authorization browser and
   Python process must be on the same trusted Windows computer. See [Google's client setup](https://developers.google.com/workspace/guides/create-credentials#web)
   and [client secret download guidance](https://support.google.com/cloud/answer/15549257).

#### 5. Stage the credential with intake still off

Back in the Windows helper folder, rerun the plan; it should now verify the API
and disabled job. Then replace the example path with the actual external JSON file.
Keep the quotes, especially when the path includes spaces.

```powershell
py -3 .\enroll_gmail_container_apps.py
py -3 .\enroll_gmail_container_apps.py --apply --client-json "$HOME\Downloads\client_secret_xxx.json"
```

Repeat any explicit environment/subscription overrides from the plan. Enter or
verify the same mailbox used in Bash, confirm the printed tenant, subscription,
API and poller, and type the **bare environment name** to continue. Authorize the
same mailbox in the browser. The helper verifies that profile before writing
the native secret to both resources. Check for **Mailbox verified** and **Intake
remains off**. On consent or verification failure, or an uncertain Azure result,
leave intake off and check both targets. Do not make concurrent changes to either
secret list or print secrets to troubleshoot.

After verifying successful staging, you can delete the downloaded client JSON
from this computer if no longer needed and any approved secure backup is in
place. Deleting the local download does not revoke the Google OAuth client or
client secret, or remove Azure's native `sl-gmail-oauth` secrets. **Do not**
delete or revoke those Google or Azure credentials as part of local cleanup;
the deployed intake needs them. Use the approved rotation process if they need
to be replaced. Do not upload the JSON to Azure Cloud Shell.


#### 6. Enable only the API and complete the manual check

Return to the verified Bash session. If Cloud Shell reset or a variable is blank,
check the account and re-enter the same values. These checks do not print the
mailbox address:

```bash
printf 'SL_ENV=%s\n' "${SL_ENV:-<unset>}"
if [[ -n "${EMAIL_INTAKE_ADDRESS:-}" ]]; then
  printf 'EMAIL_INTAKE_ADDRESS=set\n'
else
  printf 'EMAIL_INTAKE_ADDRESS=unset\n'
fi
az account show --query '{subscription:name,id:id,tenant:tenantId}' -o table
```

```bash
read -r -p 'Bare ServiceLedger environment from Windows preflight: ' SL_ENV
read -r -p 'Dedicated Gmail address: ' EMAIL_INTAKE_ADDRESS
export EMAIL_INTAKE_ADDRESS
```

If the deployment needs new report/unsubscribe links, configure approved
recipient-reachable HTTPS URLs via the supported variables or local config;
leaving either blank preserves its existing setting. Then:

```bash
bash ./setup-email-intake.sh "$SL_ENV" enable-native-api
az containerapp show -g "rg-$SL_ENV" -n "api-$SL_ENV" --query '{Latest:properties.latestRevisionName,Ready:properties.latestReadyRevisionName}' -o table
```

This checks both native secrets and that the job is disabled, then updates only
the API, setting Gmail transport and the native secret reference. Wait for the
new revision to be **healthy and serving traffic** before testing Admin.
In **Admin → Email intake**, verify the mailbox and allowlist the approved
synthetic sender. With automatic polling stopped, send a synthetic test and
choose **Check for new mail**. Verify the expected report, receipt in the
original Gmail thread and protected link from the recipient side. Verify the
unlisted-sender case from the acceptance checklist; mail handling can move
messages to Trash. If any check fails, keep the poller disabled.

#### 7. Inspect or change the Azure cron without enabling intake

In Bash with the same verified subscription and `SL_ENV`, find the job and
show its UTC cron and most recent executions without reading credentials:

```bash
az containerapp job list --query "[?starts_with(name, 'job-email-')].{Name:name,Group:resourceGroup,Trigger:properties.configuration.triggerType}" -o table
az containerapp job show -g "rg-$SL_ENV" -n "job-email-$SL_ENV" --query '{Name:name,Cron:properties.configuration.scheduleTriggerConfig.cronExpression}' -o table
az containerapp job execution list -g "rg-$SL_ENV" -n "job-email-$SL_ENV" --query '[:5].{Name:name,Status:properties.status,Started:properties.startTime}' -o table
```

If you intend to wake the job once an hour, leave Gmail intake disabled and
change only its Azure cron. `0 * * * *` wakes at the top of each hour **UTC**.
Verify Azure stored the new schedule:

```bash
export POLLER_CRON='0 * * * *'
az containerapp job update -g "rg-$SL_ENV" -n "job-email-$SL_ENV" --cron-expression "$POLLER_CRON" -o none
az containerapp job show -g "rg-$SL_ENV" -n "job-email-$SL_ENV" --query 'properties.configuration.scheduleTriggerConfig.cronExpression' -o tsv
```

This command does not enable Gmail intake. A job execution can be a disabled
job waking and exiting without checking any mailbox. **Admin → Email intake →
Edit schedule** controls whether the running poller is allowed to read and
the interval between eligible checks. It does **not** edit the Azure cron or
wake a job sooner. Syncing the Admin interval with Azure's actual cron is a
separate follow-up, not part of SL-215.

#### 8. Enable and verify scheduled intake separately

Keep automatic intake off until the intended scheduled acceptance test. Once
the manual case passes and you are ready to run that test, use the same
verified Bash context and `EMAIL_INTAKE_ADDRESS`. Set `POLLER_CRON` again
after a new shell session: the enable helper passes this value to Azure and
defaults to every minute if it is unset. For the hourly deployment:

```bash
export POLLER_CRON='0 * * * *'
bash ./setup-email-intake.sh "$SL_ENV" enable-native-poller
az containerapp job show -g "rg-$SL_ENV" -n "job-email-$SL_ENV" --query 'properties.configuration.scheduleTriggerConfig.cronExpression' -o tsv
az containerapp job execution list -g "rg-$SL_ENV" -n "job-email-$SL_ENV" --query '[:5].{Name:name,Status:properties.status,Started:properties.startTime}' -o table
```


This checks the API's native secret reference and mailbox before updating the
job with the API's current image, schedule and separate worker access if needed.
In **Admin → Email intake → Edit schedule**, check the **Automatic polling**
switch and interval. Turn the switch on only when ready if it is off; a fresh
database may already have it on, so the job can begin ingesting immediately
after this command. Send a **different** approved synthetic message; do not
press **Check for new mail** for it. Confirm an Azure job execution, the
separate automatic status in Admin, report, receipt, protected link and opt-out.
Use the Azure scheduled job instead of the local watch process in the
[live Gmail acceptance checklist](../../docs/features/email-intake/DEMO.md#live-gmail-acceptance-check).
Record non-sensitive evidence only.

**Validation boundary:** An operator reported that the missing job was created
with intake disabled, the Google mailbox was verified and its credential staged,
and the API was enabled. The first corrected synthetic PDF was reported loaded
during a manual check. Automated receipt messages were also reported for an
earlier refused fixture; a receipt does not prove the fixture was accepted or
that the scheduler ingested mail. Scheduled ingestion, live Hebrew or image
cases, and full production acceptance remain unverified. Record them separately;
older Key Vault evidence does not cover this native path.


For rollback, run `bash ./setup-email-intake.sh "$SL_ENV" off` on the verified
target, let any in-flight check finish, and restore the previous settings or
secret references if needed. For rotation, stop polling, stage on both
resources, and repeat the API-first checks. See [Microsoft's Container Apps
secret guide](https://learn.microsoft.com/en-us/azure/container-apps/manage-secrets).


### Legacy Key Vault setup

```
cp deploy/azure/email-intake.env.example deploy/azure/email-intake.env   # fill in EMAIL_INTAKE_ADDRESS (git ignores this file)
./deploy/azure/setup-email-intake.sh sl-test           # apply: vault, identities, poller job, settings; intake on
./deploy/azure/setup-email-intake.sh sl-test status    # what is set up; changes nothing
./deploy/azure/setup-email-intake.sh sl-test off       # EMAIL_INTAKE_ENABLED=false on the API and the poller
```

`apply` does steps 3 to 5 of *Configure the API and polling job* below:

- Key Vault `kv-<name>-<subscription prefix>` (or `KEY_VAULT`), created in RBAC mode if missing, with you as Key Vault Secrets Officer.
- If `serviceledger-gmail-oauth` is not in the vault yet, it prints the `enroll_gmail_oauth.py` command for this vault and stops. Enroll (below), then run it again.
- System-assigned identities on `api-<name>` and the poller job `job-email-<name>`, each with Key Vault Secrets User on that one secret, and a Key Vault reference secret `email-gmail-oauth` (no version, so a new enrollment is picked up).
- The poller job on the API's current image, database, shared password and `/data` mount, schedule `POLLER_CRON` (default every minute, UTC). With the on-demand worker it also gets `WORKER_TRIGGER`, `AZURE_WORKER_JOB_ID` and Contributor on `job-worker-<name>`.
- The email settings on both. Optional ones you leave empty are removed.

Settings come from `deploy/azure/email-intake.env` (another file with `EMAIL_INTAKE_CONFIG=<path>`) or from environment variables of the same names, which win. Nothing secret goes in that file. The poller keeps its own copy of the shared password and follows the API's `USE_LIVE_CLAUDE`; `set-secrets.sh` updates both, so there is no need to run this again after it. `pause.sh` and `restore.sh` hold the poller's schedule (kept in its `PAUSED_CRON` setting, the schedule set to once a year, runs in progress stopped), and `resume.sh` and the end of `restore.sh` put it back. Run `apply` while the environment runs, not while it is paused: `resume.sh` puts back the schedule kept at pause time, not a new `POLLER_CRON` (if you did, run `pause.sh` again to hold it, then `resume.sh`, then `apply`). A pause that spans 1 January 00:00 UTC lets the poller run once; that run fails harmlessly. You need rights to create role assignments in `rg-<name>`.

Then follow *Verify and roll back*: pause polling in any other environment that uses the mailbox (`setup-email-intake.sh <old-name> off`), press **Check for new mail** in Admin, then turn on automatic polling. The manual steps below stay as the reference for what the script does.

### Legacy: authorize the mailbox for Key Vault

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

### Legacy: configure the API and polling job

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

### Legacy: verify and roll back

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

## Internal address until sign-in exists

The API's ingress is **internal**: reachable only from inside the virtual network. It stays that way until all of these are true:

- Failed password attempts are rate limited, in the app or at the edge. Today there is no limit; the password's length is the only protection.
- The daily model job cap (`DAILY_JOB_CAP`, default 60) and the per-document failure limit (`MAX_FAILED_ATTEMPTS_PER_ATTACHMENT`, default 3) are set to values you accept, since a leaked password lets a stranger spend up to them.
- Per-user sign-in exists, or you have accepted in writing that one shared password is the only gate.

The `open` prompt in `deploy.sh` is a reminder of this list, not a substitute for it.

## Not covered

- Custom domain and TLS certificate of your own.
- Automatic backups of the file share (use `backup.sh`).
- Key Vault for the base deployment (its secrets are Container Apps secrets). Only the email intake credential uses Key Vault, set up by `setup-email-intake.sh` as described above.
- Provisioning the email intake job and its Key Vault references in `deploy.sh` itself (run `setup-email-intake.sh` after it).
- A second API replica or a second worker (the worker owner column, task SL-16, comes first).
- Who changed what: one shared password, no accounts.
