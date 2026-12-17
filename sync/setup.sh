#!/bin/bash
# One-time setup for Recall, run from Terminal:  bash sync/setup.sh
# Looks in the 1Password vault OP_VAULT (default Private) for a Google app password item and a turbopuffer item.
set -euo pipefail
VAULT="${OP_VAULT:-Private}"
DIR="$(cd "$(dirname "$0")" && pwd)"; cd "$DIR"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
command -v op >/dev/null || { echo "1Password CLI (op) not found"; exit 1; }
command -v jq >/dev/null || brew install jq
ITEMS=$(op item list --vault "$VAULT" --format json)
GID=$(echo "$ITEMS" | jq -r '[.[] | select(.title | test("google app"; "i"))][0].id // empty')
TID=$(echo "$ITEMS" | jq -r '[.[] | select(.title | test("turbopuffer|tpuf"; "i"))][0].id // empty')
[ -n "$GID" ] || { echo "No 'google app' item in vault $VAULT"; exit 1; }
[ -n "$TID" ] || { echo "No turbopuffer item in vault $VAULT: add your tpuf API key there, then re-run"; exit 1; }
field() { op item get "$1" --vault "$VAULT" --format json | jq -r --arg re "$2" '[.fields[] | select((.label // "") | test($re; "i"))][0].label // empty'; }
GPW=$(field "$GID" "password|mot de passe|credential"); TKF=$(field "$TID" "credential|password|key|token")
ADDR=$(op item get "$GID" --vault "$VAULT" --format json | jq -r '[.fields[] | select(.value != null and (.value | test("@")))][0].value // empty')
[ -n "$ADDR" ] || read -rp "Gmail address for this app password: " ADDR
printf '[{"address": "%s", "password_ref": "op://%s/%s/%s"}]\n' "$ADDR" "$VAULT" "$GID" "$GPW" > gmail_accounts.json
python3 - <<PY
import imaplib, subprocess
pw = subprocess.run(["op","read","op://$VAULT/$GID/$GPW"],capture_output=True,text=True,check=True).stdout.strip().replace(" ","")
m = imaplib.IMAP4_SSL("imap.gmail.com"); m.login("$ADDR", pw); m.logout(); print("Gmail login OK for $ADDR")
PY
bash install.sh "op://$VAULT/$TID/$TKF"
.venv/bin/pip -q install mlx-whisper
command -v ffmpeg >/dev/null || brew install ffmpeg
export TURBOPUFFER_API_KEY="$(op read "op://$VAULT/$TID/$TKF")"
# voice notes (1-2 h), then reload WhatsApp; and the first full sync, both in the background
nohup bash -c ".venv/bin/python transcribe.py && .venv/bin/python reload_whatsapp.py" > transcribe.log 2>&1 &
nohup ./run.sh > /dev/null 2>&1 &
echo "Started. Progress: tail -f $DIR/transcribe.log $DIR/sync.log"
