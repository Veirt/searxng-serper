#!/usr/bin/env bash
# Launch an isolated searxng/searxng:latest container for credential-free
# verification of searxng-serper. The plugin's BASE_URL is rewritten to a fake
# Serper server that runs INSIDE the container (loopback only), so no request
# can reach the real https://google.serper.dev.
#
# Prints RUN_ID / BASE_URL / FAKE_URL / ARTIFACTS_DIR / APP_CONTAINER and
# writes ${ARTIFACTS_DIR}/run.env for the other scripts.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${SKILL_DIR}/../../.." && pwd)"
IMAGE="searxng/searxng:latest"

RUN_ID="${RUN_ID:-$(date +%Y%m%d-%H%M%S)-$(python3 -c 'import secrets; print(secrets.token_hex(2))')}"
PULL_IMAGE=false
KEY_COOLDOWN="10.0"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --pull) PULL_IMAGE=true ;;
    --key-cooldown) KEY_COOLDOWN="$2"; shift ;;
    --run-id) RUN_ID="$2"; shift ;;
    -h|--help)
      grep '^#' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

if [[ ! "${RUN_ID}" =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$ ]]; then
  echo "Invalid run ID" >&2
  exit 2
fi

SCRATCH_DIR="/tmp/verify-searxng-serper-${RUN_ID}"
ARTIFACTS_DIR="${REPO_ROOT}/.artifacts/verify-searxng-serper/${RUN_ID}"
APP_CONTAINER="verify-sxng-serper-app-${RUN_ID}"
FAKE_CONTAINER_PORT="9700"

