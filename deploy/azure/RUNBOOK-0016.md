# Runbook: migration 0016 (relative attachment paths), restore test and production rollout

Decision D-11: 0016 is tested first on a restored copy of a recent backup in a **non-production** environment, then rolled out to production in a window you pick, with a backup first and `restore.sh` as the fallback. You run every step; nothing here is run by the team.

What 0016 does: `attachments.file_path` changes from a full path (`/data/attachments/<report id>/<uuid>.pdf`) to a path relative to `ATTACHMENT_STORAGE_DIR` (`<report id>/<uuid>.pdf`). Rows whose path is **outside** `ATTACHMENT_STORAGE_DIR` are left exactly as they are (D-9); the migration neither stops nor fails on them. Downgrade turns relative paths back into full paths under the current root. The migration touches only the database, never the files on the share.

**Read this first:** `deploy.sh`, `backup.sh`, `restore.sh` and `update.sh` have run on real Azure (see `README.md`), but never with a migration that rewrites data, and the way `update.sh` and `deploy.sh` now give the migration job its storage settings (section 0) has not run on Azure yet. Expect script problems; stop and report rather than improvising on production.

Legend: **[script]** = a command in `deploy/azure/*.sh`. **[unchecked]** = a plain `az`/`psql` command written for this runbook that no script contains and nobody has run; read the output carefully.

Names: `<src>` is the existing environment you back up (production), `<test>` a new throwaway name (3-14 chars, lowercase letters, digits, hyphens), `<prod>` is `<src>` again at the rollout. All commands run from the repository root, after `az login`, on the commit you intend to release.

## 0. The migration job needs the storage settings (fixed in SL-125; read before any release that contains 0016)

0016 finds the storage root from `ATTACHMENT_STORAGE_DIR` and the scans from the `/data` mount. Until SL-125, `deploy.sh` created the migration job `job-migrate-<name>` with only `DATABASE_URL`; the variable and the mount were set on the API and worker only. In that job 0016 uses the default `./storage/attachments` (inside the container), so **the most likely outcome was a silent no-op: the job reports Succeeded, every row counts as "outside" and is left unchanged, and `alembic_version` is stamped `0016_relative_attachment_paths`.** A later run with a fixed job then does nothing, because Alembic considers 0016 done. The app would still read the old full paths, so nothing visibly breaks, but the migration never did its work and cannot be re-run without a downgrade.

What SL-125 changed (not yet run on real Azure):

- `deploy.sh` creates the migration job from YAML with `ATTACHMENT_STORAGE_DIR=/data/attachments` and the `/data` mount, the same as the worker jobs.
- `update.sh` sends the whole migration container (image, command, arguments, variables, mount) to the existing job before it starts it, so an environment created earlier gets the fix with its next release. It also resets the arguments to `upgrade head`.

**Release only from a checkout that contains SL-125.** Do not run `update.sh <src>`, or start `job-migrate-<src>` by hand, from an older commit that contains 0016.

If an environment was already updated past 0016 with the old job, check its paths before anything else (the step 4 queries): rows still starting with `/data/attachments/` mean 0016 did nothing there. That case is not covered here; stop and report.

Steps 1-7 on a test environment created or updated before SL-125 prove nothing for the same reason: re-create it, or run `update.sh <test>` from a checkout with SL-125, then redo step 3 (restore) and steps 4-7.

The check (given at the end of step 1) is run on the test environment, and on `job-migrate-<src>` after the production release has started its migration (step 8).

## 1. Create the non-production environment

```
./deploy/azure/deploy.sh <test>          # [script] add BUILD_IMAGE=1 for the first run (builds frontend and image)
```
Keep ingress internal (default). It costs money while it exists; `./deploy/azure/destroy.sh <test>` [script] deletes it (and its data) at the end. Note the shared password it prints once.

Then run the step 0 check [unchecked] on the new job:
```
az containerapp job show -g rg-<test> -n job-migrate-<test> \
  --query "properties.template.containers[0].{env:env,mounts:volumeMounts}" -o json
```
You need `ATTACHMENT_STORAGE_DIR` = `/data/attachments` in `env` and a mount at `/data`. If either is missing, stop: step 5 would be a no-op (section 0).

