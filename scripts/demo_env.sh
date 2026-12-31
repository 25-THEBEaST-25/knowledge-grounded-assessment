# Sourced by scripts/demo.sh and scripts/start.sh --demo, after .env: the demo database, storage folder and Qdrant
# collection, never the real ones. SNAPTIX_DEMO_DIR names another folder that holds them, such as the copy of a rehearsal.
export DEMO_DIR="${SNAPTIX_DEMO_DIR:-.}"
export DATABASE_URL="sqlite:///$DEMO_DIR/demo.db"
export STORAGE_DIR="$DEMO_DIR/demo_storage"
export QDRANT_URL="${QDRANT_URL:-:memory:}"       # without a server: an index in the API's memory, empty after a restart
export QDRANT_COLLECTION="snaptix_demo_material"  # never the real collection, if QDRANT_URL is set
unset FACULTY_API_KEY STUDENT_API_KEY             # removed; they would only cause a warning
case "$DATABASE_URL" in *demo*) ;; *) echo "refusing: $DATABASE_URL is not a demo database" >&2; exit 2 ;; esac
