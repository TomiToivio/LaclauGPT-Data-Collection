#!/usr/bin/env bash
# Bounded AI26 TikTok pilot launcher for the #178 manual smoke test.
#
# It reuses the existing AI26 Firefox capture backend in pilot mode without
# touching the normal text-only service. Mongo and Allas credentials are read
# from the private FI27 runtime env and the local rclone config; they are written
# only to a 0600 temporary env file for the child process and never printed.
#
# The Firefox add-on defaults to 127.0.0.1:8765, so stop ai26-capture.service
# before starting this launcher on the default port. Restore the service after
# the manual test.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
FI27_ENV=${LACLAUGPT_FI27_ENV:-"$ROOT/data/config/fi27-noopunk.env"}
RCLONE_CONF=${RCLONE_CONFIG:-"$HOME/rclone-visible.conf"}
ALLAS_SECTION=${LACLAUGPT_ALLAS_SECTION:-s3allas}
SMOKE_STUDY=${LACLAUGPT_SMOKE_STUDY:-"$ROOT/data/config/ai26-tiktok-test.yaml"}
SMOKE_DATA_ROOT=${LACLAUGPT_SMOKE_DATA_ROOT:-"$ROOT/data/ai26-tiktok-test"}
SMOKE_PORT=${LACLAUGPT_SMOKE_PORT:-8765}
SMOKE_BUCKET=${LACLAUGPT_SMOKE_BUCKET:-LaclauGPT-AI26}

fail() { echo "$*" >&2; exit 2; }

[[ -f "$FI27_ENV" ]] || fail "missing private runtime env: $FI27_ENV"
[[ -f "$RCLONE_CONF" ]] || fail "missing rclone config: $RCLONE_CONF"
if [[ ! -f "$SMOKE_STUDY" && -f "$ROOT/examples/ai26_tiktok_test.study.yaml" ]]; then
  echo "No private study config at $SMOKE_STUDY; using examples/ai26_tiktok_test.study.yaml" >&2
  SMOKE_STUDY="$ROOT/examples/ai26_tiktok_test.study.yaml"
fi
[[ -f "$SMOKE_STUDY" ]] || fail "missing private study config: $SMOKE_STUDY"

set -a
# shellcheck disable=SC1090
. "$FI27_ENV"
set +a

[[ -n "${LACLAUGPT_MONGODB_URI:-}" ]] || fail "MongoDB URI missing from $FI27_ENV"

# Read only the Allas keys needed for the pilot; never echo them.
read -r ACCESS_KEY SECRET_KEY < <(python3 - "$RCLONE_CONF" "$ALLAS_SECTION" <<'PY'
import sys

path, target = sys.argv[1], sys.argv[2]
section = None
values = {}
with open(path, encoding="utf-8") as handle:
    for raw in handle:
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            continue
        if section == target and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
print(values.get("access_key_id", ""), values.get("secret_access_key", ""))
PY
)
[[ -n "$ACCESS_KEY" && -n "$SECRET_KEY" ]] || fail "Allas keys not found in [$ALLAS_SECTION] of $RCLONE_CONF"

WORK_ENV=$(mktemp)
chmod 600 "$WORK_ENV"
cleanup() { rm -f "$WORK_ENV"; }
trap cleanup EXIT

{
  printf 'LACLAUGPT_PROJECT_ID=ai26\n'
  printf 'LACLAUGPT_AI26_TIKTOK_PILOT=1\n'
  printf 'LACLAUGPT_AI26_COLLECTION_ID=ai26_tiktok_multimodal_test\n'
  printf 'LACLAUGPT_PROFILE=ai26-tiktok-test\n'
  printf 'LACLAUGPT_MACHINE=custom\n'
  printf 'LACLAUGPT_EXECUTION=cli\n'
  printf 'LACLAUGPT_BROWSER=firefox-local\n'
  printf 'LACLAUGPT_RECORD_BACKEND=mongodb\n'
  printf 'LACLAUGPT_OBJECT_BACKEND=s3\n'
  printf 'LACLAUGPT_MONGODB_URI=%q\n' "$LACLAUGPT_MONGODB_URI"
  printf 'LACLAUGPT_MONGODB_DATABASE=%q\n' "${LACLAUGPT_MONGODB_DATABASE:-spectacleScraper}"
  printf 'LACLAUGPT_S3_BUCKET=%q\n' "$SMOKE_BUCKET"
  printf 'LACLAUGPT_S3_ENDPOINT_URL=https://a3s.fi\n'
  printf 'LACLAUGPT_S3_PREFIX_ROOT=projects\n'
  printf 'LACLAUGPT_S3_ACCESS_KEY_ID=%q\n' "$ACCESS_KEY"
  printf 'LACLAUGPT_S3_SECRET_ACCESS_KEY=%q\n' "$SECRET_KEY"
  printf 'LACLAUGPT_CAPTURE_MEDIA_INLINE=true\n'
  printf 'LACLAUGPT_CAPTURE_MEDIA_MAX_BYTES=67108864\n'
  printf 'LACLAUGPT_BROWSER_HOST=127.0.0.1\n'
  printf 'LACLAUGPT_DATA_ROOT=%q\n' "$SMOKE_DATA_ROOT"
  printf 'LACLAUGPT_STUDY_CONFIG=%q\n' "$SMOKE_STUDY"
} > "$WORK_ENV"

echo "AI26 TikTok pilot: study=$SMOKE_STUDY data=$SMOKE_DATA_ROOT port=$SMOKE_PORT bucket=$SMOKE_BUCKET"
echo "Stop ai26-capture.service first if it owns port $SMOKE_PORT; restore it after the test."
LACLAUGPT_ENV_FILE="$WORK_ENV" LACLAUGPT_STUDY_CONFIG="$SMOKE_STUDY" \
  bash "$ROOT/scripts/start_ai26_x_capture.sh" start --port "$SMOKE_PORT" --data-root "$SMOKE_DATA_ROOT" "$@"