## 2. Take a backup of the source environment

```
./deploy/azure/backup.sh <src>           # [script] -> backups/<src>-<UTC time>/
```
Check the printed MANIFEST: `migration:` should be `0015_indexes` (or earlier) if 0016 is not yet released, and `attachments` / `scan files` counts should be plausible. Write down the `attachments:` count. **If `migration:` already shows `0016_relative_attachment_paths`, stop and report**: the production database was migrated without the fix, so it has to be inspected (are its paths relative? see the step 4 queries) before anything else is done; this runbook does not cover that case. The folder holds real data and is not encrypted: keep it private.

## 3. Restore the backup into the test environment

```
./deploy/azure/restore.sh <test> backups/<src>-<UTC time>     # [script]
```
It asks you to type `<test>`, takes a safety backup of the (empty) test state, stops the apps, replaces the database and copies the scans to the share, then starts the apps. The test environment is now on the old schema with new code; do not open it until step 5 is done.

## 4. Count rows outside the storage root (before)

Open a shell that reuses the scripts' connection helpers [script functions, used in a way no script does; unchecked]:
```
bash
set -- <test>; source deploy/azure/_common.sh; open_database
psql -c "select count(*) as total, count(*) filter (where file_path like '/data/attachments/%') as under_root, count(*) filter (where file_path like '/%' and file_path not like '/data/attachments/%') as outside_root, count(*) filter (where file_path not like '/%') as already_relative from attachments"
```
Stay in this shell for steps 5-7 (it holds the database firewall rule and credentials). Run `close_database; exit` at the end of step 7. `total` must equal the manifest's `attachments`; write down `under_root`, `outside_root` (D-9: these rows stay as they are) and `already_relative` (should be 0 on a 0015 database).

## 5. Run 0016 in the test environment (upgrade)

Confirm the step 0 check passes (it will not until the fix lands; do not go on before), then:
```
./deploy/azure/update.sh <test>          # [script] builds, runs the migration job, waits, rolls the apps
```
Or, to migrate without a new image, start the job only [unchecked in this use]:
```
az containerapp job start -g rg-<test> -n job-migrate-<test> --query name -o tsv
```
Job log if it fails: `az containerapp job logs show -g rg-<test> -n job-migrate-<test> --container job-migrate-<test>` (printed by `update.sh`).

## 6. Verify the upgrade

In the shell from step 4:
```
psql -c "select version_num from alembic_version"        # 0016_relative_attachment_paths
psql -c "select count(*) filter (where file_path like '/%') as still_absolute, count(*) filter (where file_path not like '/%') as relative from attachments"
```
Expected: `still_absolute` equals `outside_root` from step 4 and `relative` equals `under_root` plus `already_relative`. If `still_absolute` equals `total` (and `under_root` was above 0) the job did not know the storage root (step 0): stop. Also check a few relative values by eye: `psql -c "select file_path from attachments limit 5"` should look like `<report id>/<uuid>.pdf`.

## 7. Downgrade, upgrade again, and check the app opens attachments