if [[ ! "${KEY_COOLDOWN}" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
  echo "Invalid --key-cooldown '${KEY_COOLDOWN}'; expected a non-negative number" >&2
  exit 2
fi

# Reject an existing run BEFORE the cleanup trap exists, so a duplicate run id
# can never remove a prior run's container or scratch state.
if docker container inspect "${APP_CONTAINER}" >/dev/null 2>&1; then
  echo "FATAL: container ${APP_CONTAINER} already exists; choose another --run-id" >&2
  exit 1
fi
if ! (umask 077; mkdir "${SCRATCH_DIR}"); then
  echo "FATAL: cannot reserve scratch dir ${SCRATCH_DIR}; choose another --run-id" >&2
  exit 1
fi

LAUNCH_OK=false
cleanup_failed_launch() {
  if [[ "${LAUNCH_OK}" != true ]]; then
    if [[ -s "${SCRATCH_DIR}/container.id" ]]; then
      docker rm -f "$(<"${SCRATCH_DIR}/container.id")" >/dev/null 2>&1 || true
    fi
    rm -rf -- "${SCRATCH_DIR}"
  fi
}
trap cleanup_failed_launch EXIT

if [[ ! -d "${REPO_ROOT}/src/searxng_serper" ]]; then
  echo "FATAL: ${REPO_ROOT}/src/searxng_serper is missing (plugin not built?)" >&2
  exit 1
fi

if [[ "${PULL_IMAGE}" == true ]]; then
  echo "Pulling ${IMAGE}..."
  docker pull "${IMAGE}" >/dev/null
fi
if ! docker image inspect "${IMAGE}" >/dev/null 2>&1; then
  echo "Image ${IMAGE} not available locally; rerun with --pull" >&2
  exit 1
fi
IMAGE_DIGEST="$(docker image inspect "${IMAGE}" --format '{{join .RepoDigests ","}}')"

mkdir -p "${SCRATCH_DIR}/etc" "${SCRATCH_DIR}/cache" "${ARTIFACTS_DIR}"
chmod 777 "${SCRATCH_DIR}/etc" "${SCRATCH_DIR}/cache"

# The fake Serper boundary must speak TLS: SearXNG's network layer builds its
# curl clients HTTPS-only (`enable_http: false` in searx.network initialize),
# so a plain-http BASE_URL fails with "Protocol http is disabled". A per-run CA
# signs a cert for 127.0.0.1 and the app trusts exactly that CA via
# outgoing.verify. Everything lives in the scratch dir and dies with cleanup.
openssl req -x509 -newkey rsa:2048 -sha256 -days 2 -nodes \
  -keyout "${SCRATCH_DIR}/etc/verify-ca.key" -out "${SCRATCH_DIR}/etc/verify-ca.pem" \
  -subj "/CN=verify-searxng-serper-ca-${RUN_ID}" >/dev/null 2>&1
openssl req -newkey rsa:2048 -sha256 -nodes \
  -keyout "${SCRATCH_DIR}/etc/verify-server.key" -out "${SCRATCH_DIR}/etc/verify-server.csr" \
  -subj "/CN=127.0.0.1" >/dev/null 2>&1
openssl x509 -req -sha256 -days 2 \
  -in "${SCRATCH_DIR}/etc/verify-server.csr" \
  -CA "${SCRATCH_DIR}/etc/verify-ca.pem" -CAkey "${SCRATCH_DIR}/etc/verify-ca.key" -CAcreateserial \
  -out "${SCRATCH_DIR}/etc/verify-server.pem" \
  -extfile <(printf 'subjectAltName=IP:127.0.0.1,DNS:localhost') >/dev/null 2>&1
rm -f "${SCRATCH_DIR}/etc/verify-server.csr" "${SCRATCH_DIR}/etc/verify-ca.srl"
chmod 644 "${SCRATCH_DIR}/etc/verify-ca.pem" "${SCRATCH_DIR}/etc/verify-server.pem" \
  "${SCRATCH_DIR}/etc/verify-ca.key" "${SCRATCH_DIR}/etc/verify-server.key"

# SearXNG settings: built-in engines stripped, dummy engines anchor the
# general/images categories, external plugin registered by dotted path, and the
# serper key pool holds obviously-fake keys so no real provider is reachable.
cat > "${SCRATCH_DIR}/etc/settings.yml" <<EOF
use_default_settings:
  engines:
    keep_only: []

server:
  secret_key: "$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  limiter: false
  public_instance: false
  image_proxy: false

search:
  formats:
    - html
    - json

outgoing:
  verify: /etc/searxng/verify-ca.pem

engines:
  - name: dummy-general
    engine: dummy
    categories: general
    shortcut: dg
    disabled: false
    paging: true
    safesearch: true
    time_range_support: true
    language_support: true
  - name: dummy-images
    engine: dummy
    categories: images
    shortcut: di
    disabled: false
    paging: true
    safesearch: true
    time_range_support: true
    language_support: true

plugins:
  searxng_serper.plugin.SXNGPlugin:
    active: true

serper:
  api_keys:
    - fake-key-403-invalid
    - fake-key-429-exhausted
    - fake-key-good
  key_cooldown: ${KEY_COOLDOWN}
  timeout: 10.0
EOF
chmod 644 "${SCRATCH_DIR}/etc/settings.yml"

APP_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"
FAKE_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"

docker run -d --cidfile "${SCRATCH_DIR}/container.id" --name "${APP_CONTAINER}" \
  -p "127.0.0.1:${APP_PORT}:8080" \
  -p "127.0.0.1:${FAKE_PORT}:9700" \
  -e "PYTHONPATH=/opt/verify-shim:/opt/searxng-serper" \
  -e "FAKE_SERPER_BASE_URL=https://127.0.0.1:9700" \
  -e "FAKE_SERPER_TLS_CERT=/etc/searxng/verify-server.pem" \
  -e "FAKE_SERPER_TLS_KEY=/etc/searxng/verify-server.key" \
  -v "${REPO_ROOT}/src:/opt/searxng-serper:ro" \
  -v "${SKILL_DIR}/shim:/opt/verify-shim:ro" \
  -v "${SCRATCH_DIR}/etc:/etc/searxng:rw" \
  -v "${SCRATCH_DIR}/cache:/var/cache/searxng:rw" \
  -v "${SCRATCH_DIR}/etc/verify-ca.pem:/usr/local/share/ca-certificates/verify-ca.crt:ro" \
  "${IMAGE}" >/dev/null

# Fake Serper server inside the same container (loopback only); it inherits
# FAKE_SERPER_PORT from the container environment. The run CA is mounted where
# the image entrypoint's update-ca-certificates picks it up, so the app's curl
# clients trust the fake TLS cert.
docker exec -d "${APP_CONTAINER}" python3 /opt/verify-shim/fake_serper.py

READY=false
for _ in $(seq 1 120); do
  if curl -fsS "http://127.0.0.1:${APP_PORT}/healthz" 2>/dev/null | grep -q '^OK$' \
     && curl -kfsS "https://127.0.0.1:${FAKE_PORT}/__healthz" 2>/dev/null | grep -q '^OK$' \
     && curl -fsS "http://127.0.0.1:${APP_PORT}/config" 2>/dev/null | python3 -c '
import json, sys
data = json.load(sys.stdin)
plugins = {p.get("name"): p.get("enabled") for p in data.get("plugins", [])}
sys.exit(0 if plugins.get("serper") is True else 1)
' 2>/dev/null; then
    READY=true
    break
  fi
  sleep 0.5
done

if [[ "${READY}" != true ]]; then
  echo "SearXNG failed readiness check for RUN_ID=${RUN_ID}." >&2
  docker logs "${APP_CONTAINER}" >&2 || true
  exit 1
fi

cat > "${ARTIFACTS_DIR}/run.env" <<EOF
RUN_ID=${RUN_ID}
BASE_URL=http://127.0.0.1:${APP_PORT}
FAKE_URL=https://127.0.0.1:${FAKE_PORT}
APP_CONTAINER=${APP_CONTAINER}
SCRATCH_DIR=${SCRATCH_DIR}
ARTIFACTS_DIR=${ARTIFACTS_DIR}
IMAGE=${IMAGE}
IMAGE_DIGEST=${IMAGE_DIGEST}
KEY_COOLDOWN=${KEY_COOLDOWN}
EOF

LAUNCH_OK=true
echo "RUN_ID=${RUN_ID}"
echo "BASE_URL=http://127.0.0.1:${APP_PORT}"
echo "FAKE_URL=https://127.0.0.1:${FAKE_PORT}"
echo "ARTIFACTS_DIR=${ARTIFACTS_DIR}"
echo "APP_CONTAINER=${APP_CONTAINER}"
