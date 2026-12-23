#!/usr/bin/env bash
# Make pg_dump and pg_restore wrappers that run inside a PostgreSQL container, so the client is always the server's
# own version. For computers without the PostgreSQL client tools (and CI), where the database runs in Docker.
#
#   scripts/pg-tools-from-container.sh <container> <folder>
#   PG_BIN_DIR=<folder> scripts/backup.sh
#
# The container must be the PostgreSQL server itself: the wrappers drop --host/--port and connect to it from inside
# (the published port may differ, e.g. 55432 -> 5432). The password goes through the environment
# (docker exec -e PGPASSWORD), never on a command line.
set -euo pipefail
[ $# -eq 2 ] || { echo "usage: $0 <container> <folder>" >&2; exit 2; }
container=$1 dir=$2
docker inspect --type container "$container" >/dev/null
mkdir -p "$dir"

for tool in pg_dump pg_restore; do
  {
    echo '#!/usr/bin/env bash'
    echo 'set -euo pipefail'
    printf 'container=%q\n' "$container"
    cat <<'EOF'
args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --host|--port) shift 2 ;;
    *) args+=("$1"); shift ;;
  esac
done
set -- ${args[@]+"${args[@]}"}
EOF
    if [ "$tool" = pg_restore ]; then
      # The backup tool gives the dump file last; the container cannot see host files, so it goes in on stdin.
      cat <<'EOF'
if [ $# -gt 0 ] && [ -f "${!#}" ]; then
  file=${!#}
  exec docker exec -i -e PGPASSWORD "$container" pg_restore "${@:1:$#-1}" < "$file"
fi
EOF
    fi
    echo "exec docker exec -i -e PGPASSWORD \"\$container\" $tool \"\$@\""
  } > "$dir/$tool"
  chmod 755 "$dir/$tool"
done
"$dir/pg_dump" --version
