# Sourced by scripts/demo.sh and scripts/start.sh --demo, after .env: the demo database, storage folder and Qdrant
# collection, never the real ones.
export DATABASE_URL="sqlite:///./demo.db"
export STORAGE_DIR="./demo_storage"
export QDRANT_COLLECTION="snaptix_demo_material"  # never the real collection, if QDRANT_URL is set
unset FACULTY_API_KEY STUDENT_API_KEY             # removed; they would only cause a warning
case "$DATABASE_URL" in *demo*) ;; *) echo "refusing: $DATABASE_URL is not a demo database" >&2; exit 2 ;; esac
