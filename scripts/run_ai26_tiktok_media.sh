#!/usr/bin/env bash
# AI26 TikTok multimodal pilot media recovery worker (#568).
#
# This is intentionally separate from scripts/run_ai26_localhost_media.sh:
# normal AI26 remains text-only (#450). The pilot wrapper is the one-minute
# recovery path for videos whose capture-time upload did not finish. It refuses
# to run unless the pilot and the distributed backends are explicit.
set -euo pipefail

if [[ "${LACLAUGPT_AI26_TIKTOK_PILOT:-0}" != "1" ]]; then
  echo "AI26 TikTok pilot disabled; normal AI26 remains text-only (#450)"
  exit 0
fi

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=scripts/ai26_runtime.sh
. "${ROOT}/scripts/ai26_runtime.sh"
ENV_FILE=${LACLAUGPT_ENV_FILE:-"$ROOT/data/config/ai26-localhost.env"}
STUDY_CONFIG=${LACLAUGPT_STUDY_CONFIG:-"$ROOT/data/config/ai26.yaml"}
DATA_ROOT=${LACLAUGPT_DATA_ROOT:-"$ROOT/data/ai26"}
LOCK_FILE=${LACLAUGPT_TIKTOK_MEDIA_LOCK:-"$ROOT/data/tmp/ai26-tiktok-media.lock"}
COLLECTION_ID=${LACLAUGPT_AI26_COLLECTION_ID:-ai26_tiktok_multimodal_test}

ai26_prepend_runtime_path
mkdir -p "$ROOT/data/logs" "$ROOT/data/tmp"
[[ -f "$ENV_FILE" ]] || { echo "missing runtime env: $ENV_FILE" >&2; exit 2; }
[[ -f "$STUDY_CONFIG" ]] || { echo "missing private study config: $STUDY_CONFIG" >&2; exit 2; }

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

if [[ "${LACLAUGPT_AI26_TIKTOK_PILOT:-0}" != "1" ]]; then
  echo "AI26 TikTok pilot flag is not 1; refusing multimodal media recovery"
  exit 0
fi

case "${LACLAUGPT_OBJECT_BACKEND:-}" in
  s3) ;;
  *) echo "AI26 TikTok pilot requires LACLAUGPT_OBJECT_BACKEND=s3" >&2; exit 2 ;;
esac
case "${LACLAUGPT_RECORD_BACKEND:-}" in
  auto|mongodb) ;;
  *) echo "AI26 TikTok pilot requires MongoDB record state" >&2; exit 2 ;;
esac
[[ -n "${LACLAUGPT_S3_BUCKET:-}" ]] || { echo "AI26 TikTok pilot requires LACLAUGPT_S3_BUCKET" >&2; exit 2; }

export LACLAUGPT_PROJECT_ID=ai26
export LACLAUGPT_PROFILE=${LACLAUGPT_PROFILE:-ai26-tiktok-pilot}
export LACLAUGPT_MACHINE=${LACLAUGPT_MACHINE:-laptop}
export LACLAUGPT_EXECUTION=cron
export LACLAUGPT_BROWSER=${LACLAUGPT_BROWSER:-firefox-local}
export LACLAUGPT_CALLER=cron
export LACLAUGPT_AI26_COLLECTION_ID="$COLLECTION_ID"

command -v flock >/dev/null 2>&1 || { echo "flock is required for cron locking" >&2; exit 2; }
ai26_require_commands laclaugpt-distributed-media || exit 2

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "AI26 TikTok media recovery already running; exiting cleanly" >&2
  exit 0
fi

cd "$ROOT"
exec laclaugpt-distributed-media \
  --study-config "$STUDY_CONFIG" \
  --data-root "$DATA_ROOT" \
  --collection-id "$COLLECTION_ID" \
  --workers "${LACLAUGPT_TIKTOK_MEDIA_WORKERS:-1}" \
  --limit "${LACLAUGPT_TIKTOK_MEDIA_BATCH_LIMIT:-10}" \
  --lock
