#!/bin/bash
# mk.sh APP : build work/APP.svg, render work/APP.png, lint
cd "$(dirname "$0")" && uv run -q --with pillow python build_$1.py ../work/$1.svg && ./render.sh ../work/$1.svg ../work/$1.png && cd ../../.. && uv run -q --with anthropic python blind.py lint v2/preview/work/$1.svg
