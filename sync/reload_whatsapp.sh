#!/bin/bash
cd "$(dirname "$0")"
export TURBOPUFFER_API_KEY="$(security find-generic-password -s recall-tpuf -w 2>/dev/null || { [ -n "${TPUF_OP_REF:-}" ] && op read "$TPUF_OP_REF"; })"
echo "$(date '+%F %T') reload start"
.venv/bin/python reload_whatsapp.py
echo "$(date '+%F %T') reload exit $?"
