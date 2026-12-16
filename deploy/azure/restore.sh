#!/usr/bin/env bash
# Puts a backup made by backup.sh back into a deployed environment: REPLACES the
# whole database with the dump and (unless told otherwise) copies the scanned
# files back to the Azure Files share. Anything saved since the backup is lost,
# so the script first takes a safety backup of what is there now.
#
# Usage:   ./deploy/azure/restore.sh <name> <backup folder>
#            e.g.  ./deploy/azure/restore.sh sl-test backups/sl-test-20261025-203000Z
# Needs:   Azure CLI logged in (az login), pg_restore 16 and psql, curl.
# Optional: NO_FILES=1            restore the database only
#           SKIP_SAFETY_BACKUP=1  do not back up the current state first (not recommended)
#           MY_IP=...             this machine's public address, if it cannot be looked up
# The API and the worker are stopped while it runs and started again at the end; the email poller's schedule
# (if email intake is set up) is held and put back at the end. The restore runs as
# one transaction (the schema is dropped and recreated first, so a database that is newer than the
# backup is fine): if it fails, the database is left as it was. A dump older than the deployed code
# comes back with the old schema; run ./deploy/azure/update.sh <name> afterwards to migrate it.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IN="${2:?usage: restore.sh <name> <backup folder>}"
[[ -f "$IN/database.dump" ]] || { echo "$IN/database.dump not found" >&2; exit 1; }
# shellcheck source=_common.sh
source "$HERE/_common.sh"

echo "== Checking the backup is intact"
(cd "$IN" && sha256sum --check --quiet SHA256SUMS) || { echo "the backup does not match its checksums; not restoring" >&2; exit 1; }
pg_restore --list "$IN/database.dump" >/dev/null
echo
cat "$IN/MANIFEST.txt" 2>/dev/null || true
echo
echo "This REPLACES the database of $NAME ($PGHOST) with the backup above."
read -r -p "Type the name to confirm: " ans
[[ "$ans" == "$NAME" ]] || { echo "not confirmed"; exit 1; }

if [[ "${SKIP_SAFETY_BACKUP:-0}" != "1" ]]; then
  SAFETY="backups/$NAME-before-restore-$(date -u +%Y%m%d-%H%M%SZ)"
  echo "== Safety backup of the current state -> $SAFETY"
  "$HERE/backup.sh" "$NAME" "$SAFETY" >/dev/null
fi

open_database
APPS_STOPPED=0
POLLER_HELD=0
# shellcheck source=_apps.sh
source "$HERE/_apps.sh"
mapfile -t APPS < <(deployed_apps)
start_apps() {
  if [[ "$APPS_STOPPED" == "1" ]]; then
    echo "== Starting the API and the worker"
    for app in "${APPS[@]}"; do
      app_action "$app" start || echo "   could not start $app; start it in the portal (the app's Overview page, Start)" >&2
    done
    for app in "${APPS[@]}"; do
      wait_app_status "$app" Running && echo "   $app running" || true
    done
  fi
}
release_held_poller() {
  if [[ "$POLLER_HELD" == "1" ]]; then
    echo "== Email poller"
    release_poller || echo "   could not put the poller's schedule back; run ./deploy/azure/resume.sh $NAME" >&2
  fi
}
cleanup() { rm -f "${RESTORE_SQL:-}"; start_apps; release_held_poller; close_database; }
trap cleanup EXIT

echo "== Stopping the API and the worker"
APPS_STOPPED=1
for app in "${APPS[@]}"; do
  app_action "$app" stop
done
for app in "${APPS[@]}"; do
  wait_app_status "$app" Stopped || { echo "Not restoring while $app may still be running." >&2; exit 1; }
  echo "   $app stopped"
done

if poller_exists; then
  # A poller run would read new mail into the database that is about to be replaced.
  # If pause.sh held it already, it stays held after the restore (the apps are started either way).
  echo "== Holding the email poller"
  if [[ -n "$(poller_held_cron)" ]]; then
    echo "   held already by pause.sh; it stays held (run ./deploy/azure/resume.sh $NAME to release it)"
    az containerapp job stop -g "$RG" -n "job-email-$NAME" -o none 2>/dev/null || true
  else
    hold_poller || { echo "Not restoring while the poller may still run." >&2; exit 1; }
    POLLER_HELD=1
  fi
fi

if az containerapp job show -g "$RG" -n "job-worker-$NAME" -o none 2>/dev/null; then
  # WORKER_MODE=job: stop worker runs in progress. The scheduled run (every 15 minutes) can still fire
  # during the restore; it waits on the restore's locks and then sees the restored data.
  echo "== Stopping worker job runs in progress"
  for job in "job-worker-$NAME" "job-sweep-$NAME"; do
    az containerapp job stop -g "$RG" -n "$job" -o none 2>/dev/null || true
  done
fi

echo "== Restoring the database (one transaction)"
# The dump is turned into a SQL script first and run by psql in one transaction that starts by dropping and
# recreating the schema. pg_restore --clean drops only what the dump contains, so it fails when the database is
# newer than the backup: tables added by later migrations (intake_files, report_sources, ...) still point at
# reports and block it. The script is written to a file, and only run when pg_restore finished, so a failed read
# can never commit half a database. Any error rolls everything back and the database stays as it was.
RESTORE_SQL="$(mktemp)"
{
  echo "DROP SCHEMA public CASCADE;"
  echo "CREATE SCHEMA public;"
  echo "GRANT USAGE ON SCHEMA public TO PUBLIC;"
} > "$RESTORE_SQL"
pg_restore --no-owner --no-privileges -f - "$IN/database.dump" >> "$RESTORE_SQL" \
  || { echo "could not read $IN/database.dump; the database was not touched" >&2; exit 1; }
PGOPTIONS="-c client_min_messages=warning" psql -X -q -v ON_ERROR_STOP=1 --single-transaction \
  -o /dev/null -d "$PGDATABASE" -f "$RESTORE_SQL"

if [[ "${NO_FILES:-0}" != "1" && -d "$IN/attachments" ]]; then
  echo "== Copying the scanned files back to the share"
  az storage file upload-batch --source "$IN/attachments" --destination "$SHARE" --no-progress -o none
fi

q() { psql -tA -c "$1"; }
echo "== Now in the database: $(q 'select count(*) from reports') reports, migration $(q 'select version_num from alembic_version')"
echo "Done. If the backup is older than the deployed code, run ./deploy/azure/update.sh $NAME to bring the schema up to date."
