#!/bin/bash
# One-time setup for the nightly Recall sync.
# Usage: bash install.sh "op://<tpuf key ref>"
# Optional env when running install: STRAVA_ID_REF="op://..." STRAVA_SECRET_REF="op://..."
set -euo pipefail
REF="${1:?pass the 1Password reference of your turbopuffer API key}"
GREF="${2:-}"; GADDR="${3:-}"
DIR="$(cd "$(dirname "$0")" && pwd)"
python3 -m venv "$DIR/.venv"; "$DIR/.venv/bin/pip" -q install turbopuffer
cat > "$DIR/run.sh" <<RUN
#!/bin/bash
export PATH="/opt/homebrew/bin:/usr/local/bin:\$PATH"
export TURBOPUFFER_API_KEY="\$(op read '$REF')"
[ -n "${STRAVA_ID_REF:-}" ] && export STRAVA_CLIENT_ID="\$(op read '${STRAVA_ID_REF:-}')" STRAVA_CLIENT_SECRET="\$(op read '${STRAVA_SECRET_REF:-}')"
[ -n "$GREF" ] && export GMAIL_APP_PASSWORD="\$(op read '$GREF')" GMAIL_PERSONAL_ADDRESS="$GADDR"
if [ "\${1:-}" = "strava-auth" ]; then exec "$DIR/.venv/bin/python" "$DIR/strava_auth.py"; fi
exec "$DIR/.venv/bin/python" "$DIR/sync.py" "\$@" >> "$DIR/sync.log" 2>&1
RUN
chmod +x "$DIR/run.sh"
PL="$HOME/Library/LaunchAgents/com.recall-sync.plist"
cat > "$PL" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>com.recall-sync</string>
<key>ProgramArguments</key><array><string>$DIR/run.sh</string></array>
<key>StartCalendarInterval</key><dict><key>Hour</key><integer>21</integer><key>Minute</key><integer>0</integer></dict>
</dict></plist>
PLIST
launchctl unload "$PL" 2>/dev/null || true; launchctl load "$PL"
echo "Installed. Test now with: $DIR/run.sh --days 2 && tail $DIR/sync.log"
