# ServiceLedger on Azure

These scripts create and run a ServiceLedger environment on Azure Container Apps for a small group of testers. Azure is the only deployment; the move to GCP is on hold. The reasons behind each choice are in the project doc `claude/proposal-azure-deployment.md`.

Run every script from the repository root, after `az login`. Each takes the environment name you chose at the first deploy (3 to 14 characters: lowercase letters, digits, hyphens, starting with a letter), for example `sl-test`. Everything it creates lives in the resource group `rg-<name>`.

## Status (2026-12-01)

| Script | Run on real Azure |
| --- | --- |
| `deploy.sh` | Yes, including the rerun after a half-finished first run. The on-demand worker mode (`WORKER_MODE=job`) was deployed on 2026-12-01; its checks are still open (project doc `checklist-on-demand-worker-azure-verification.md`). |
| `update.sh` | Yes, in the always-on worker mode. Not yet in `WORKER_MODE=job`. |
| `backup.sh`, `restore.sh` | Yes, including restore's stop and start of the apps. The database was restored from a backup again on 2026-12-01. |
| `pause.sh`, `resume.sh` | Yes, for the apps and the database. |
| `set-secrets.sh` | Not confirmed. |
| `destroy.sh` | Not confirmed. |

Not tried: running `deploy.sh` against an environment that is already complete (it should refuse and change nothing), and `resume.sh` after `destroy.sh` (it should fail with a clear message).

## Read before the next release: migration 0016

The migration job (`job-migrate-<name>`) has only `DATABASE_URL`. It does not have `ATTACHMENT_STORAGE_DIR` or the `/data` mount that the API and worker have. Migration `0016_relative_attachment_paths` needs both to find the stored files, so in this job it most likely does nothing, reports success and marks itself as done. Nothing breaks visibly, but the paths stay absolute and Alembic will not run 0016 again.

Until `deploy.sh` gives the migration job the same storage settings, follow [`RUNBOOK-0016.md`](RUNBOOK-0016.md) before any release that contains 0016. If an environment was already updated past 0016, check its `attachments.file_path` values: absolute paths starting with `/data/attachments/` mean 0016 did nothing there.

## What `deploy.sh` creates

| Resource | Name | Size and settings |
| --- | --- | --- |
| PostgreSQL Flexible Server 16 | `pg-<name>-<subscription>` | Burstable B1ms, 32 GB, database `service_ledger`, reachable from Azure services only |
| Storage account and Azure Files share | `<name><subscription>`, share `attachments` | Standard LRS; mounted at `/data` in the API and worker, scans under `/data/attachments` |
| Container registry | `<name><subscription>` | Basic |
| Container Apps environment and log workspace | `cae-<name>`, `log-<name>` | |
| API app | `api-<name>` | 0.5 CPU, 1 GiB, exactly 1 replica; serves the built page and asks for the shared password |
| Worker | `worker-<name>`, or two jobs | See "Worker modes" |
| Migration job | `job-migrate-<name>` | Manual; runs `alembic upgrade head`; `deploy.sh` and `update.sh` start it and wait |
| Seed job | `job-seed-<name>` | Manual; seeds the demo instruments and the six templates; `deploy.sh` runs it once |

In names, `<name>` drops its hyphens where Azure allows none, and `<subscription>` is the first 6 characters of the subscription id.

Secrets (database URL, Anthropic key, shared password, registry password) are Container Apps secrets. Nothing is written to a file in the repository.

One image (`backend/Dockerfile`) holds the API, the worker and the built frontend. The page and the API share one address and one password prompt.

## Worker modes

| | `WORKER_MODE=app` (default) | `WORKER_MODE=job` |
| --- | --- | --- |
| What runs | App `worker-<name>`, always on, polls the job table | Job `job-worker-<name>` (`python -m app.worker --once`), plus `job-sweep-<name>` every 15 minutes |
| How work starts | The worker finds it within a second | The API starts `job-worker-<name>` through the Azure API each time it queues a job; the sweep catches any start that failed |
| When it stops | Never | 30 seconds after the last job |
| Cost | Billed all the time | Billed per second while a run works |

In job mode only one run works the queue at a time (a Postgres advisory lock); a second run waits 10 seconds, then leaves the queue to the first. The API's managed identity gets Contributor on the worker job only, not on the resource group. Granting it needs Owner or User Access Administrator on the subscription, and a new role can take a few minutes to apply; until then uploads wait for the sweep.

The other scripts detect the mode by themselves. Switching an environment from one mode to the other is not supported: back up, `destroy.sh`, deploy again in the new mode, restore.

## First deploy

