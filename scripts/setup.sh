#!/usr/bin/env sh
set -e
cd "$(dirname "$0")/.."
[ -d .venv ] || python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m freightiq.pipeline --shipments 60000