There is no script for downgrade. The cycle below runs `alembic` through the migration job by changing its arguments; every `az` command here is [unchecked]. **Always finish by restoring the arguments**: `update.sh` only changes the job's image, so a job left on `downgrade` would downgrade this test environment on its next `update.sh`.
```
az containerapp job update -g rg-<test> -n job-migrate-<test> --args "downgrade" "0015_indexes"   # [unchecked]
EXEC="$(az containerapp job start -g rg-<test> -n job-migrate-<test> --query name -o tsv)"          # [unchecked]
az containerapp job execution show -g rg-<test> -n job-migrate-<test> --job-execution-name "$EXEC" --query properties.status -o tsv   # [unchecked] repeat until Succeeded
psql -c "select version_num from alembic_version"                    # 0015_indexes
psql -c "select count(*) filter (where file_path like '/%') as absolute from attachments"   # equals total
az containerapp job update -g rg-<test> -n job-migrate-<test> --args "upgrade" "head"             # [unchecked]
EXEC="$(az containerapp job start -g rg-<test> -n job-migrate-<test> --query name -o tsv)"          # [unchecked]
az containerapp job execution show -g rg-<test> -n job-migrate-<test> --job-execution-name "$EXEC" --query properties.status -o tsv   # [unchecked] repeat until Succeeded
```
The `execution show --job-execution-name` form is the one `update.sh` uses. Then repeat the step 6 queries: same numbers as after the first upgrade. Confirm the arguments are back: `az containerapp job show -g rg-<test> -n job-migrate-<test> --query "properties.template.containers[0].args" -o tsv` must show `upgrade head`. Then `close_database; exit`.

Check the app opens attachments: open a finalized report that has a scan, in the test environment, and open its attachment (no errors, the PDF shows), plus one report from before and one uploaded now. Ingress is internal, so the address printed by `update.sh` is reachable only from inside the virtual network; **how you reach it from your machine is not covered by any script [unchecked]**. Do not switch a copy of real data to `INGRESS=external` just for this unless you accept that it is protected by one shared password only. If you cannot reach it, say so and treat this check as not done; the step 6 numbers do not prove files open.

If a row was outside the root (step 4 count above 0), open one such attachment too: it should behave as before the migration (it works or fails exactly as it did, because it was left as it was).

## 8. Production window (after steps 1-7 all passed)

1. Pick a quiet window; tell testers the app is unavailable for the length of the release. Check out a commit that contains SL-125 (section 0); `update.sh` applies the storage settings to `job-migrate-<src>` right before it starts the migration.
2. Backup and release in one command:
   ```
   BACKUP_FIRST=1 ./deploy/azure/update.sh <src>       # [script]
   ```
   Right after it, run the step 0 check on `job-migrate-<src>` and the step 6 path queries: paths must now be relative. Note the backup folder it prints. Between the end of the migration and the roll of the API and worker to the new image there is a short gap (the apps still run the old code on the migrated schema, and the old code cannot read relative paths): scans cannot be opened and no one should upload then. To avoid it, you can stop the apps first with `./deploy/azure/pause.sh <src> --keep-db` [script] and start them with `./deploy/azure/resume.sh <src>` [script] after the release (not tried together with `update.sh`; `update.sh` rolls the image onto the stopped apps, so check that they are running again afterwards). If the migration fails, the apps keep running the old image (`update.sh` says so); nothing more to do except read the job log.
3. Repeat the step 6 checks against `<src>` (open the shell with `set -- <src>`), and open an attachment in the app.
4. **Fallback** if anything is wrong after the release:
   ```
   ./deploy/azure/restore.sh <src> backups/<src>-<UTC time>     # [script] the backup from item 2
   ```
   This replaces the database with the pre-release backup (anything saved since is lost) and copies the scans back. `restore.sh` starts the apps again on the **new** image, against the old schema with full paths. The new code reads full paths, but it stores **new uploads as relative paths**, and the old code cannot open those. So if you also go back to the old code (check out the earlier commit and run `./deploy/azure/update.sh <src>`; its `alembic upgrade head` with the old image does nothing to a database at 0015), do it **immediately after the restore, with no uploads in between**. Any upload made between the restore and the code rollback is stored as a relative path that the old code cannot open: it would have to be re-pointed by hand (prefix its `file_path` with `/data/attachments/`) or uploaded again; there is no script for that. If you do not roll the code back, there is no such problem. Stopping the apps (`pause.sh <src> --keep-db`) right after `restore.sh` until the rollback is done avoids uploads.
5. Keep the backup folder until you are sure, then store it somewhere private.

## 9. Clean up

`./deploy/azure/destroy.sh <test>` [script]. **Use the test name only: `destroy.sh <src>` would delete production, its database and attachments.** Check the name before you press enter. Delete or securely store the backup folders: they hold real lab data.
