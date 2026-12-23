#!/usr/bin/env bash
# SNAPTIX on a separate, disposable demo database. It never uses snaptix_dev.db or ./storage: every command below
# sets the demo database, storage folder and Qdrant collection itself, after reading .env (for GEMINI_API_KEY).
#
#   scripts/demo.sh setup                       create or upgrade demo.db; write the sample files to demo_assets/
#   scripts/demo.sh admin EMAIL "Full Name"     create the demo admin (asks for the password; it is never shown)
#   scripts/demo.sh owner EMAIL                 optional: a ready-made [DEMO] assessment owned by that faculty account
#   scripts/demo.sh backend                     start the API on http://localhost:8000
#   (second terminal) cd frontend && npm run dev, then open http://localhost:3000
#
# To start again from nothing, stop the backend and delete demo.db and demo_storage/ (demo data only).
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -x backend/.venv312/bin/python ]; then PY=backend/.venv312/bin/python
elif [ -x backend/.venv/bin/python ]; then PY=backend/.venv/bin/python
else PY=python3; fi

if [ -f .env ]; then set -a; . ./.env; set +a; fi
export DATABASE_URL="sqlite:///./demo.db"
export STORAGE_DIR="./demo_storage"
export QDRANT_COLLECTION="snaptix_demo_material"  # never the real collection, if QDRANT_URL is set
unset FACULTY_API_KEY STUDENT_API_KEY             # removed; they would only cause a warning

case "$DATABASE_URL" in *demo*) ;; *) echo "refusing: $DATABASE_URL is not a demo database" >&2; exit 2 ;; esac

case "${1:-}" in
  setup)
    "$PY" -m alembic -c backend/alembic.ini upgrade head
    "$PY" -m backend.scripts.demo_seed --out demo_assets
    echo "Demo database: demo.db. Next: scripts/demo.sh admin you@example.edu \"Your Name\"" ;;
  admin)
    [ $# -eq 3 ] || { echo "usage: scripts/demo.sh admin EMAIL \"Full Name\"" >&2; exit 2; }
    "$PY" -m backend.app.cli create-admin --email "$2" --name "$3" ;;
  owner)
    [ $# -eq 2 ] || { echo "usage: scripts/demo.sh owner FACULTY_EMAIL" >&2; exit 2; }
    "$PY" -m backend.scripts.demo_seed --out demo_assets --owner "$2" ;;
  backend)
    exec "$PY" -m uvicorn backend.app.main:app --port 8000 ;;
  *)
    sed -n '2,12p' "$0"; exit 2 ;;
esac
