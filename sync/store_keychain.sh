#!/bin/bash
# Copies secrets from 1Password into the login Keychain, so the nightly job needs no 1Password prompt.
# Run once from Terminal. Prints no secret values.
#   TPUF_OP_REF="op://<vault>/<item>/<field>"  1Password reference of your turbopuffer API key (required)
#   GMAIL_OP_REF="op://..."                     Gmail app password, if gmail_accounts.json already points at the Keychain
# Investec, IBKR and Trezor refs are read from investec/op.env, investec/op-partner.env, ibkr/op.env, trezor/op.env
# (lines VAR=op://...; all git-ignored, all optional).
set -euo pipefail
cd "$(dirname "$0")"
OP="${OP:-op}"
: "${TPUF_OP_REF:?set TPUF_OP_REF to the 1Password reference of your turbopuffer API key}"
ADDR=$(jq -r '.[0].address' gmail_accounts.json)
REF=$(jq -r '.[0].password_ref' gmail_accounts.json)
case "$REF" in keychain:*) REF="${GMAIL_OP_REF:?gmail_accounts.json already uses the Keychain: set GMAIL_OP_REF to refresh it}" ;; esac
security add-generic-password -U -a recall -s recall-tpuf -w "$($OP read "$TPUF_OP_REF")"
security add-generic-password -U -a "$ADDR" -s "recall-gmail-$ADDR" -w "$($OP read "$REF" | tr -d ' ')"
printf '[{"address": "%s", "password_ref": "keychain:recall-gmail-%s"}]\n' "$ADDR" "$ADDR" > gmail_accounts.json
for s in recall-tpuf "recall-gmail-$ADDR"; do
  security find-generic-password -s "$s" -w >/dev/null && echo "Keychain OK: $s"
done
# read-only Investec keys: yours in investec/op.env, a partner's in investec/op-partner.env
for pair in ":investec/op.env" "partner-:investec/op-partner.env"; do
  P=${pair%%:*}; FILE=${pair#*:}; [ -f "$FILE" ] || continue
  while IFS='=' read -r VAR REF; do
    [[ "$VAR" =~ ^INVESTEC_ ]] || continue
    security add-generic-password -U -a recall -s "recall-investec-$P$VAR" -w "$($OP read "$REF")"
    security find-generic-password -s "recall-investec-$P$VAR" -w >/dev/null && echo "Keychain OK $P$VAR"
  done < "$FILE"
done
# IBKR Flex token + query id, and Trezor public xpubs / addresses
for pair in "ibkr:ibkr/op.env" "trezor:trezor/op.env"; do
  NAME=${pair%%:*}; FILE=${pair#*:}; [ -f "$FILE" ] || continue
  while IFS='=' read -r VAR REF; do
    [[ "$REF" == op://* ]] || continue
    security add-generic-password -U -a recall -s "recall-$NAME-$VAR" -w "$($OP read "$REF")"
    security find-generic-password -s "recall-$NAME-$VAR" -w >/dev/null && echo "Keychain OK $NAME $VAR"
  done < "$FILE"
done
