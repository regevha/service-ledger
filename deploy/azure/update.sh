#!/usr/bin/env bash
# Rolls out the current code to an environment that deploy.sh already created.
# Builds the frontend and a new image in the registry, runs the database
# migration with the new image (and waits for it), then points the API and the
# worker at the new image. Data (database, attachments) and settings (password,
# API key) are untouched. Nothing is seeded: the demo instruments and templates were
# seeded once by deploy.sh, and the apps run with SEED_ON_STARTUP=false.
#
# Usage:   ./deploy/azure/update.sh <name>      e.g.  ./deploy/azure/update.sh sl-test
# Needs:   Azure CLI logged in (az login), the containerapp extension, npm.
#          Run from the repository root, on the branch you want to release.
# Optional: BACKUP_FIRST=1  take a backup (backup.sh) before anything changes; do this before a
#                            release with a migration that deletes or rewrites data
#           IMAGE_TAG=...   (default: <git short hash>-<UTC timestamp>, always new,
#                            so the apps really roll to a fresh revision)
set -euo pipefail

NAME="${1:?usage: update.sh <name>   (the name you gave deploy.sh)}"
[[ "$NAME" =~ ^[a-z][a-z0-9-]{2,13}$ ]] || { echo "name must be 3-14 chars: lowercase letters, digits, hyphens, starting with a letter" >&2; exit 1; }
[[ -f backend/Dockerfile ]] || { echo "run this from the repository root" >&2; exit 1; }

RG="rg-$NAME"
SUB_SHORT="$(az account show --query id -o tsv | tr -d '-' | cut -c1-6)"
BARE="${NAME//-/}"
ACR="${BARE}${SUB_SHORT}"; ACR="${ACR:0:50}"
GIT_REV="$(git rev-parse --short HEAD 2>/dev/null || echo nogit)"
IMAGE_TAG="${IMAGE_TAG:-${GIT_REV}-$(date -u +%Y%m%d%H%M%S)}"

az extension add --name containerapp --upgrade -y >/dev/null
az containerapp show -g "$RG" -n "api-$NAME" --query name -o tsv >/dev/null \
  || { echo "api-$NAME not found in $RG. Run deploy.sh first." >&2; exit 1; }
# WORKER_MODE=app deployments have a worker app; WORKER_MODE=job ones have two worker jobs instead.
if az containerapp show -g "$RG" -n "worker-$NAME" -o none 2>/dev/null; then
  WORKER_MODE=app
elif az containerapp job show -g "$RG" -n "job-worker-$NAME" -o none 2>/dev/null; then
  WORKER_MODE=job
else
  echo "Neither worker-$NAME nor job-worker-$NAME found in $RG. Run deploy.sh first." >&2; exit 1
fi
if [[ -n "$(git status --porcelain 2>/dev/null)" ]]; then
  echo "Note: you have uncommitted changes; the image is built from the files on disk, not from commit $GIT_REV."
fi

if [[ "${BACKUP_FIRST:-0}" == "1" ]]; then
  echo "== Backup before the release"
  "$(dirname "${BASH_SOURCE[0]}")/backup.sh" "$NAME"
fi

ACR_SERVER="$(az acr show -g "$RG" -n "$ACR" --query loginServer -o tsv)"
IMAGE="$ACR_SERVER/service-ledger:$IMAGE_TAG"

echo "== Building the frontend (same-origin: VITE_API_BASE_URL empty)"
(cd frontend && npm ci && VITE_API_BASE_URL= npm run build)
echo "== Building $IMAGE in the registry"
az acr build -r "$ACR" -t "service-ledger:$IMAGE_TAG" -f backend/Dockerfile .

