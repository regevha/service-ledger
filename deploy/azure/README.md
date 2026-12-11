# ServiceLedger on Azure

Scripts that create and run a ServiceLedger environment on Azure Container Apps for a small group of testers.

Run every script from the repository root, after `az login`. Each takes the environment name you chose at the first deploy (3 to 14 characters: lowercase letters, digits, hyphens, starting with a letter), for example `sl-test`. Everything lives in the resource group `rg-<name>`. Needs the Azure CLI with the `containerapp` extension, `openssl`, and `npm` when building the image.

## What `deploy.sh` creates

| Resource | Name |
| --- | --- |
| PostgreSQL Flexible Server 16 (Burstable B1ms, 32 GB), reachable from Azure services only | `pg-<name>-<subscription>` |
| Storage account with the Azure Files share `attachments`, mounted at `/data` | `<name><subscription>` |
| Container registry (Basic) | `<name><subscription>` |
| Container Apps environment and log workspace | `cae-<name>`, `log-<name>` |
| API app: serves the built page and asks for the shared password; 1 replica | `api-<name>` |
| Worker: two jobs by default, or one always-on app | see below |
| Migration job (`alembic upgrade head`); `deploy.sh` and `update.sh` start it and wait | `job-migrate-<name>` |
| Seed job: demo instruments and the six templates; `deploy.sh` runs it once | `job-seed-<name>` |

`<subscription>` is the first 6 characters of the subscription id. Secrets (database URL, Anthropic key, shared password, registry password) are Container Apps secrets; nothing is written to a file. One image (`backend/Dockerfile`) holds the API, the worker and the built frontend.

## First deploy

```
./deploy/azure/deploy.sh sl-test                          # stub mode, internal address, on-demand worker
BUILD_IMAGE=1 ./deploy/azure/deploy.sh sl-test            # also build the frontend and the image
ANTHROPIC_API_KEY=... ./deploy/azure/deploy.sh sl-test    # live Claude
```

| Variable | Default | Meaning |
| --- | --- | --- |
| `LOCATION` | `westeurope` | Azure region |
| `BUILD_IMAGE` | off | `1` builds the frontend and the image in the registry; otherwise push `service-ledger:<IMAGE_TAG>` yourself first |
| `IMAGE_TAG` | `latest` | Image tag to deploy |
| `WORKER_MODE` | `job` | `job` (on demand) or `app` (always on) |
| `ALERT_EMAIL` | none | With `WORKER_MODE=app` only: also create an Azure Monitor alert for the always-on worker |
| `ANTHROPIC_API_KEY` | none | Turns live Claude on. Environment variable only, never a file |
| `SHARED_PASSWORD` | generated | At least 12 characters; a generated one is printed once |
| `INGRESS` | `internal` | `external` gives a public address; the script asks you to type `open` first |

If the first run stops half way, fix the cause and run the same command again: it keeps what exists and carries on. Once `api-<name>` or a worker exists it refuses; change the environment with the scripts below. If the API exists but the worker does not, run `destroy.sh` and start again.

## Worker modes

- **On demand (`WORKER_MODE=job`, default).** `job-worker-<name>` runs `python -m app.worker --once`. The API starts it through the Azure API each time it queues a job, and it exits 30 seconds after the last one. `job-sweep-<name>` runs the same job every 15 minutes as a safety net. Billed per second while running. The API's identity gets Contributor on the worker job only, so whoever runs `deploy.sh` needs the right to create role assignments; a new role can take a few minutes to apply. Look at runs with `az containerapp job execution list -g rg-<name> -n job-worker-<name> -o table`.
- **Always on (`WORKER_MODE=app`).** The app `worker-<name>` polls the job table, so jobs start at once, but it bills around the clock. The Admin screen shows a red notice after `ALWAYS_ON_WORKER_WARN_HOURS` (default 24) of continuous running. With `ALERT_EMAIL`, `deploy.sh` also creates an Azure Monitor alert that fires while the worker has replicas; the address is never stored in the repo.

Moving an existing always-on environment to on demand: `backup.sh`, `destroy.sh`, `deploy.sh`, then `restore.sh`.

## Day to day

```
./deploy/azure/update.sh sl-test                     # release the current commit
BACKUP_FIRST=1 ./deploy/azure/update.sh sl-test      # back up first (for migrations that rewrite data)
./deploy/azure/set-secrets.sh sl-test key            # new Anthropic key; live Claude on
./deploy/azure/set-secrets.sh sl-test key-off        # remove the key; stub mode
./deploy/azure/set-secrets.sh sl-test password       # new shared password
./deploy/azure/pause.sh sl-test [--keep-db]          # stop the apps (and the database)
./deploy/azure/resume.sh sl-test
./deploy/azure/backup.sh sl-test                     # -> backups/sl-test-<UTC time>/
./deploy/azure/restore.sh sl-test backups/sl-test-<UTC time>
./deploy/azure/destroy.sh sl-test                    # asks you to type the name; deletes everything
```

