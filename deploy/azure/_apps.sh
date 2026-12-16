# Stopping and starting the API and worker apps, and holding the email poller (sourced, not run; needs RG and NAME set).
# Container Apps has real stop and start operations: a stopped app runs no copies and
# does not wake on a request. The CLI has no command for them, so they go through az rest.

APP_API_VERSION="2024-03-01"

app_action() {  # $1 app  $2 stop|start
  local id; id="$(az containerapp show -g "$RG" -n "$1" --query id -o tsv)"
  az rest --method post --url "https://management.azure.com${id}/$2?api-version=$APP_API_VERSION" -o none
}

app_status() {  # $1 app; prints Running, Stopped, or a transition state
  az containerapp show -g "$RG" -n "$1" --query properties.runningStatus -o tsv 2>/dev/null || true
}

wait_app_status() {  # $1 app  $2 Stopped|Running; returns 1 if it is not reached in 5 minutes
  local status=""
  for _ in $(seq 1 30); do
    status="$(app_status "$1")"
    [[ "$status" == "$2" ]] && return 0
    sleep 10
  done
  echo "   $1 is '${status:-unknown}', not $2, after 5 minutes" >&2
  return 1
}

deployed_apps() {  # prints the apps that exist: the API, and the worker app unless the worker runs as jobs (WORKER_MODE=job)
  echo "api-$NAME"
  if az containerapp show -g "$RG" -n "worker-$NAME" -o none 2>/dev/null; then echo "worker-$NAME"; fi
}

# The email poller job job-email-<name> (setup-email-intake.sh), when there is one. A scheduled job cannot be
# switched off, so holding it keeps its real schedule in the job's PAUSED_CRON setting and moves it to once a year;
# releasing puts the kept schedule back. Both are safe to run twice.
POLLER_HOLD_CRON="0 0 1 1 *"

poller_exists() { az containerapp job show -g "$RG" -n "job-email-$NAME" -o none 2>/dev/null; }

poller_held_cron() {  # prints the schedule kept by hold_poller, nothing if the poller is not held
  az containerapp job show -g "$RG" -n "job-email-$NAME" -o tsv \
    --query "properties.template.containers[0].env[?name=='PAUSED_CRON'].value | [0]" 2>/dev/null || true
}

hold_poller() {  # holds the schedule and stops runs in progress; returns 1 if it could not
  local job="job-email-$NAME" held cron
  held="$(poller_held_cron)"
  cron="$(az containerapp job show -g "$RG" -n "$job" --query properties.configuration.scheduleTriggerConfig.cronExpression -o tsv)" || return 1
  if [[ -n "$held" ]]; then
    # Already held. setup-email-intake.sh apply may have set a schedule since, so make sure it is the yearly one.
    if [[ "$cron" != "$POLLER_HOLD_CRON" ]]; then
      az containerapp job update -g "$RG" -n "$job" --cron-expression "$POLLER_HOLD_CRON" -o none || return 1
    fi
    echo "   $job: schedule already held ('$held' kept)"
  else
    # An empty or yearly schedule here means it could not be read or is held already: never keep that as the real one.
    if [[ -z "$cron" || "$cron" == "$POLLER_HOLD_CRON" ]]; then
      echo "   $job: could not read its real schedule (got '$cron'); not holding it" >&2; return 1
    fi
    az containerapp job update -g "$RG" -n "$job" --set-env-vars "PAUSED_CRON=$cron" --cron-expression "$POLLER_HOLD_CRON" -o none || return 1
    echo "   $job: schedule '$cron' held (it now runs once a year)"
  fi
  az containerapp job stop -g "$RG" -n "$job" -o none 2>/dev/null || true
}

release_poller() {  # puts the kept schedule back; the setting goes only after the schedule is back; returns 1 if it could not
  local job="job-email-$NAME" cron
  cron="$(poller_held_cron)"
  if [[ -z "$cron" ]]; then echo "   $job: schedule not held, left as it is"; return 0; fi
  az containerapp job update -g "$RG" -n "$job" --cron-expression "$cron" -o none || return 1
  az containerapp job update -g "$RG" -n "$job" --remove-env-vars PAUSED_CRON -o none || return 1
  echo "   $job: schedule '$cron' back"
}
