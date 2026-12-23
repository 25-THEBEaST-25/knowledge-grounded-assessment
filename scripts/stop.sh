#!/usr/bin/env bash
# Stop the SNAPTIX API and app that scripts/start.sh started. Only the processes it recorded in .run/*.pid, never
# anything else on the ports.
set -uo pipefail
cd "$(dirname "$0")/.."

stopped=0
for name in frontend backend; do
  f=".run/$name.pid"
  [ -f "$f" ] || continue
  pid=$(cat "$f")
  if ! kill -0 "$pid" 2>/dev/null; then rm -f "$f"; continue; fi
  case "$(ps -o command= -p "$pid")" in
    *uvicorn*|*npm*|*next*) ;;
    *) echo "pid $pid in $f is not SNAPTIX's $name any more; not stopping it." >&2; rm -f "$f"; continue ;;
  esac
  pgid=$(ps -o pgid= -p "$pid" | tr -d ' ')
  if [ "$pgid" = "$pid" ]; then kill -TERM -- "-$pgid" 2>/dev/null; else kill -TERM "$pid" 2>/dev/null; fi
  for _ in $(seq 20); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
  if kill -0 "$pid" 2>/dev/null; then
    echo "$name (pid $pid) did not stop within 10 s; still running." >&2
  else
    rm -f "$f"; echo "Stopped $name."; stopped=1
  fi
done
[ "$stopped" = 1 ] || echo "SNAPTIX was not running (nothing recorded in .run/)."
