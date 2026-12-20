#!/usr/bin/env bash
cd "$(dirname "$0")" || exit 1
PY="$(command -v python3 || command -v python)"
if [ -z "$PY" ]; then
  echo "Python non trovato."
  echo "Ubuntu/Debian: sudo apt install python3   |   Termux: pkg install python"
  exit 1
fi
exec "$PY" main.py "$@"
