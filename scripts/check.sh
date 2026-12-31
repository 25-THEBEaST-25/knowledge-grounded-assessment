#!/usr/bin/env bash
# What needs a person? Services, backups, security, documents, CI, release. It only reads: backend/scripts/project_check.py.
#   scripts/check.sh [health backup security docs ci release] [--json]
set -euo pipefail
cd "$(dirname "$0")/.."
for PY in backend/.venv312/bin/python backend/.venv/bin/python python3; do command -v "$PY" >/dev/null && break; done
exec "$PY" -m backend.scripts.project_check "$@"
