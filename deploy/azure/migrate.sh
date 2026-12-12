#!/usr/bin/env bash
# Runs the database migration job of an Azure environment and prints what `alembic upgrade head` said.
# The job runs the image it is currently set to (after update.sh that is the new image), so this does not build
# or roll anything. Running it when the database is already current is harmless: Alembic prints nothing to
# upgrade and the job succeeds.
#
# Usage:   ./deploy/azure/migrate.sh <name>           e.g.  ./deploy/azure/migrate.sh sl-od
#          ./deploy/azure/migrate.sh <name> --last    only show the log of the latest run, start nothing
# Needs:   Azure CLI logged in (az login), the containerapp extension.
# Note:    Container Apps sends job logs to Log Analytics, which lags by a minute or two. The script keeps
#          asking for up to LOG_WAIT seconds (default 300) before it gives up on the log.
set -euo pipefail

NAME="${1:?usage: migrate.sh <name> [--last]   (the name you gave deploy.sh, e.g. sl-od)}"
MODE="${2:-run}"
[[ "$NAME" =~ ^[a-z][a-z0-9-]{2,13}$ ]] || { echo "name must be 3-14 chars: lowercase letters, digits, hyphens, starting with a letter" >&2; exit 1; }
[[ "$MODE" == "run" || "$MODE" == "--last" ]] || { echo "second argument can only be --last" >&2; exit 1; }

RG="rg-$NAME"
JOB="job-migrate-$NAME"
LOG_WAIT="${LOG_WAIT:-300}"

az extension add --name containerapp --upgrade -y >/dev/null
CONTAINER="$(az containerapp job show -g "$RG" -n "$JOB" --query 'properties.template.containers[0].name' -o tsv 2>/dev/null)" \
  || { echo "$JOB not found in $RG. Run deploy.sh first." >&2; exit 1; }
IMAGE="$(az containerapp job show -g "$RG" -n "$JOB" --query 'properties.template.containers[0].image' -o tsv)"

if [[ "$MODE" == "--last" ]]; then
  EXEC="$(az containerapp job execution list -g "$RG" -n "$JOB" --query 'sort_by(@, &properties.startTime)[-1].name' -o tsv)"
  [[ -n "$EXEC" ]] || { echo "no run of $JOB found" >&2; exit 1; }
  echo "== Latest run of $JOB: $EXEC"
else
  echo "== Starting $JOB (image: $IMAGE)"
  EXEC="$(az containerapp job start -g "$RG" -n "$JOB" --query name -o tsv)"
  [[ -n "$EXEC" ]] || { echo "could not start $JOB" >&2; exit 1; }
  echo "   run: $EXEC"
fi

STATUS=""
for _ in $(seq 1 60); do
  STATUS="$(az containerapp job execution show -g "$RG" -n "$JOB" --job-execution-name "$EXEC" --query properties.status -o tsv 2>/dev/null || true)"
  [[ "$STATUS" == "Succeeded" || "$STATUS" == "Failed" || "$STATUS" == "Stopped" ]] && break
  sleep 10
done
echo "== Status: ${STATUS:-unknown}"

echo "== Output of alembic upgrade head"
# Alembic logs "Running upgrade <old> -> <new>" lines; no such line means the database was already current.
LOG=""
waited=0
while (( waited <= LOG_WAIT )); do
  LOG="$(az containerapp job logs show -g "$RG" -n "$JOB" --container "$CONTAINER" --execution "$EXEC" --format text 2>/dev/null || true)"
  [[ -n "$LOG" ]] && break
  echo "   (log not available yet, waiting; ${waited}s of ${LOG_WAIT}s)"
  sleep 20; waited=$((waited + 20))
done
if [[ -n "$LOG" ]]; then
  printf '%s\n' "$LOG"
else
  echo "   No log arrived in ${LOG_WAIT}s. Try later:  $0 $NAME --last" >&2
fi

[[ "$STATUS" == "Succeeded" ]] || { echo "Migration did not succeed (status: ${STATUS:-unknown})." >&2; exit 1; }
echo "== Migration succeeded"
