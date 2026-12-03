#!/usr/bin/env bash
# Read-only health check for a launched verification run. Run this before
# driving features or whenever a probe behaves unexpectedly.
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: doctor.sh <run-id>" >&2
  exit 2
fi

RUN_ID="$1"
RUN_ENV="/tmp/verify-searxng-serper-${RUN_ID}/run.env"
ARTIFACT_RUN_ENV=".artifacts/verify-searxng-serper/${RUN_ID}/run.env"

if [[ -f "${RUN_ENV}" ]]; then
  source "${RUN_ENV}"
elif [[ -f "${ARTIFACT_RUN_ENV}" ]]; then
  source "${ARTIFACT_RUN_ENV}"
else
  echo "FAIL: run metadata not found at ${RUN_ENV}" >&2
  exit 1
fi

FAILURES=0
check() {
  local label="$1"
  shift
  if "$@"; then
    echo "PASS: ${label}"
  else
    echo "FAIL: ${label}" >&2
    FAILURES=$((FAILURES + 1))
  fi
}

check_app_running() {
  [[ "$(docker inspect -f '{{.State.Running}}' "${APP_CONTAINER}" 2>/dev/null || echo false)" == "true" ]]
}

check_healthz() {
  [[ "$(curl -fsS "${BASE_URL}/healthz" 2>/dev/null || true)" == "OK" ]]
}

check_fake_server() {
  [[ "$(curl -kfsS "${FAKE_URL}/__healthz" 2>/dev/null || true)" == "OK" ]]
}

check_plugin_config() {
  curl -fsS "${BASE_URL}/config" 2>/dev/null | python3 -c '
import json, sys
data = json.load(sys.stdin)
plugins = {p.get("name"): p.get("enabled") for p in data.get("plugins", [])}
sys.exit(0 if plugins.get("serper") is True else 1)
'
}

check_shim_active() {
  # The sitecustomize shim logs one line when it overrides BASE_URL. Capture
  # first: `docker logs | grep -q` under pipefail fails when grep exits early.
  local logs
  logs="$(docker logs "${APP_CONTAINER}" 2>&1 || true)"
  printf '%s\n' "${logs}" | grep -q "shim overrode"
}

check_app_logs_clean() {
  local logs
  logs="$(docker logs "${APP_CONTAINER}" 2>&1 || true)"
  if printf '%s\n' "${logs}" | grep -qE "ModuleNotFoundError: No module named 'searxng_serper'|Serper plugin disabled"; then
    return 1
  fi
  return 0
}

echo "Doctor check for RUN_ID=${RUN_ID} (${BASE_URL})"
echo "Image digest: ${IMAGE_DIGEST}"

check "app container running (${APP_CONTAINER})" check_app_running
check "GET ${BASE_URL}/healthz returns OK" check_healthz
check "GET ${FAKE_URL}/__healthz returns OK (fake Serper up)" check_fake_server
check "GET ${BASE_URL}/config reports serper plugin enabled=true" check_plugin_config
check "BASE_URL override shim active (rewrote searxng_serper.serper)" check_shim_active
check "app container logs have no plugin startup errors" check_app_logs_clean

if [[ "${FAILURES}" -gt 0 ]]; then
  exit 1
fi
