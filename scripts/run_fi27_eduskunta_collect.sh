#!/usr/bin/env bash
# FI27 parliamentary (Eduskunta) collection cycle on NooPunk (issue #614).
#
# One bounded, flock-protected cycle: query the open Eduskunta quick-search API
# for a rotating slice of the FI27 codebook's Finnish discovery terms and write
# new plenary speeches into the shared MongoDB (`fi27__records`) through the same
# distributed sink the RSS worker uses. The collector itself is the existing
# `collectors/eduskunta.py`; this script only schedules it.
#
# The API needs no credentials and is read-only: an outage degrades to a partial
# cycle in the log, never to a stalled timer.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
ENV_FILE=${LACLAUGPT_ENV_FILE:-"$ROOT/data/config/fi27-noopunk.env"}
LOCK_FILE=${LACLAUGPT_FI27_EDUSKUNTA_LOCK:-"$ROOT/data/tmp/fi27-eduskunta.lock"}

mkdir -p "$ROOT/data/logs" "$ROOT/data/tmp"
[[ -f "$ENV_FILE" ]] || { echo "missing FI27 runtime env: $ENV_FILE" >&2; exit 2; }

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

export LACLAUGPT_PROJECT_ID=${LACLAUGPT_PROJECT_ID:-fi27}
export LACLAUGPT_EXECUTION=${LACLAUGPT_EXECUTION:-systemd}
export LACLAUGPT_CALLER=${LACLAUGPT_CALLER:-systemd-timer}
export LACLAUGPT_RUN_ID=${LACLAUGPT_RUN_ID:-"fi27-eduskunta-$(date -u +%Y%m%dT%H%M%SZ)"}

STUDY_CONFIG=${LACLAUGPT_STUDY_CONFIG:?FI27 study config is not configured}
[[ -f "$STUDY_CONFIG" ]] || { echo "missing FI27 study config: $STUDY_CONFIG" >&2; exit 2; }
CODEBOOK=${LACLAUGPT_FI27_CODEBOOK:-"$ROOT/configs/studies/fi27.collection-codebook.yaml"}
[[ -f "$CODEBOOK" ]] || { echo "missing FI27 collection codebook: $CODEBOOK" >&2; exit 2; }

command -v flock >/dev/null 2>&1 || { echo "flock is required" >&2; exit 2; }
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "FI27 Eduskunta collection already running; exiting cleanly" >&2
  exit 0
fi

cd "$ROOT"
echo "[$(date -Is)] FI27 Eduskunta cycle start run_id=$LACLAUGPT_RUN_ID"
exec "$ROOT/.venv/bin/python" -m laclaugpt_data_collection.fi27_eduskunta_cycle \
  --study-config "$STUDY_CONFIG" \
  --codebook "$CODEBOOK" \
  --collection-id "${LACLAUGPT_FI27_COLLECTION_ID:-fi27}" \
  --per-cycle-queries "${LACLAUGPT_FI27_EDUSKUNTA_QUERIES_PER_CYCLE:-3}" \
  --max-pages "${LACLAUGPT_FI27_EDUSKUNTA_MAX_PAGES:-3}" \
  --write-limit "${LACLAUGPT_FI27_EDUSKUNTA_WRITE_LIMIT:-60}"
