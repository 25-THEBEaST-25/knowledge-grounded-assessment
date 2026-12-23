#!/usr/bin/env bash
# Create an admin account in your own database (from .env, default ./snaptix_dev.db). Safe to repeat: an existing
# email is refused and nothing changes. It asks for the password twice and never shows or stores it in plain text;
# it is never accepted as an argument, where it would land in the shell history.
#
#   scripts/create-admin.sh you@college.edu "Your Name"
#
# The database must be at the current schema revision (scripts/start.sh says if it is not). For the demo database
# use scripts/demo.sh admin instead.
set -euo pipefail
cd "$(dirname "$0")/.."
[ $# -eq 2 ] || { sed -n '2,9p' "$0"; exit 2; }
if [ -x backend/.venv312/bin/python ]; then PY=backend/.venv312/bin/python
elif [ -x backend/.venv/bin/python ]; then PY=backend/.venv/bin/python
else echo "No virtual environment (backend/.venv). Create it: see README.md." >&2; exit 1; fi
exec "$PY" -m backend.app.cli create-admin --email "$1" --name "$2"
