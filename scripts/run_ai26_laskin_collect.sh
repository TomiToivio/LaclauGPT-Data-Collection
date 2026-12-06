#!/usr/bin/env bash
# AI26 non-browser collection on Laskin (cron-safe, one bounded cycle per call).
#
# One bounded Phase 1 cycle, no Firefox/browser/X collector, shared AI26
# MongoDB/Redis/S3 namespace, and flock overlap protection.
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
ENV_FILE=${LACLAUGPT_ENV_FILE:-"$ROOT_DIR/.env"}
STUDY_CONFIG=${LACLAUGPT_AI26_STUDY_CONFIG:-"$ROOT_DIR/data/config/ai26.yaml"}
SOURCE_MANIFEST=${LACLAUGPT_AI26_SOURCE_MANIFEST:-"$ROOT_DIR/data/config/ai26.sources.toml"}
# Issue #206: the audited plan the deployed manifest should track. Reported, never
# enforced -- a drift line in the cycle log makes a stale deployment visible.
TRACKED_PLAN=${LACLAUGPT_AI26_TRACKED_PLAN:-"$ROOT_DIR/configs/studies/ai26.sources.example.toml"}
LOCK_FILE=${LACLAUGPT_AI26_COLLECT_LOCK:-"$ROOT_DIR/data/tmp/ai26-laskin-collect.lock"}
# #552: consecutive-failure state, consumed by the daily maintenance reader.
HEALTH_FILE=${LACLAUGPT_AI26_COLLECT_HEALTH:-"$ROOT_DIR/data/status/ai26-laskin-collect.health.json"}
HEALTH_THRESHOLD=${LACLAUGPT_AI26_FAILURE_ALERT_THRESHOLD:-2}
HEALTH_STALE_HOURS=${LACLAUGPT_AI26_STALE_HOURS:-2.5}

mkdir -p "$ROOT_DIR/data/tmp" "$ROOT_DIR/data/logs"
[[ -f "$ENV_FILE" ]] || { echo "missing env file: $ENV_FILE" >&2; exit 2; }
[[ -f "$STUDY_CONFIG" ]] || { echo "missing study config: $STUDY_CONFIG" >&2; exit 2; }
[[ -f "$SOURCE_MANIFEST" ]] || { echo "missing source manifest: $SOURCE_MANIFEST" >&2; exit 2; }

CALLER_OVERRIDE=${LACLAUGPT_CALLER-}
EXECUTION_OVERRIDE=${LACLAUGPT_EXECUTION-}

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

# Explicit invocation metadata wins over defaults in .env. This lets Hermes run the
# same operational wrapper with LACLAUGPT_CALLER=hermes-agent and
# LACLAUGPT_EXECUTION=agent without the sourced file silently erasing provenance.
if [[ -n "$CALLER_OVERRIDE" ]]; then
  export LACLAUGPT_CALLER="$CALLER_OVERRIDE"
fi
if [[ -n "$EXECUTION_OVERRIDE" ]]; then
  export LACLAUGPT_EXECUTION="$EXECUTION_OVERRIDE"
fi

if [[ "${LACLAUGPT_BROWSER:-none}" != "none" ]]; then
  echo "refusing Laskin collection with LACLAUGPT_BROWSER=${LACLAUGPT_BROWSER}; browser collection is localhost-only" >&2
  exit 2
fi
if [[ "${LACLAUGPT_PROJECT_ID:-ai26}" != "ai26" ]]; then
  echo "refusing Laskin AI26 worker with project id ${LACLAUGPT_PROJECT_ID:-unset}" >&2
  exit 2
fi

# Bound preflight and acquisition together. GNU timeout supervises the process
# group; the kernel releases flock when its last descriptor closes.
cycle_seconds=${LACLAUGPT_AI26_CYCLE_TIMEOUT_SECONDS:-3000}
[[ "$cycle_seconds" =~ ^[1-9][0-9]*$ ]] || { echo "invalid cycle timeout" >&2; exit 2; }
if [[ ${1:-} != --bounded-cycle ]]; then
  exec timeout --kill-after=15s "${cycle_seconds}s" bash "$0" --bounded-cycle
fi

