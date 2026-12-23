#!/usr/bin/env bash
# Back up SNAPTIX's database and uploaded files, then prove the backup restores.
#
#   scripts/backup.sh                      # back up to ~/snaptix-backups/<time>/ and verify it
#   scripts/backup.sh --dest /path --keep 14
#   scripts/backup.sh verify ~/snaptix-backups/<time>   # check an existing backup again
#
# Uses DATABASE_URL and STORAGE_DIR as the API does (the shell, then .env). Never writes to the live database or the
# storage folder; safe while SNAPTIX runs. PostgreSQL needs pg_dump/pg_restore, and RESTORE_CHECK_DATABASE_URL (an
# empty scratch database) for the restore check. See docs/deployment.md#backups.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/backend/.venv312/bin/python"
[ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "No Python environment found in backend/.venv312 or backend/.venv. See backend/README.md." >&2
  exit 1
fi
cd "$ROOT"

if [ "${1:-}" = "verify" ]; then
  shift
  exec "$PY" -m backend.scripts.backup verify "$@"
fi

out="$("$PY" -m backend.scripts.backup create "$@")"
echo "$out"
target="$(printf '%s\n' "$out" | sed -n 's/^Backup written: //p')"
"$PY" -m backend.scripts.backup verify "$target"
