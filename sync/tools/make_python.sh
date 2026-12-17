#!/bin/bash
# Builds the Python that only the recall job uses, so Full Disk Access goes to this job and to no other script.
# It copies Homebrew's Python once: a Homebrew update cannot replace it and silently drop the macOS grant.
# CAUTION: a rebuild gives the copy a new signature. Grant Full Disk Access again after every --force.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${RECALL_RUNTIME:-$HOME/Library/Application Support/recall}"
FW="$DEST/Python.framework/Versions/3.14"
if [ -e "$DEST/Python.framework" ]; then
  [ "${1:-}" = "--force" ] || { echo "already built: $FW/bin/python3.14 (use --force to rebuild)"; exit 0; }
  rm -rf "$DEST/Python.framework" "$DEST/venv"
fi
SRC="$(cd /opt/homebrew/opt/python@3.14/Frameworks/Python.framework/Versions/3.14 && pwd -P)"
mkdir -p "$FW"; chmod 700 "$DEST"
cp -R "$SRC/" "$FW/"; chmod -R u+w "$FW"
# Homebrew's site-packages is a link to the shared folder: start empty
rm -rf "$FW/lib/python3.14/site-packages"; mkdir "$FW/lib/python3.14/site-packages"
APP="$FW/Resources/Python.app/Contents/MacOS/Python"
install_name_tool -id "$FW/Python" "$FW/Python" 2>/dev/null
for b in "$FW/bin/python3.14" "$APP"; do install_name_tool -change "$SRC/Python" "$FW/Python" "$b" 2>/dev/null; done
codesign -f -s - -i com.recall.python "$FW/Python" "$FW/bin/python3.14"
codesign -f -s - -i com.recall.python "$FW/Resources/Python.app"
"$FW/bin/python3.14" -m venv "$DEST/venv"
"$DEST/venv/bin/python" -m pip install --quiet --only-binary :all: -r "$HERE/requirements-mac.txt"
echo "built: $FW/bin/python3.14"
