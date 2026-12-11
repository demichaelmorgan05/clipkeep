#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
command -v ffmpeg >/dev/null || { echo "ffmpeg is not installed. Mac: brew install ffmpeg"; exit 1; }
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -U -r requirements.txt
echo "Open http://localhost:8000"
.venv/bin/python app.py
