#!/usr/bin/env bash
# Supervised capture browser for NooPunk (#614).
#
# The collector add-on is unsigned, so release Firefox only accepts it as a
# temporary add-on — session-scoped, gone after a restart. This launcher makes
# the session reproducible: start Firefox on a dedicated profile with Marionette,
# then reinstall the add-on and reopen the study page through
# tools/capture_browser_boot.py. Point a systemd user unit at it (ExecStart +
# ExecStartPost) so capture survives reboot and browser crashes.
#
# Usage: run_capture_browser.sh {ai26|fi27}
set -euo pipefail

STUDY=${1:?usage: run_capture_browser.sh {ai26|fi27}}
case "$STUDY" in
  ai26) PROFILE=$HOME/snap/firefox/common/.mozilla/firefox/ai26cap.default
        PORT=2828
        XPI=$HOME/snap/firefox/common/a26x/laclaugpt-collector.xpi
        START_URL="https://x.com/home" ;;
  fi27) PROFILE=$HOME/snap/firefox/common/.mozilla/firefox/fi27cap.default
        PORT=2829
        XPI=$HOME/snap/firefox/common/a26x/laclaugpt-collector-fi27.xpi
        START_URL="https://www.tiktok.com/@tiktok" ;;
  *) echo "unknown study: $STUDY" >&2; exit 2 ;;
esac

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PY=${LACLAUGPT_CAPTURE_PY:-$ROOT/.venv/bin/python}
[[ -x "$PY" ]] || PY=$(command -v python3)

# One browser per study: an existing instance for this profile is fine.
if ! pgrep -f -- "--profile ${PROFILE}" >/dev/null 2>&1; then
  MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1 nohup /usr/bin/firefox \
    --new-instance --marionette --profile "$PROFILE" about:blank \
    >>"$ROOT/data/logs/${STUDY}-capture-browser.log" 2>&1 &
fi

"$PY" "$ROOT/tools/capture_browser_boot.py" --port "$PORT" --xpi "$XPI" --url "$START_URL"