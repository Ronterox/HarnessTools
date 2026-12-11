#!/bin/bash
# mk.sh APP : build scratch APP.svg, render APP.png (headless Chrome, own profile), lint
set -e
S=/tmp/claude-1000/s/176561046379/scratchpad/merged
mkdir -p $S
cd "$(dirname "$0")"
uv run -q --with pillow --with shapely --with fonttools --with brotli python $1_fig.py $S/$1.svg || echo "CHECK FAILED"
P=$(mktemp -d $S/chrome-XXXX)
timeout 60 google-chrome --headless=new --disable-gpu --hide-scrollbars --window-size=1920,1200 --user-data-dir="$P" --screenshot="$S/$1.png" "file://$S/$1.svg" >/dev/null 2>&1 || true
rm -rf "$P"
cd ../../.. && uv run -q --with anthropic python blind.py lint $S/$1.svg
