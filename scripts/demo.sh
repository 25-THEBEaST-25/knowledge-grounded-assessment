#!/usr/bin/env bash
# SNAPTIX on a separate, disposable demo database. It never uses snaptix_dev.db or ./storage: every command below
# sets the demo database, storage folder and Qdrant collection itself, after reading .env (for GEMINI_API_KEY).
#
#   scripts/demo.sh setup                       create or upgrade demo.db; write the sample files to demo_assets/
#   scripts/demo.sh reset                       start again from nothing: the demo database and files are moved aside, then setup
#   scripts/demo.sh admin EMAIL "Full Name"     create the demo admin (asks for the password; it is never shown)
#   scripts/demo.sh owner EMAIL                 optional: a ready-made [DEMO] assessment owned by that faculty account
#   scripts/demo.sh backend                     only the API, in this terminal (http://localhost:8000)
#   scripts/demo.sh rehearse [--without-ai]     do every step of docs/DEMO.md in a browser, on a database of its own
#   scripts/start.sh --demo                     the API and the app in the background; stop with scripts/stop.sh
#
# reset deletes nothing: the old demo is in demo_old/<time>/ until you delete it yourself.
set -euo pipefail
umask 077   # new databases and logs hold names and marks: for this account of the computer only
cd "$(dirname "$0")/.."

if [ -x backend/.venv312/bin/python ]; then PY=backend/.venv312/bin/python
elif [ -x backend/.venv/bin/python ]; then PY=backend/.venv/bin/python
else PY=python3; fi

if [ -f .env ]; then set -a; . ./.env; set +a; fi
. scripts/demo_env.sh

case "${1:-}" in
  setup)
    "$PY" -m alembic -c backend/alembic.ini upgrade head
    "$PY" -m backend.scripts.demo_seed --out demo_assets
    echo "Demo database: demo.db. Next: scripts/demo.sh admin you@example.edu \"Your Name\"" ;;
  reset)
    if [ "$DEMO_DIR" != . ]; then echo "SNAPTIX_DEMO_DIR names a recorded demo: reset is only for the demo in this folder." >&2; exit 2; fi
    for name in backend frontend; do
      if [ -f ".run/$name.pid" ] && kill -0 "$(cat ".run/$name.pid")" 2>/dev/null; then echo "SNAPTIX is running. First: scripts/stop.sh" >&2; exit 1; fi
    done
    if command -v lsof >/dev/null && [ -f demo.db ] && lsof demo.db >/dev/null 2>&1; then echo "A program is using demo.db. Stop it first." >&2; exit 1; fi
    old="demo_old/$(date +%Y-%m-%d_%H%M%S)"
    for part in demo.db demo.db-wal demo.db-shm demo_storage; do
      if [ -e "$part" ]; then mkdir -p "$old"; mv "$part" "$old/"; fi
    done
    if [ -d "$old" ]; then echo "The old demo is now in $old."; fi
    exec "$0" setup ;;
  admin)
    [ $# -eq 3 ] || { echo "usage: scripts/demo.sh admin EMAIL \"Full Name\"" >&2; exit 2; }
    "$PY" -m backend.app.cli create-admin --email "$2" --name "$3" ;;
  owner)
    [ $# -eq 2 ] || { echo "usage: scripts/demo.sh owner FACULTY_EMAIL" >&2; exit 2; }
    "$PY" -m backend.scripts.demo_seed --out demo_assets --owner "$2" ;;
  backend)
    exec "$PY" -m uvicorn backend.app.main:app --port 8000 ;;
  rehearse)
    if [ "${2:-}" = "--without-ai" ]; then export GEMINI_API_KEY=""; fi
    export SNAPTIX_PYTHON="$PWD/$PY"; [ "$PY" = python3 ] && SNAPTIX_PYTHON="$(command -v python3)"
    cd frontend && exec npx playwright test -c playwright.rehearsal.config.ts ;;
  *)
    sed -n '2,14p' "$0"; exit 2 ;;
esac
