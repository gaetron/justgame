#!/usr/bin/env bash
# Opzionale (solo PC): migliora il downloader catturando anche gli asset caricati da JavaScript.
cd "$(dirname "$0")" || exit 1
PY="$(command -v python3 || command -v python)"
"$PY" -m pip install --upgrade playwright || "$PY" -m pip install --upgrade --break-system-packages playwright
"$PY" -m playwright install chromium
echo "Fatto: il downloader ora usa il browser headless."
