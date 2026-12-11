#!/bin/bash
# render.sh in.svg out.png : same Chrome call as blind.py
set -e
prof=$(mktemp -d /tmp/claude-1000/s/176561046379/scratchpad/chart/chrome-XXXX)
timeout 60 google-chrome --headless=new --disable-gpu --hide-scrollbars --window-size=1920,1200 --user-data-dir="$prof" --screenshot="$(realpath -m "$2")" "file://$(realpath "$1")" >/dev/null 2>&1 || true
rm -rf "$prof"
ls -la "$2" | awk '{print $5, $9}'
