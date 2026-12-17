#!/bin/bash
# Cloud half of the nightly sync (GitHub Actions). Runs only the sources that need no Mac, re-reading the
# last RECALL_DAYS days every time: row ids are deterministic, so a re-read overwrites instead of duplicating,
# and the job needs no state between runs. Secrets arrive as environment variables (see CLOUD.md); this
# script turns the file-shaped ones back into the files the Mac keeps, and never prints a value.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077

write_b64_tgz() {  # $1 = env var holding a base64 .tar.gz, $2 = directory it unpacks into
  local v="${!1:-}"; [ -n "$v" ] || { echo "$1 not set: sources that need it will fail"; return; }
  mkdir -p "$2"; printf '%s' "$v" | base64 -d | tar -xz -C "$2"
}
write_text() {  # $1 = env var, $2 = file
  local v="${!1:-}"; [ -n "$v" ] || { echo "$1 not set: sources that need it will fail"; return; }
  printf '%s\n' "$v" > "$2"
}

write_text GMAIL_ACCOUNTS_JSON gmail_accounts.json
write_text ENABLEBANKING_ENV enablebanking/.env
write_text PLAID_ENV plaid/.env
write_b64_tgz ENABLEBANKING_KEYS_TGZ enablebanking   # holds keys/private.key
write_b64_tgz GARMIN_TOKENS_TGZ .                    # holds .garmin_tokens/

(cd plaid && npm ci --silent --no-audit --no-fund)

export RECALL_ONLY="${RECALL_ONLY:-gmail,investec,ebank,balances}"
# garmin joins only once its session tokens are a secret, so a missing secret can't turn every run red
if [ -d .garmin_tokens ] && [[ ",$RECALL_ONLY," != *",garmin,"* ]]; then RECALL_ONLY="$RECALL_ONLY,garmin"; fi
python sync.py --days "${RECALL_DAYS:-3}" | tee sync-cloud.log

# sync.py logs a failed or partly failed source and carries on; make the run red so it gets noticed
if grep -qE "FAILED|partial" sync-cloud.log; then echo "some sources failed, see above"; exit 1; fi
