#!/usr/bin/env bash
# AI26 Finnish/Swedish AI news collection (#553): one bounded poll, every two hours.
#
# Separate from run_ai26_laskin_collect.sh on purpose:
#   * the hourly rotation's tick budget is sized for feeds and web children, not for five publisher
#     article fetches;
#   * the issue asks for two hours, so an hourly wrapper would poll twice as often as specified;
#   * a failing news poll must not consume the hourly collection lock, or a publisher redesign would
#     stop the whole AI26 pipeline.
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
ENV_FILE=${LACLAUGPT_ENV_FILE:-"$ROOT_DIR/.env"}
LOCK_FILE=${LACLAUGPT_AI26_NEWS_LOCK:-"$ROOT_DIR/data/tmp/ai26-news-fi-sv.lock"}
LOG_DIR=${LACLAUGPT_AI26_NEWS_LOG_DIR:-"$ROOT_DIR/data/logs"}
LIMIT=${LACLAUGPT_AI26_NEWS_LIMIT:-5}

mkdir -p "$ROOT_DIR/data/tmp" "$LOG_DIR"
[[ -f "$ENV_FILE" ]] || { echo "missing env file: $ENV_FILE" >&2; exit 2; }

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "[$(date -Iseconds)] AI26 news poll skipped: another poll holds $LOCK_FILE" >&2
  exit 0
fi

ARGS=(--apply --limit "$LIMIT")
if [[ "${LACLAUGPT_AI26_NEWS_TRANSLATE:-1}" == "0" ]]; then
  ARGS+=(--no-translate)
fi

STAMP=$(date +%Y%m%dT%H%M%S)
RUN_LOG="$LOG_DIR/ai26-news-fi-sv-$STAMP.jsonl"

echo "[$(date -Iseconds)] AI26 news collection start limit=$LIMIT" >&2
set +e
PYTHONPATH="$ROOT_DIR/src" "$ROOT_DIR/.venv/bin/python" "$ROOT_DIR/scripts/collect_news_fi_sv.py" \
  "${ARGS[@]}" --json >"$RUN_LOG" 2>>"$LOG_DIR/ai26-news-fi-sv.log"
status=$?
set -e
echo "[$(date -Iseconds)] AI26 news collection end runner_status=$status (report: $RUN_LOG)" >&2
exit "$status"