echo "== Migration with the new image"
# The new image and the storage settings go in together. The migration job used to be created with only
# DATABASE_URL; migration 0016 (relative attachment paths) needs ATTACHMENT_STORAGE_DIR and the /data mount to find
# the scans, and without them it changes nothing and still succeeds. The whole container is sent (name, command,
# args, secret reference, variables, mount), so it makes no difference whether Azure merges or replaces it, and
# the arguments are reset to "upgrade head" (a downgrade left in them by hand is not run again).
MIGRATE_CONTAINER="$(az containerapp job show -g "$RG" -n "job-migrate-$NAME" --query 'properties.template.containers[0].name' -o tsv)"
MIGRATE_YAML="$(mktemp)"; trap 'rm -f "$MIGRATE_YAML"' EXIT
cat > "$MIGRATE_YAML" <<YAML
properties:
  template:
    containers:
      - name: $MIGRATE_CONTAINER
        image: $IMAGE
        command: ["alembic"]
        args: ["upgrade", "head"]
        resources: { cpu: 0.5, memory: 1Gi }
        env:
          - { name: DATABASE_URL, secretRef: database-url }
          - { name: ATTACHMENT_STORAGE_DIR, value: /data/attachments }
        volumeMounts:
          - { volumeName: attachments, mountPath: /data }
    volumes:
      - name: attachments
        storageType: AzureFile
        storageName: attachments
YAML
az containerapp job update -g "$RG" -n "job-migrate-$NAME" --yaml "$MIGRATE_YAML" -o none
# Follow the run just started (the list also holds earlier runs, e.g. the one from deploy.sh).
EXEC="$(az containerapp job start -g "$RG" -n "job-migrate-$NAME" --query name -o tsv)"
[[ -n "$EXEC" ]] || { echo "could not start the migration job" >&2; exit 1; }
STATUS=""
for _ in $(seq 1 60); do
  STATUS="$(az containerapp job execution show -g "$RG" -n "job-migrate-$NAME" --job-execution-name "$EXEC" --query properties.status -o tsv 2>/dev/null || true)"
  [[ "$STATUS" == "Succeeded" || "$STATUS" == "Failed" ]] && break
  sleep 10
done
if [[ "$STATUS" != "Succeeded" ]]; then
  echo "Migration did not succeed (status: ${STATUS:-unknown}). The apps still run the old image. See the job log:" >&2
  echo "  az containerapp job logs show -g $RG -n job-migrate-$NAME --container job-migrate-$NAME" >&2
  exit 1
fi
echo "   migration succeeded"

echo "== Rolling the API and the worker to the new image"
# SEED_ON_STARTUP=false is set in the same update as the image, so the new revision never seeds: a template or
# instrument deleted in the app must not come back (seeding is insert-only, so edits are safe either way). (Environments
# created before this setting existed get it here; --set-env-vars keeps every other variable.) This is
# configuration; nothing is seeded by this script. deploy.sh seeded once, at the first deploy.
az containerapp update -g "$RG" -n "api-$NAME" --image "$IMAGE" --set-env-vars SEED_ON_STARTUP=false -o none
if [[ "$WORKER_MODE" == "app" ]]; then
  az containerapp update -g "$RG" -n "worker-$NAME" --image "$IMAGE" --set-env-vars SEED_ON_STARTUP=false -o none
else
  # A run already in progress finishes on the old image; the next one starts on the new image.
  for job in "job-worker-$NAME" "job-sweep-$NAME"; do
    az containerapp job update -g "$RG" -n "$job" --image "$IMAGE" -o none
  done
fi
# The email poller (setup-email-intake.sh) runs the API's code, so it moves with it. Environments without email intake have no such job.
if az containerapp job show -g "$RG" -n "job-email-$NAME" -o none 2>/dev/null; then
  az containerapp job update -g "$RG" -n "job-email-$NAME" --image "$IMAGE" -o none
fi
# Keep the manual seed job (created by deploy.sh) on the current image, so that starting it by hand later seeds
# with today's lists. It is only updated here, never started. Older environments have no such job.
if az containerapp job show -g "$RG" -n "job-seed-$NAME" -o none 2>/dev/null; then
  az containerapp job update -g "$RG" -n "job-seed-$NAME" --image "$IMAGE" -o none
fi

cat <<DONE

Done. Running image: $IMAGE
  Check the API log:  az containerapp logs show -g $RG -n api-$NAME --follow
  Roll back:          check out the earlier commit and run this script again.
  Address:            https://$(az containerapp show -g "$RG" -n "api-$NAME" --query properties.configuration.ingress.fqdn -o tsv 2>/dev/null || echo "(internal only)")
DONE
