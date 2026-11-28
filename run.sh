#!/bin/zsh
# GymBook launcher.
# Usage:  ./run.sh          (from anywhere — the script cd's to its own folder)
set -e
cd "$(dirname "$0")"

PY=${PY:-/opt/anaconda3/bin/python}
[ -x "$PY" ] || PY=python3

if [ ! -f gymbook.db ]; then
  echo "gymbook.db not found — generating the data set (this takes about a minute)…"
  "$PY" db/generate_data.py
fi

echo "GymBook → http://127.0.0.1:5055"
exec "$PY" app/server.py
