#!/usr/bin/env bash
# Start SNAPTIX: the API on http://localhost:8000 and the app on http://localhost:3000, in the background.
#
#   scripts/start.sh            your own database (from .env, default ./snaptix_dev.db) and ./storage
#   scripts/start.sh --demo     the separate demo database (demo.db, demo_storage/), as scripts/demo.sh
#   scripts/start.sh --prod     build the frontend and serve the build instead of the development server
#   scripts/stop.sh             stop both
#
# It checks the setup first (backend/scripts/preflight.py: settings by name only, never values) and refuses to start
# if the database schema is not current. It never migrates, resets or seeds a database. Logs: .run/*.log
set -euo pipefail
umask 077   # new databases and logs hold names and marks: for this account of the computer only
cd "$(dirname "$0")/.."

DEMO=0; PROD=0
for arg in "$@"; do
  case "$arg" in
    --demo) DEMO=1 ;;
    --prod) PROD=1 ;;
    *) sed -n '2,10p' "$0"; exit 2 ;;
  esac
done

if [ -x backend/.venv312/bin/python ]; then PY=backend/.venv312/bin/python
elif [ -x backend/.venv/bin/python ]; then PY=backend/.venv/bin/python
else echo "No virtual environment (backend/.venv). Create it: see README.md, \"Run\"." >&2; exit 1; fi
command -v npm >/dev/null || { echo "npm not found: install Node.js 20 or newer." >&2; exit 1; }
[ -d frontend/node_modules ] || { echo "Frontend packages missing. Run: (cd frontend && npm ci)" >&2; exit 1; }

if [ "$DEMO" = 1 ]; then
  if [ -f .env ]; then set -a; . ./.env; set +a; fi
  . scripts/demo_env.sh
  [ -f "$DEMO_DIR/demo.db" ] || { echo "No demo database in $DEMO_DIR. Run: scripts/demo.sh setup" >&2; exit 1; }
fi

mkdir -p .run
for name in backend frontend; do
  if [ -f ".run/$name.pid" ] && kill -0 "$(cat ".run/$name.pid")" 2>/dev/null; then
    echo "SNAPTIX is already running ($name, pid $(cat ".run/$name.pid")). Stop it first: scripts/stop.sh" >&2; exit 1
  fi
  rm -f ".run/$name.pid"
done
port_free() {  # can we listen on it, on either address the servers or a browser might use?
  "$PY" - "$1" <<'PYEOF'
import socket, sys
port = int(sys.argv[1])
for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::1")):
    s = socket.socket(family, socket.SOCK_STREAM)
    try:
        s.bind((host, port))
    except OSError as e:
        if getattr(e, "errno", None) == 49 or "assign" in str(e):  # no such address here (e.g. no IPv6)
            continue
        sys.exit(1)
    finally:
        s.close()
PYEOF
}
for port in 8000 3000; do
  port_free "$port" || { echo "Port $port is in use by another program (lsof -nP -iTCP:$port shows which)." >&2; exit 1; }
done

"$PY" -m backend.scripts.preflight || exit 1

set -m  # each background job gets its own process group, so scripts/stop.sh can stop it with its children
nohup "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 > .run/backend.log 2>&1 &
echo $! > .run/backend.pid
if [ "$PROD" = 1 ]; then
  (cd frontend && npm run build > ../.run/frontend-build.log 2>&1) || {
    echo "Frontend build failed: see .run/frontend-build.log" >&2; scripts/stop.sh; exit 1; }
  (cd frontend && exec nohup npm run start -- --hostname 127.0.0.1 --port 3000 > ../.run/frontend.log 2>&1) &
else
  (cd frontend && exec nohup npm run dev -- --hostname 127.0.0.1 --port 3000 > ../.run/frontend.log 2>&1) &
fi
echo $! > .run/frontend.pid
set +m

wait_for() {  # name url seconds
  for _ in $(seq "$3"); do
    curl -fsS -o /dev/null "$2" 2>/dev/null && { echo "  $1 is up: $2"; return 0; }
    kill -0 "$(cat ".run/$1.pid")" 2>/dev/null || break
    sleep 1
  done
  echo "  $1 did not start; last lines of .run/$1.log:" >&2; tail -15 ".run/$1.log" >&2; return 1
}
echo "Starting..."
if wait_for backend http://localhost:8000/health 60 && wait_for frontend http://localhost:3000/login 120; then
  [ "$DEMO" = 1 ] && echo "Demo database: $DEMO_DIR/demo.db (see docs/DEMO.md)."
  echo "Open http://localhost:3000/login  ·  Stop: scripts/stop.sh  ·  Logs: .run/"
else
  scripts/stop.sh; exit 1
fi
