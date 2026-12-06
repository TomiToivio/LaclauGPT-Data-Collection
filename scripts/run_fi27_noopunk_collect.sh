#!/usr/bin/env bash
# FI27 non-browser collection on NooPunk (issue #614).
#
# One bounded, flock-protected cycle: poll the FI27 source manifest, write canonical
# records into the shared MongoDB (`fi27__records`) through the same distributed
# sink the RSS worker already uses. No study-specific fork: this is the standard
# `laclaugpt-server-rss` worker pointed at FI27's private configuration.
#
# The Firefox/browser half of FI27 is a separate capture backend on port 8766; this
# script never touches the browser, so a browser failure cannot stop news/party
# RSS collection and vice versa.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
ENV_FILE=${LACLAUGPT_ENV_FILE:-"$ROOT/data/config/fi27-noopunk.env"}
LOCK_FILE=${LACLAUGPT_FI27_COLLECT_LOCK:-"$ROOT/data/tmp/fi27-noopunk-collect.lock"}

mkdir -p "$ROOT/data/logs" "$ROOT/data/tmp" "$ROOT/data/fi27"
[[ -f "$ENV_FILE" ]] || { echo "missing FI27 runtime env: $ENV_FILE" >&2; exit 2; }

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

# Provenance: an agent- or cron-triggered run says so; a wrapper override wins.
export LACLAUGPT_PROJECT_ID=${LACLAUGPT_PROJECT_ID:-fi27}
export LACLAUGPT_EXECUTION=${LACLAUGPT_EXECUTION:-cron}
export LACLAUGPT_CALLER=${LACLAUGPT_CALLER:-cron}
export LACLAUGPT_RUN_ID=${LACLAUGPT_RUN_ID:-"fi27-noopunk-$(date -u +%Y%m%dT%H%M%SZ)"}

STUDY_CONFIG=${LACLAUGPT_STUDY_CONFIG:?FI27 study config is not configured}
SOURCE_MANIFEST=${LACLAUGPT_SOURCE_MANIFEST:?FI27 source manifest is not configured}
[[ -f "$STUDY_CONFIG" ]] || { echo "missing FI27 study config: $STUDY_CONFIG" >&2; exit 2; }
[[ -f "$SOURCE_MANIFEST" ]] || { echo "missing FI27 source manifest: $SOURCE_MANIFEST" >&2; exit 2; }

command -v flock >/dev/null 2>&1 || { echo "flock is required" >&2; exit 2; }
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "FI27 collection already running; exiting cleanly" >&2
  exit 0
fi

cd "$ROOT"
echo "[$(date -Is)] FI27 NooPunk collection start run_id=$LACLAUGPT_RUN_ID"
exec "$ROOT/.venv/bin/laclaugpt-server-rss" \
  --study-config "$STUDY_CONFIG" \
  --source-manifest "$SOURCE_MANIFEST" \
  --collection-id fi27 \
  --worker-id "noopunk-$(hostname -s)" \
  --max-feeds "${LACLAUGPT_FI27_MAX_FEEDS:-12}" \
  --per-feed-limit "${LACLAUGPT_FI27_PER_FEED_LIMIT:-5}" \
  --limit "${LACLAUGPT_FI27_BATCH_LIMIT:-60}" \
  --json