exec 9<>"$LOCK_FILE"
if ! flock -n 9; then
  holder=unknown start=0 age=unknown state=locked
  if read -r holder start < "$LOCK_FILE" && [[ "$start" =~ ^[0-9]+$ ]]; then
    age=$(( $(date +%s) - start ))
    if (( age >= cycle_seconds )); then state=stale_locked; fi
  fi
  echo "AI26 Laskin collection skipped state=$state holder_pid=$holder age_seconds=$age" >&2
  exit 75
fi
printf '%s %s\n' "$$" "$(date +%s)" > "$LOCK_FILE"

cd "$ROOT_DIR"

if [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
  RUN=("$ROOT_DIR/.venv/bin/python" -m laclaugpt_data_collection.ai26_laskin_runner)
else
  RUN=(python3 -m laclaugpt_data_collection.ai26_laskin_runner)
fi

# #552: record every terminal tick so two consecutive failures become a visible
# alert instead of a log line nobody reads. The helper is optional in synthetic
# checkout tests and must never change the runner's exit status.
record_health() {
  local tick_status=$1
  local helper="$ROOT_DIR/scripts/check_ai26_collection_health.py"
  local py="$ROOT_DIR/.venv/bin/python"
  [[ -f "$helper" ]] || return 0
  [[ -x "$py" ]] || py=python3
  "$py" "$helper" \
    --record \
    --status "$tick_status" \
    --state "$HEALTH_FILE" \
    --threshold "$HEALTH_THRESHOLD" \
    --stale-hours "$HEALTH_STALE_HOURS" \
    --quiet || true
}

# Always report a terminal marker, including signals and abnormal shell exits.
# The trap is registered immediately before the runner and runs exactly once.
cycle_finished=0
emit_end_marker() {
  # $? is captured as the first statement, before any other command can clobber it.
  local status=$?
  if [[ "$cycle_finished" -eq 0 ]]; then
    cycle_finished=1
    trap - EXIT
    if [[ "$status" -eq 0 ]]; then
      # A CLEAN tick keeps the plain end marker. The marker distinguishes "this
      # stage stopped" from "this stage finished", so appending runner_status=0 to
      # a successful tick breaks every reader that parses an unqualified end line.
      echo "[$(date -Is)] AI26 Laskin collection end"
    else
      echo "[$(date -Is)] AI26 Laskin collection end runner_status=$status (tick partial/interrupted; see status/errors above)"
    fi
    record_health "$status"
  fi
}
trap emit_end_marker EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
echo "[$(date -Is)] AI26 Laskin collection start"
# Verify deployed code and configuration before acquisition starts.
RUNTIME_CHECK=("$ROOT_DIR/.venv/bin/python" "$ROOT_DIR/scripts/check_ai26_runtime.py" --root "$ROOT_DIR" --checkout "$ROOT_DIR" --fetch)
[[ -x "${RUNTIME_CHECK[0]}" ]] || RUNTIME_CHECK=(python3 "$ROOT_DIR/scripts/check_ai26_runtime.py" --root "$ROOT_DIR" --checkout "$ROOT_DIR" --fetch)
if [[ -n "${LACLAUGPT_RUNTIME_EXTRA_CHECKOUTS:-}" ]]; then
  while IFS= read -r checkout; do
    [[ -n "$checkout" ]] && RUNTIME_CHECK+=(--checkout "$checkout")
  done < <(printf '%s\\n' "${LACLAUGPT_RUNTIME_EXTRA_CHECKOUTS//:/$'\\n'}")
fi
# Preserve the machine-readable verdict in every actual cycle summary.
# A checked-out schema change or an unverifiable runtime fails closed; harmless
# source-manifest / non-schema drift remains visible and may collect.
set +e
runtime_json=$("${RUNTIME_CHECK[@]}" --json)
runtime_check_status=$?
set -e
if [[ "$runtime_check_status" -gt 1 ]] || [[ -z "$runtime_json" ]]; then
  # #552: a bare "failed closed" line made a twelve-cycle outage look like noise. Name the
  # reason the guard itself gave, so the log and the health reader both say what to fix.
  runtime_reason=$(printf '%s' "$runtime_json" | "${RUNTIME_CHECK[0]}" -c '
import json, sys
try:
    verdict = json.load(sys.stdin)
except ValueError:
    print("unreadable runtime verdict")
else:
    reasons = verdict.get("blocking_reasons") or []
    print("; ".join(str(r) for r in reasons) if reasons else verdict.get("status", "blocked"))
' 2>/dev/null || true)
  echo "[$(date -Is)] AI26 runtime verification failed closed: ${runtime_reason:-unknown reason}; collection stopped" >&2
  exit 2
fi
printf '%s\n' "$runtime_json"
export LACLAUGPT_AI26_RUNTIME_VERDICT_JSON="$runtime_json"

# #602: source-manifest drift never blocks collection, but it must be visible in the
# log and the health record so a declared-but-undeployed stratum cannot stay silent.
runtime_escalations=$(printf '%s' "$runtime_json" | "${RUNTIME_CHECK[0]}" -c '
import json, sys
try:
    verdict = json.load(sys.stdin)
except ValueError:
    print("")
else:
    print("; ".join(str(e) for e in verdict.get("escalations") or []))
' 2>/dev/null || true)
if [[ -n "$runtime_escalations" ]]; then
  echo "AI26 COLLECTION ESCALATION: ${runtime_escalations}" >&2
fi

# #401: read-only Mongo capture provenance check. Laskin is not an X producer.
# A stale/missing capture must be visible but must not block non-browser ingestion.
if [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
  FRESHNESS_PY="$ROOT_DIR/.venv/bin/python"
else
  FRESHNESS_PY=python3
fi
if ! freshness_json=$("$FRESHNESS_PY" "$ROOT_DIR/scripts/check_ai26_capture_freshness.py" --platforms x --max-age-hours "${LACLAUGPT_AI26_X_MAX_AGE_HOURS:-24}"); then
  echo "AI26 X capture freshness ALERT: browser capture missing, stale or unverifiable; inspect observed.x.latest_capture before using this frame" >&2
fi
printf '%s\n' "$freshness_json"
export LACLAUGPT_AI26_CAPTURE_FRESHNESS_JSON="$freshness_json"

# The runner returns 1 whenever any source recorded an error (status: partial),
# so a single transient upstream failure (e.g. arXiv HTTP 429) would abort this
# wrapper under `set -e` *before* the end marker below, leaving a tick that reads
# as a silently stopped stage even though its records were collected. Capture the
# runner status, always emit the end marker, and propagate the status so cron/CI
# still sees a non-zero exit for a partial tick.
# #378: opt in to the shared queue. Off by default so a host that has not been
# migrated keeps the audited manifest behaviour unchanged.
BRIDGE_ARGS=()
# Explicit opt-in: the X bridge target file is private and not part of the repository.
# Missing/invalid files are reported as audit errors, never treated as a clean plan.
if [[ -n "${LACLAUGPT_AI26_X_BRIDGE_TARGETS:-}" ]]; then
  BRIDGE_ARGS=(--bridge-targets "$LACLAUGPT_AI26_X_BRIDGE_TARGETS")
fi
DISPATCH_ARGS=()
if [[ "${LACLAUGPT_AI26_DISTRIBUTED_JOBS:-0}" == "1" ]]; then
  DISPATCH_ARGS=(--dispatch-mongo --dispatch-lease-seconds "${LACLAUGPT_AI26_LEASE_SECONDS:-1800}")
fi

set +e
"${RUN[@]}" \
  "${DISPATCH_ARGS[@]}" \
  "${BRIDGE_ARGS[@]}" \
  --study-config "$STUDY_CONFIG" \
  --source-manifest "$SOURCE_MANIFEST" \
  --collection-id "ai26" \
  --worker-id "${LACLAUGPT_AI26_WORKER_ID:-laskin-cron}" \
  --max-feeds "${LACLAUGPT_AI26_MAX_FEEDS:-8}" \
  --max-jobs "${LACLAUGPT_AI26_MAX_NON_BROWSER_JOBS:-6}" \
  --per-source-limit "${LACLAUGPT_AI26_PER_SOURCE_LIMIT:-5}" \
  --limit "${LACLAUGPT_AI26_BATCH_LIMIT:-40}" \
  --tracked-plan "$TRACKED_PLAN" \
  --enforce-source-budgets
runner_status=$?
set -e
exit "$runner_status"
