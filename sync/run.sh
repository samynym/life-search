#!/bin/bash
# Nightly job (launchd, see install.sh). Keeps the Mac awake until the sync finishes.
DIR="$(cd "$(dirname "$0")" && pwd)"
PY="${RECALL_PYTHON:-$DIR/.venv/bin/python}"   # tools/make_python.sh builds a dedicated Python for Full Disk Access
/usr/bin/caffeinate -i -s -w $$ &  # side process: bash stays the launchd process macOS checks for Full Disk Access
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
# key lives in the login Keychain (store_keychain.sh) so the job needs no 1Password prompt; falls back to op
export TURBOPUFFER_API_KEY="$(security find-generic-password -s recall-tpuf -w 2>/dev/null || { [ -n "${TPUF_OP_REF:-}" ] && op read "$TPUF_OP_REF"; })"
if [ "${1:-}" = "strava-auth" ]; then exec "$PY" "$DIR/strava_auth.py"; fi
# sources the cloud job (GitHub Actions, see CLOUD.md) writes, so each source has one writer; uncomment once it runs
# export RECALL_SKIP=gmail,investec,ebank,balances
# transcribe new WhatsApp voice notes first, so sync.py folds their text into the chat rows
"$PY" "$DIR/transcribe.py" >> "$DIR/transcribe.log" 2>&1 || echo "$(date '+%F %T') transcribe FAILED" >> "$DIR/sync.log"
"$PY" "$DIR/sync.py" "$@" >> "$DIR/sync.log" 2>&1
