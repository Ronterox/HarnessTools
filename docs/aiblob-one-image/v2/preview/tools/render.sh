#!/bin/bash
# render.sh in.svg out.png : headless Chrome, 1920x1200, own throwaway profile
P=$(mktemp -d /tmp/claude-1000/s/176561046379/scratchpad/preview/chrome-XXXX)
timeout 60 google-chrome --headless=new --disable-gpu --hide-scrollbars --window-size=1920,1200 --user-data-dir="$P" --screenshot="$(realpath "$2")" "file://$(realpath "$1")" >/dev/null 2>&1
rm -rf "$P"