**update.sh** builds the frontend and a new image tagged `<git hash>-<UTC time>`, runs the migration job with that image (with the storage settings it needs) and waits, then moves the API and the worker to the new image. If the migration fails, the apps keep the old image. To go back, check out the earlier commit and run it again. It does not update the email intake poller job (see below).

**set-secrets.sh** takes the value from `ANTHROPIC_API_KEY` or `SHARED_PASSWORD`, or asks for it hidden. The Azure CLI receives it as an argument, so run it only on a machine you trust.

**pause.sh** deletes nothing. The database, file share, registry and log workspace are still charged. Azure restarts a stopped database after 7 days, so a long pause needs `pause.sh` again. In job mode the sweep keeps firing and failing while paused; that is harmless.

**backup.sh and restore.sh** need `pg_dump`, `pg_restore`, `psql` (version 16 or newer) and `curl`. A backup folder holds `database.dump`, `attachments/`, `MANIFEST.txt` and `SHA256SUMS`; keep it together and private, because it is not encrypted and holds real lab data (`backups/` is ignored by git). `NO_FILES=1` skips the scans. `restore.sh` checks the checksums, takes a safety backup, stops the apps, replaces the database in one transaction, copies the scans back and starts the apps. Run `update.sh` afterwards if the backup is older than the deployed code. Both open the database to this machine's address for the run; set `MY_IP` if it cannot be looked up.

## Seeding happens once

The apps run with `SEED_ON_STARTUP=false`, so an update, restart, resume or restore never seeds, and a template or instrument you delete stays deleted. Seeding is insert-only, so a change to the seeded templates in the code reaches only a new database; in a running one, change templates in the app. Do not start `job-seed-<name>` on a database that holds real instruments: the demo fleet uses invented serials and would add extra units. Local development, WSL and the tests keep `SEED_ON_STARTUP=true`.

## Check a deployment

```
SMOKE_PASSWORD=... deploy/smoke.sh https://<address>                # health, password, page, file round trip
SMOKE_STUB=1 SMOKE_PASSWORD=... deploy/smoke.sh https://<address>   # stub mode: also a full upload and finalize
az containerapp logs show -g rg-<name> -n api-<name> --follow
```

`/health` says the process is up; `/health/ready` also checks the database and the file share. Both skip the password.

## Email intake

Uses a dedicated Gmail mailbox, an Azure Key Vault secret and a scheduled Container Apps job. `deploy.sh` does not create these, and `update.sh` does not update the poller job, so set it up by hand and move its image with each release.

1. **Authorize the mailbox.** In the approved Google Cloud project, enable the Gmail API and create a **Web application** OAuth client with the redirect URI `http://localhost:8765/oauth2/callback`; keep the client JSON outside the checkout. Then, on a workstation with a browser and permission to set secrets in the vault:

   ```
   az login
   python deploy/azure/enroll_gmail_oauth.py --client-json <path> --mailbox <dedicated-address> --vault <vault-name>
   ```

   Grant access as the dedicated mailbox. The helper writes the secret `serviceledger-gmail-oauth` to Key Vault. Repeat it to renew the credential.
2. **Configure the API and the poller job.** Pause polling elsewhere first (Admin, Email intake). Release with `update.sh` so the migration runs. Give the API and the job managed identities with the **Key Vault Secrets User** role, add a Key Vault-backed secret to each, and set the same variables on both:

   ```
   EMAIL_INTAKE_ENABLED=true
   EMAIL_MAILBOX=gmail
   EMAIL_SENDER=gmail
   EMAIL_INTAKE_ADDRESS=<dedicated-address>
   EMAIL_TRUSTED_AUTHSERV_ID=mx.google.com
   EMAIL_GMAIL_OAUTH=<Container Apps secret reference>
   ```

   For links in receipts set `EMAIL_REPORT_BASE_URL` and `EMAIL_UNSUBSCRIBE_BASE_URL` (protected HTTPS addresses recipients can reach) on both.
3. **Create the scheduled job** in the same environment, with the API image, the command `python -m app.email_poller --scheduled` and the cron `* * * * *`. Each run reads the on/off setting and the polling interval from Admin, so the interval is set there, not in the cron. With the on-demand worker, give the poller the worker trigger settings (`WORKER_TRIGGER=azure_job`, `AZURE_WORKER_JOB_ID`) and an identity allowed to start `job-worker-<name>`.

Verify with the [live Gmail acceptance check](../../docs/features/email-intake/DEMO.md#live-gmail-acceptance-check) on a test inbox. To roll back, turn automatic polling off, restore the previous API revision and job configuration, and check the mailbox manually before polling again.

## Internal address until sign-in exists

The API's ingress is **internal**. Keep it that way until failed password attempts are rate limited (there is no limit today), `DAILY_JOB_CAP` (default 60) and `MAX_FAILED_ATTEMPTS_PER_ATTACHMENT` (default 3) are set to values you accept, and per-user sign-in exists or you have accepted in writing that one shared password is the only gate. The `open` prompt in `deploy.sh` is a reminder, not a substitute.

## Not covered

A custom domain and certificate, automatic backups of the file share (use `backup.sh`), Key Vault for the base deployment, a second API replica or worker, and a record of who changed what (one shared password, no accounts).