```
./deploy/azure/deploy.sh sl-test                                  # stub mode, internal address
BUILD_IMAGE=1 ./deploy/azure/deploy.sh sl-test                    # also build the frontend and the image
WORKER_MODE=job BUILD_IMAGE=1 ./deploy/azure/deploy.sh sl-test    # on-demand worker
ANTHROPIC_API_KEY=... ./deploy/azure/deploy.sh sl-test            # live Claude
```

| Variable | Default | Meaning |
| --- | --- | --- |
| `LOCATION` | `westeurope` | Azure region |
| `BUILD_IMAGE` | off | `1` builds the frontend with npm and the image in the registry. Without it, push `service-ledger:<IMAGE_TAG>` yourself first. |
| `IMAGE_TAG` | `latest` | Image tag to deploy |
| `WORKER_MODE` | `app` | `app` or `job` |
| `ANTHROPIC_API_KEY` | none | Turns live Claude on. Environment variable only, never a file. |
| `SHARED_PASSWORD` | generated | At least 12 characters. A generated one is printed once at the end. |
| `INGRESS` | `internal` | `external` gives a public address; the script asks you to type `open` first |

Needs: the Azure CLI with the `containerapp` extension, `openssl`, and `npm` when `BUILD_IMAGE=1`.

**If the first run stops half way** (a build error, a timeout, "name already taken" for the database), fix the cause and run the same command again. It keeps what exists, sets a new database password, recreates the migration and seed jobs, and carries on. It refuses once `api-<name>` or `worker-<name>` exists; from then on, change the environment only with the scripts below. If the API app exists but the worker does not, run `destroy.sh` and start again.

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

Nothing is deleted. While paused the address answers nothing. Jobs that were running are recovered when the worker starts again. Azure starts a stopped database by itself after 7 days, so a long pause needs `pause.sh` again. Still charged while paused: database storage, the file share, the registry and the log workspace. In job mode the sweep still fires every 15 minutes and fails against the stopped database; that is harmless.

### Back up and restore

```
./deploy/azure/backup.sh sl-test                              # -> backups/sl-test-<UTC time>/
./deploy/azure/restore.sh sl-test backups/sl-test-20261025-203000Z
```

A backup folder holds `database.dump`, `attachments/` (every scan), `MANIFEST.txt` (migration version, row counts) and `SHA256SUMS`. Keep the folder together: the database holds only the paths of the scans. `NO_FILES=1` skips the scans.

`restore.sh` checks the checksums, shows the manifest and asks you to type the environment name. It then takes a safety backup, stops the apps, replaces the database in one transaction (a failure leaves it as it was), copies the scans back and starts the apps. Anything saved after the backup is lost. If the backup is older than the deployed code, run `update.sh` afterwards to migrate it.

Both need `pg_dump`, `pg_restore` and `psql` version 16 or newer, and `curl`. The database allows Azure services only, so each script opens it to this machine's address for the run and closes it again; set `MY_IP` if the address cannot be looked up.

The dump is **not encrypted** and holds real lab data. `backups/` is ignored by git; keep the folders somewhere private. Azure also keeps its own database backups for 7 days (raise with `az postgres flexible-server update --backup-retention 35`).

### Delete the environment

```
./deploy/azure/destroy.sh sl-test    # asks you to type the name; deletes the database and every scan
```

## Seeding happens once

The apps run with `SEED_ON_STARTUP=false`, so an update, restart, resume or restore never seeds. A demo template or instrument you delete stays deleted, and edits to the six seeded templates stay.

- A change to the seeded templates in the code does **not** reach a running environment. Make it in the Templates tab, with a migration, or by starting the seed job on purpose: `az containerapp job start -g rg-<name> -n job-seed-<name>`. That job re-creates deleted demo instruments and templates and overwrites the six templates' fields.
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

## Internal address until sign-in exists

The API's ingress is **internal**: reachable only from inside the virtual network. It stays that way until all of these are true:

- Failed password attempts are rate limited, in the app or at the edge. Today there is no limit; the password's length is the only protection.
- The daily model job cap (`DAILY_JOB_CAP`, default 60) and the per-document failure limit (`MAX_FAILED_ATTEMPTS_PER_ATTACHMENT`, default 3) are set to values you accept, since a leaked password lets a stranger spend up to them.
- Per-user sign-in exists, or you have accepted in writing that one shared password is the only gate.

The `open` prompt in `deploy.sh` is a reminder of this list, not a substitute for it.

## Not covered

- Custom domain and TLS certificate of your own.
- Automatic backups of the file share (use `backup.sh`).
- Key Vault (secrets are Container Apps secrets).
- A second API replica or a second worker (the worker owner column, task SL-16, comes first).
- Who changed what: one shared password, no accounts.
