#!/usr/bin/env bash
# Tear down one verification run: removes ONLY the run's container and its
# /tmp scratch directory. Evidence in .artifacts/ is preserved.
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: cleanup.sh <run-id>" >&2
  exit 2
fi

RUN_ID="$1"
if [[ ! "${RUN_ID}" =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$ ]]; then
  echo "Invalid run ID" >&2
  exit 2
fi
APP_CONTAINER="verify-sxng-serper-app-${RUN_ID}"
SCRATCH_DIR="/tmp/verify-searxng-serper-${RUN_ID}"

if [[ -s "${SCRATCH_DIR}/container.id" ]]; then
  docker rm -f "$(<"${SCRATCH_DIR}/container.id")" >/dev/null
fi
rm -rf -- "${SCRATCH_DIR}"

echo "Cleaned up run ${RUN_ID} (container ${APP_CONTAINER}, ${SCRATCH_DIR})."
echo "Preserved evidence at $(pwd -P 2>/dev/null)/.artifacts/verify-searxng-serper/${RUN_ID}/"
