#!/usr/bin/env bash
# Drive one launched verification run through every mapped feature, capture the
# evidence (SearXNG HTTP responses + fake-Serper wire log), and assert the
# documented plugin contract. Does NOT clean up; run scripts/cleanup.sh after.
set -uo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: drive.sh <run-id>" >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${SKILL_DIR}/../../.." && pwd)"
RUN_ID="$1"
ARTIFACTS_DIR="${REPO_ROOT}/.artifacts/verify-searxng-serper/${RUN_ID}"

if [[ ! -f "${ARTIFACTS_DIR}/run.env" ]]; then
  echo "FATAL: ${ARTIFACTS_DIR}/run.env not found (launch first)" >&2
  exit 1
fi
# shellcheck source=/dev/null
source "${ARTIFACTS_DIR}/run.env"

step() { echo "==> $*"; }

step "S1: /config exposes the plugin"
curl -kfsS "${BASE_URL}/config" -o "${ARTIFACTS_DIR}/config.json"

step "S2: web search page 1 (fresh key ring: failover 403 -> 429 -> 200)"
curl -kfsS "${BASE_URL}/search?q=probe-failover-p1&categories=general&format=json" \
  -o "${ARTIFACTS_DIR}/web-search-p1.json"

step "S3: web search page 2 while failed keys are cooling (strict skip + 1-based page)"
curl -kfsS "${BASE_URL}/search?q=probe-pageno2&categories=general&pageno=2&format=json" \
  -o "${ARTIFACTS_DIR}/web-search-p2.json"

step "S4: image search (Serper /images backend, field mapping)"
curl -kfsS "${BASE_URL}/search?q=probe-images&categories=images&format=json" \
  -o "${ARTIFACTS_DIR}/image-search.json"

step "S6: locale split (hl takes the language, gl takes the region)"
curl -kfsS "${BASE_URL}/search?q=probe-locale-dech&categories=general&language=de-CH&format=json" \
  -o "${ARTIFACTS_DIR}/locale-dech.json"
curl -kfsS "${BASE_URL}/search?q=probe-locale-frfr&categories=general&language=fr-FR&format=json" \
  -o "${ARTIFACTS_DIR}/locale-frfr.json"

step "S7: time_range forwarded as Serper's tbs parameter"
curl -kfsS "${BASE_URL}/search?q=probe-tbs-month&categories=general&time_range=month&format=json" \
  -o "${ARTIFACTS_DIR}/timerange-month.json"
curl -kfsS "${BASE_URL}/search?q=probe-tbs-day&categories=general&time_range=day&format=json" \
  -o "${ARTIFACTS_DIR}/timerange-day.json"

step "S8: SafeSearch 1/2 still reaches Serper (general + images, no provider param)"
curl -kfsS "${BASE_URL}/search?q=probe-safesearch-1&categories=general&safesearch=1&format=json" \
  -o "${ARTIFACTS_DIR}/safesearch-1.json"
curl -kfsS "${BASE_URL}/search?q=probe-safesearch-2&categories=general&safesearch=2&format=json" \
  -o "${ARTIFACTS_DIR}/safesearch-2.json"
curl -kfsS "${BASE_URL}/search?q=probe-safesearch-images-1&categories=images&safesearch=1&format=json" \
  -o "${ARTIFACTS_DIR}/safesearch-images-1.json"
curl -kfsS "${BASE_URL}/search?q=probe-safesearch-images-2&categories=images&safesearch=2&format=json" \
  -o "${ARTIFACTS_DIR}/safesearch-images-2.json"

step "S9: HTML rendering"
curl -kfsS "${BASE_URL}/search?q=probe-html&categories=general" \
  -o "${ARTIFACTS_DIR}/web-search.html"

step "capturing the fake-Serper wire log and container logs"
curl -kfsS "${FAKE_URL}/__requests" -o "${ARTIFACTS_DIR}/fake-server-requests.json"
docker logs "${APP_CONTAINER}" > "${ARTIFACTS_DIR}/searxng-app.log" 2>&1

step "asserting the captured evidence"
python3 "${SCRIPT_DIR}/drive_checks.py" "${ARTIFACTS_DIR}"
