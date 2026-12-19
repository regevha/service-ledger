#!/usr/bin/env bash
# Sets up Gmail email intake on an environment that deploy.sh created, in one run,
# instead of the manual steps in deploy/azure/README.md ("Email intake"). Safe to run
# again: it creates what is missing and updates what exists.
#
# Usage:   ./deploy/azure/setup-email-intake.sh <name> [prepare-native|enable-native-api|enable-native-poller|apply|status|off]
#   prepare-native        Create a separate disabled poller if missing; no vault.
#   enable-native-api     Set native Gmail config for manual checks; keep job off.
#   enable-native-poller  Enable the job only after the manual acceptance check.
#   apply   (legacy default) Key Vault, identities, the poller job and the email settings
#           on the API and the poller. Turns intake on.
#   status  shows what is set up; changes nothing
#   off     sets EMAIL_INTAKE_ENABLED=false on the API and the poller; keeps the rest,
#           so a later apply turns it back on. Use it on an old environment before
#           another one starts reading the same mailbox.
# Settings: deploy/azure/email-intake.env (copy email-intake.env.example), another file
#           named by EMAIL_INTAKE_CONFIG, or environment variables of the same names
#           (these win). Only EMAIL_INTAKE_ADDRESS is required.
# Needs:    Azure CLI logged in (az login), the containerapp extension, rights to create
#           role assignments in rg-<name> (Owner or User Access Administrator).
#
# What apply does, in order:
#   1. Key Vault: uses KEY_VAULT, or kv-<name>-<subscription prefix>, and creates it (RBAC
#      mode) in rg-<name> when it does not exist, giving you "Key Vault Secrets Officer".
#   2. Checks that the Gmail credential (secret serviceledger-gmail-oauth) is there. If not,
#      it prints the enroll_gmail_oauth.py command to run (it needs a browser) and stops;
#      run this script again afterwards.
#   3. API (api-<name>): system-assigned identity, "Key Vault Secrets User" on that one
#      secret, a Key Vault reference secret email-gmail-oauth, and the email settings.
#   4. Poller job (job-email-<name>): created on the API's image and settings (database,
#      shared password, /data mount) on the POLLER_CRON schedule, running
#      `python -m app.email_poller --scheduled`, or updated if it exists. Same identity,
#      secret and settings as the API. With the on-demand worker (job-worker-<name>) it
#      also gets WORKER_TRIGGER, AZURE_WORKER_JOB_ID and Contributor on that one job.
#
# Secret values are never printed or written to files you keep (a temporary YAML with the
# database URL and passwords is made with mode 700 and deleted on exit). When the poller
# already exists, the Azure CLI gets them as command arguments, as in set-secrets.sh, so
# run this only on a machine you trust (your own Cloud Shell is fine). The Key Vault
# reference has no version, so a new enrollment is picked up by the apps within about
# 30 minutes, or at once with a new revision (run apply again).
# Polling itself is switched on in the app: Admin, Email intake, Edit schedule.
set -euo pipefail

usage="usage: setup-email-intake.sh <name> [prepare-native|enable-native-api|enable-native-poller|apply|status|off]"
NAME="${1:?$usage}"
ACTION="${2:-apply}"
[[ "$NAME" =~ ^[a-z][a-z0-9-]{2,13}$ ]] || { echo "name must be 3-14 chars: lowercase letters, digits, hyphens, starting with a letter" >&2; exit 1; }
case "$ACTION" in prepare-native|enable-native-api|enable-native-poller|apply|status|off) ;; *) echo "$usage" >&2; exit 1;; esac
command -v az >/dev/null || { echo "the Azure CLI (az) is needed on this machine but was not found" >&2; exit 1; }

# ---- Settings: environment variables win over the file -------------------------------
SETTING_NAMES=(EMAIL_INTAKE_ADDRESS KEY_VAULT EMAIL_REPORT_BASE_URL EMAIL_UNSUBSCRIBE_BASE_URL EMAIL_TRUSTED_AUTHSERV_ID POLLER_CRON)
CONFIG="${EMAIL_INTAKE_CONFIG:-$(dirname "${BASH_SOURCE[0]}")/email-intake.env}"
declare -A FROM_FILE=()
if [[ -f "$CONFIG" ]]; then
  # Read NAME=value lines; the file is never run as shell code.
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    [[ "$line" =~ ^[[:space:]]*(#|$) ]] && continue
    [[ "$line" =~ ^[[:space:]]*([A-Z_]+)[[:space:]]*=[[:space:]]*(.*)$ ]] || { echo "$CONFIG: cannot read a configuration line (expected NAME=value)" >&2; exit 1; }
    key="${BASH_REMATCH[1]}"; value="${BASH_REMATCH[2]}"
    value="${value%"${value##*[![:space:]]}"}"                       # trailing spaces
    if [[ "$value" =~ ^\"(.*)\"$ || "$value" =~ ^\'(.*)\'$ ]]; then value="${BASH_REMATCH[1]}"; fi
    [[ " ${SETTING_NAMES[*]} " == *" $key "* ]] || { echo "$CONFIG: unknown setting $key (known: ${SETTING_NAMES[*]})" >&2; exit 1; }
    FROM_FILE[$key]="$value"
  done < "$CONFIG"
  echo "Settings file: $CONFIG"
elif [[ -n "${EMAIL_INTAKE_CONFIG:-}" ]]; then
  echo "EMAIL_INTAKE_CONFIG names $CONFIG, which does not exist" >&2; exit 1
fi
setting() {  # $1 name  $2 default
  if [[ -n "${!1:-}" ]]; then printf '%s' "${!1}"
  elif [[ -n "${FROM_FILE[$1]:-}" ]]; then printf '%s' "${FROM_FILE[$1]}"
  else printf '%s' "${2:-}"; fi
}

RG="rg-$NAME"
API="api-$NAME"
POLLER="job-email-$NAME"
SUB_ID="$(az account show --query id -o tsv)"
SUB_SHORT="$(tr -d '-' <<<"$SUB_ID" | cut -c1-6)"
SECRET_NAME="serviceledger-gmail-oauth"    # the name enroll_gmail_oauth.py writes
APP_SECRET="email-gmail-oauth"             # the Container Apps secret that refers to it

ADDRESS="$(setting EMAIL_INTAKE_ADDRESS)"
VAULT="$(setting KEY_VAULT "kv-$NAME-$SUB_SHORT")"; VAULT="${VAULT:0:24}"; VAULT="${VAULT%-}"
REPORT_URL="$(setting EMAIL_REPORT_BASE_URL)"
UNSUB_URL="$(setting EMAIL_UNSUBSCRIBE_BASE_URL)"
AUTHSERV="$(setting EMAIL_TRUSTED_AUTHSERV_ID mx.google.com)"
CRON="$(setting POLLER_CRON "* * * * *")"

az extension add --name containerapp --upgrade -y >/dev/null
az containerapp show -g "$RG" -n "$API" -o none 2>/dev/null \
  || { echo "$API not found in $RG. Run deploy.sh first." >&2; exit 1; }
WORKER_JOB_ID=""
if az containerapp job show -g "$RG" -n "job-worker-$NAME" -o none 2>/dev/null; then
  WORKER_JOB_ID="$(az containerapp job show -g "$RG" -n "job-worker-$NAME" --query id -o tsv)"
fi
poller_exists() { az containerapp job show -g "$RG" -n "$POLLER" -o none 2>/dev/null; }

# ---- status -----------------------------------------------------------------------------
if [[ "$ACTION" == "status" ]]; then
  show_env() {  # $1 "app"|"job"  $2 name
    local cmd=(az containerapp show); [[ "$1" == "job" ]] && cmd=(az containerapp job show)
    "${cmd[@]}" -g "$RG" -n "$2" -o tsv --query "properties.template.containers[0].env[?((starts_with(name, 'EMAIL_') && name!='EMAIL_GMAIL_OAUTH' && name!='EMAIL_APP_PASSWORD') || name=='WORKER_TRIGGER')].[name, value, secretRef]" \
      | sed 's/^/     /'
  }
  echo "== $NAME (resource group $RG)"
  if az keyvault show -n "$VAULT" -o none 2>/dev/null; then
    versions="$(az keyvault secret list-versions --vault-name "$VAULT" -n "$SECRET_NAME" --query 'length(@)' -o tsv 2>/dev/null || echo "?")"
    echo "   Key Vault $VAULT: present; $SECRET_NAME versions: ${versions:-0} (? = could not read)"
  else
    echo "   Key Vault $VAULT: not found"
  fi
  echo "   API $API:"; show_env app "$API"
  if poller_exists; then
    echo "   Poller $POLLER: schedule '$(az containerapp job show -g "$RG" -n "$POLLER" --query properties.configuration.scheduleTriggerConfig.cronExpression -o tsv)'"
    api_image="$(az containerapp show -g "$RG" -n "$API" --query 'properties.template.containers[0].image' -o tsv)"
    job_image="$(az containerapp job show -g "$RG" -n "$POLLER" --query 'properties.template.containers[0].image' -o tsv)"
    [[ "$api_image" == "$job_image" ]] && echo "     same image as the API" || echo "     image differs from the API ($job_image vs $api_image): run apply or update.sh"
    show_env job "$POLLER"
    echo "     last runs:"
    az containerapp job execution list -g "$RG" -n "$POLLER" --query '[:3].[name, properties.status, properties.startTime]' -o tsv | sed 's/^/       /'
  else
    echo "   Poller $POLLER: not created"
  fi
  exit 0
fi

# ---- off --------------------------------------------------------------------------------
STAMP="$(date -u +%Y%m%d%H%M%S)"
if [[ "$ACTION" == "off" ]]; then
  echo "== Turning email intake off on $API"
  az containerapp update -g "$RG" -n "$API" --set-env-vars EMAIL_INTAKE_ENABLED=false SECRETS_CHANGED_AT="$STAMP" -o none
  if poller_exists; then
    echo "== Turning email intake off on $POLLER (it keeps its schedule and exits at once on each run)"
    az containerapp job update -g "$RG" -n "$POLLER" --set-env-vars EMAIL_INTAKE_ENABLED=false -o none
  fi
  echo "Email intake is off on $NAME. The secrets, identities and job are kept."
  exit 0
fi

# ---- apply ------------------------------------------------------------------------------
[[ -n "$ADDRESS" && "$ADDRESS" != "intake@example.invalid" ]] \
  || { echo "Set EMAIL_INTAKE_ADDRESS (the dedicated Gmail address) in $CONFIG or the environment." >&2; exit 1; }
[[ "$ADDRESS" =~ ^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$ ]] || { echo "EMAIL_INTAKE_ADDRESS does not look like an email address" >&2; exit 1; }
for url in "$REPORT_URL" "$UNSUB_URL"; do
  [[ -z "$url" || "$url" =~ ^https://[^[:space:]]+$ ]] || { echo "EMAIL_REPORT_BASE_URL and EMAIL_UNSUBSCRIBE_BASE_URL must be https:// addresses (or empty)" >&2; exit 1; }
done
[[ "$(wc -w <<<"$CRON")" -eq 5 ]] || { echo "POLLER_CRON must be a 5-field cron expression, e.g. '* * * * *'" >&2; exit 1; }

TMP="$(mktemp -d)"; chmod 700 "$TMP"; trap 'rm -rf "$TMP"' EXIT
DONE_LIST=()
did() { DONE_LIST+=("$1"); echo "   $1"; }

retry() {  # runs "$@" up to 8 times, 10 s apart (new identities take a while to replicate)
  for _ in $(seq 1 8); do "$@" 2>/dev/null && return 0; sleep 10; done
  "$@"   # last try shows the error
}

# Build the poller with intake off, using the same stock image/settings template
# in both credential modes. This function never needs Gmail credentials.
provision_poller() {
  # Keep installed job configuration untouched on native preparations.
  if [[ "$1" == "create-only" ]] && poller_exists; then
    echo "   Poller $POLLER already exists; no configuration changed."
    return
  fi
echo "== Poller job $POLLER (schedule '$CRON', UTC)"
# Everything the poller needs comes from the API as it runs now: image, registry, database, password, environment.
IMAGE="$(az containerapp show -g "$RG" -n "$API" --query 'properties.template.containers[0].image' -o tsv)"
ACR_SERVER="$(az containerapp show -g "$RG" -n "$API" --query 'properties.configuration.registries[0].server' -o tsv)"
ACR_NAME="${ACR_SERVER%%.*}"
ACR_USER="$(az acr credential show -n "$ACR_NAME" --query username -o tsv)"
ACR_PASS="$(az acr credential show -n "$ACR_NAME" --query 'passwords[0].value' -o tsv)"
DB_URL="$(az containerapp secret show -g "$RG" -n "$API" --secret-name database-url --query value -o tsv)"
SHARED_PASSWORD="$(az containerapp secret show -g "$RG" -n "$API" --secret-name shared-password --query value -o tsv)"
[[ -n "$DB_URL" && -n "$SHARED_PASSWORD" ]] || { echo "could not read database-url and shared-password from $API" >&2; exit 1; }
ENV_ID="$(az containerapp show -g "$RG" -n "$API" --query properties.managedEnvironmentId -o tsv)"
LOCATION="$(az containerapp show -g "$RG" -n "$API" --query location -o tsv)"
# The poller waits briefly for receipt details only when live Claude is on, so it follows the API.
LIVE="$(az containerapp show -g "$RG" -n "$API" --query "properties.template.containers[0].env[?name=='USE_LIVE_CLAUDE'].value | [0]" -o tsv)"
POLLER_ENV=("USE_LIVE_CLAUDE=${LIVE:-false}")
[[ -n "$WORKER_JOB_ID" ]] && POLLER_ENV+=(WORKER_TRIGGER=azure_job "AZURE_WORKER_JOB_ID=$WORKER_JOB_ID")

if poller_exists; then
  az containerapp job update -g "$RG" -n "$POLLER" --image "$IMAGE" --cron-expression "$CRON" -o none
  az containerapp job secret set -g "$RG" -n "$POLLER" \
    --secrets "database-url=$DB_URL" "shared-password=$SHARED_PASSWORD" "acr-password=$ACR_PASS" -o none
  did "$POLLER exists: moved to the API's image ($IMAGE) and schedule, database and password copied again"
else
  # Fresh job stays disabled until an operator configures and enables Gmail.
  cat > "$TMP/poller.yaml" <<YAML
location: $LOCATION
identity:
  type: SystemAssigned
properties:
  environmentId: $ENV_ID
  configuration:
    triggerType: Schedule
    scheduleTriggerConfig: { cronExpression: "$CRON", parallelism: 1, replicaCompletionCount: 1 }
    replicaTimeout: 600
    replicaRetryLimit: 0
    registries:
      - server: $ACR_SERVER
        username: $ACR_USER
        passwordSecretRef: acr-password
    secrets:
      - name: acr-password
        value: "$ACR_PASS"
      - name: database-url
        value: "$DB_URL"
      - name: shared-password
        value: "$SHARED_PASSWORD"
  template:
    containers:
      - name: poller
        image: $IMAGE
        command: ["python","-m","app.email_poller","--scheduled"]
        resources: { cpu: 0.5, memory: 1Gi }
        env:
          - { name: DATABASE_URL, secretRef: database-url }
          - { name: SHARED_PASSWORD, secretRef: shared-password }
          - { name: ATTACHMENT_STORAGE_DIR, value: /data/attachments }
          - { name: EMAIL_INTAKE_ENABLED, value: "false" }
        volumeMounts:
          - { volumeName: attachments, mountPath: /data }
    volumes:
      - name: attachments
        storageType: AzureFile
        storageName: attachments
YAML
  az containerapp job create -g "$RG" -n "$POLLER" --yaml "$TMP/poller.yaml" -o none
  rm -f "$TMP/poller.yaml"
  did "created $POLLER on the API's image ($IMAGE)"
fi
unset DB_URL SHARED_PASSWORD ACR_PASS
}


NATIVE_SECRET=sl-gmail-oauth
check_native_target() {
  local kind="$1" name="$2" ref_id
  local cmd=(az containerapp); [[ "$kind" == "job" ]] && cmd+=(job)
  ref_id="$("${cmd[@]}" secret list -g "$RG" -n "$name" --query "[?name=='$NATIVE_SECRET' && !keyVaultUrl].name | [0]" -o tsv)"
  [[ "$ref_id" == "$NATIVE_SECRET" ]] || {
    echo "$name has no native Gmail secret; use enroll_gmail_container_apps.py first." >&2
    return 1
  }
}
email_flag() {
  local kind="$1" name="$2"
  local cmd=(az containerapp); [[ "$kind" == "job" ]] && cmd+=(job)
  "${cmd[@]}" show -g "$RG" -n "$name" --query "properties.template.containers[0].env[?name=='EMAIL_INTAKE_ENABLED'].value | [0]" -o tsv
}
ensure_poller_worker_role() {
  if [[ -n "$WORKER_JOB_ID" ]]; then
    az containerapp job identity assign -g "$RG" -n "$POLLER" --system-assigned -o none
    local principal_id
    principal_id="$(az containerapp job show -g "$RG" -n "$POLLER" --query identity.principalId -o tsv)"
    retry az role assignment create --assignee-object-id "$principal_id" --assignee-principal-type ServicePrincipal \
      --role Contributor --scope "$WORKER_JOB_ID" -o none
  fi
}

if [[ "$ACTION" == prepare-native ]]; then
  provision_poller create-only
  echo "Ready for native Gmail enrollment. Existing poller settings were not altered."
  exit 0
fi
if [[ "$ACTION" == enable-native-api || "$ACTION" == enable-native-poller ]]; then
  poller_exists || { echo "Run $0 $NAME prepare-native first." >&2; exit 1; }
  check_native_target app "$API"
  check_native_target job "$POLLER"
  EMAIL_ENV=(EMAIL_INTAKE_ENABLED=true EMAIL_MAILBOX=gmail EMAIL_SENDER=gmail
             "EMAIL_INTAKE_ADDRESS=$ADDRESS" "EMAIL_TRUSTED_AUTHSERV_ID=$AUTHSERV"
             "EMAIL_GMAIL_OAUTH=secretref:$NATIVE_SECRET")
  # An explicit URL updates that value; empty values keep an existing native setup unchanged.
  if [[ -n "$REPORT_URL" ]]; then EMAIL_ENV+=("EMAIL_REPORT_BASE_URL=$REPORT_URL"); fi
  if [[ -n "$UNSUB_URL" ]]; then EMAIL_ENV+=("EMAIL_UNSUBSCRIBE_BASE_URL=$UNSUB_URL"); fi
  if [[ "$ACTION" == enable-native-api ]]; then
    [[ "$(email_flag job "$POLLER")" == "false" ]] || {
      echo "The poller must be explicitly disabled before enabling the API for manual checks." >&2; exit 1;
    }
    az containerapp update -g "$RG" -n "$API" --set-env-vars "${EMAIL_ENV[@]}" SECRETS_CHANGED_AT="$STAMP" -o none
    echo "API Gmail enabled. The poller remains off. Run the Admin manual acceptance check next."
  else
    [[ "$(email_flag app "$API")" == "true" ]] || {
      echo "Enable the API and complete the manual acceptance check first." >&2; exit 1;
    }
    api_ref="$(az containerapp show -g "$RG" -n "$API" --query "properties.template.containers[0].env[?name=='EMAIL_GMAIL_OAUTH'].secretRef | [0]" -o tsv)"
    api_address="$(az containerapp show -g "$RG" -n "$API" --query "properties.template.containers[0].env[?name=='EMAIL_INTAKE_ADDRESS'].value | [0]" -o tsv)"
    [[ "$api_ref" == "$NATIVE_SECRET" && "$api_address" == "$ADDRESS" ]] || {
      echo "The API is not using the native Gmail secret for the configured mailbox." >&2; exit 1;
    }
    ensure_poller_worker_role
    live="$(az containerapp show -g "$RG" -n "$API" --query "properties.template.containers[0].env[?name=='USE_LIVE_CLAUDE'].value | [0]" -o tsv)"
    image="$(az containerapp show -g "$RG" -n "$API" --query 'properties.template.containers[0].image' -o tsv)"
    poller_env=("USE_LIVE_CLAUDE=${live:-false}")
    [[ -n "$WORKER_JOB_ID" ]] && poller_env+=(WORKER_TRIGGER=azure_job "AZURE_WORKER_JOB_ID=$WORKER_JOB_ID")
    az containerapp job update -g "$RG" -n "$POLLER" --image "$image" --cron-expression "$CRON" \
      --set-env-vars "${EMAIL_ENV[@]}" "${poller_env[@]}" -o none
    echo "Scheduled Gmail poller configured. Verify a separate scheduled run in Admin."
  fi
  exit 0
fi

[[ "$VAULT" =~ ^[a-zA-Z][a-zA-Z0-9-]{1,22}[a-zA-Z0-9]$ ]] || { echo "KEY_VAULT '$VAULT' is not a valid vault name (3-24 letters, digits, hyphens)" >&2; exit 1; }
echo "== Key Vault $VAULT"
if az keyvault show -n "$VAULT" -o none 2>/dev/null; then
  did "Key Vault $VAULT exists; kept it"
else
  LOCATION="$(az group show -n "$RG" --query location -o tsv)"
  az keyvault create -g "$RG" -n "$VAULT" -l "$LOCATION" --enable-rbac-authorization true -o none
  did "created Key Vault $VAULT (RBAC mode) in $RG"
  ME="$(az ad signed-in-user show --query id -o tsv 2>/dev/null || true)"
  if [[ -n "$ME" ]]; then
    retry az role assignment create --assignee-object-id "$ME" --assignee-principal-type User \
      --role "Key Vault Secrets Officer" --scope "$(az keyvault show -n "$VAULT" --query id -o tsv)" -o none
    did "gave you Key Vault Secrets Officer on $VAULT (so enrollment can write the secret)"
  else
    echo "   Could not read your user id; give yourself 'Key Vault Secrets Officer' on $VAULT before enrolling." >&2
  fi
fi
VAULT_ID="$(az keyvault show -n "$VAULT" --query id -o tsv)"
VAULT_RBAC="$(az keyvault show -n "$VAULT" --query properties.enableRbacAuthorization -o tsv)"
VAULT_URI="$(az keyvault show -n "$VAULT" --query properties.vaultUri -o tsv)"; VAULT_URI="${VAULT_URI%/}"
SECRET_URI="$VAULT_URI/secrets/$SECRET_NAME"     # no version: the newest one is used

echo "== Gmail credential ($SECRET_NAME)"
VERSIONS="$(az keyvault secret list-versions --vault-name "$VAULT" -n "$SECRET_NAME" --query 'length(@)' -o tsv 2>/dev/null || echo 0)"
if [[ "${VERSIONS:-0}" == "0" ]]; then
  cat >&2 <<ENROLL

The Gmail credential is not in $VAULT yet (or this machine cannot read the vault's secrets).
Enroll the mailbox once, on a machine with a browser, from the repository root (README,
"Authorize the mailbox for Azure", explains the Google OAuth client JSON):

  python deploy/azure/enroll_gmail_oauth.py --client-json <path-to-client-json> --mailbox $ADDRESS --vault $VAULT

Then run this script again. (A new vault can take a minute or two before your role lets you write.)
ENROLL
  exit 2
fi
did "$SECRET_NAME found in $VAULT ($VERSIONS version(s); the newest is used)"

grant_secret_read() {  # $1 principal id  $2 what
  if [[ "$VAULT_RBAC" == "true" ]]; then
    retry az role assignment create --assignee-object-id "$1" --assignee-principal-type ServicePrincipal \
      --role "Key Vault Secrets User" --scope "$VAULT_ID/secrets/$SECRET_NAME" -o none
    did "$2 may read $SECRET_NAME (Key Vault Secrets User on that secret only)"
  else
    retry az keyvault set-policy -n "$VAULT" --object-id "$1" --secret-permissions get -o none
    did "$2 may read secrets in $VAULT (access policy: get)"
  fi
}

# The email settings, the same on the API and the poller. Empty optional ones are removed.
EMAIL_ENV=(EMAIL_INTAKE_ENABLED=true EMAIL_MAILBOX=gmail EMAIL_SENDER=gmail
           "EMAIL_INTAKE_ADDRESS=$ADDRESS" "EMAIL_TRUSTED_AUTHSERV_ID=$AUTHSERV"
           "EMAIL_GMAIL_OAUTH=secretref:$APP_SECRET")
EMAIL_REMOVE=()
if [[ -n "$REPORT_URL" ]]; then EMAIL_ENV+=("EMAIL_REPORT_BASE_URL=$REPORT_URL"); else EMAIL_REMOVE+=(EMAIL_REPORT_BASE_URL); fi
if [[ -n "$UNSUB_URL" ]]; then EMAIL_ENV+=("EMAIL_UNSUBSCRIBE_BASE_URL=$UNSUB_URL"); else EMAIL_REMOVE+=(EMAIL_UNSUBSCRIBE_BASE_URL); fi
KV_SECRET="$APP_SECRET=keyvaultref:$SECRET_URI,identityref:system"

echo "== API $API"
az containerapp identity assign -g "$RG" -n "$API" --system-assigned -o none
API_PRINCIPAL="$(az containerapp show -g "$RG" -n "$API" --query identity.principalId -o tsv)"
did "$API has a system-assigned identity"
grant_secret_read "$API_PRINCIPAL" "$API"
# The role can take a few minutes to apply; Container Apps checks the reference when the secret is set.
retry az containerapp secret set -g "$RG" -n "$API" --secrets "$KV_SECRET" -o none
did "$API secret $APP_SECRET refers to $SECRET_NAME in $VAULT"
if [[ ${#EMAIL_REMOVE[@]} -gt 0 ]]; then
  az containerapp update -g "$RG" -n "$API" --remove-env-vars "${EMAIL_REMOVE[@]}" -o none 2>/dev/null || true
fi
az containerapp update -g "$RG" -n "$API" --set-env-vars "${EMAIL_ENV[@]}" SECRETS_CHANGED_AT="$STAMP" -o none
did "$API email settings set (new revision)"

provision_poller legacy-update

az containerapp job identity assign -g "$RG" -n "$POLLER" --system-assigned -o none
POLLER_PRINCIPAL="$(az containerapp job show -g "$RG" -n "$POLLER" --query identity.principalId -o tsv)"
did "$POLLER has a system-assigned identity"
grant_secret_read "$POLLER_PRINCIPAL" "$POLLER"
if [[ -n "$WORKER_JOB_ID" ]]; then
  retry az role assignment create --assignee-object-id "$POLLER_PRINCIPAL" --assignee-principal-type ServicePrincipal \
    --role Contributor --scope "$WORKER_JOB_ID" -o none
  did "$POLLER may start job-worker-$NAME (Contributor on that one job), so mailed reports are read at once"
fi
retry az containerapp job secret set -g "$RG" -n "$POLLER" --secrets "$KV_SECRET" -o none
did "$POLLER secret $APP_SECRET refers to $SECRET_NAME in $VAULT"
if [[ ${#EMAIL_REMOVE[@]} -gt 0 ]]; then
  az containerapp job update -g "$RG" -n "$POLLER" --remove-env-vars "${EMAIL_REMOVE[@]}" -o none 2>/dev/null || true
fi
az containerapp job update -g "$RG" -n "$POLLER" --set-env-vars "${EMAIL_ENV[@]}" "${POLLER_ENV[@]}" -o none
did "$POLLER email settings set"

echo
echo "Done. What this run did on $NAME:"
for line in "${DONE_LIST[@]}"; do echo "  - $line"; done
cat <<NEXT

Next, in the app (Admin, Email intake):
  1. Make sure no other environment polls $ADDRESS (on an old one: ./deploy/azure/setup-email-intake.sh <old-name> off).
  2. Press "Check for new mail" once, then turn on automatic polling under "Edit schedule".
  3. Run the live Gmail acceptance check (docs/features/email-intake/DEMO.md).
Check the poller: ./deploy/azure/setup-email-intake.sh $NAME status
  or:             az containerapp job execution list -g $RG -n $POLLER -o table
set-secrets.sh, pause.sh, resume.sh and restore.sh handle the poller from now on.
NEXT
