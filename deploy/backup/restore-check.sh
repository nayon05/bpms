#!/usr/bin/env bash
# Restore a backup into a THROWAWAY database and verify the integrity machinery came back. Twin of restore-check.ps1.
# Never touches the live database: the target name must contain restore|check|scratch|test and differ from $PGDATABASE.
#   ./restore-check.sh DUMPFILE TARGET_DATABASE [--keep]
set -euo pipefail
dump="${1:?dump file}"; target="${2:?target database}"; keep="${3:-}"

[[ "$target" =~ ^[a-z0-9_]*(restore|check|scratch|test)[a-z0-9_]*$ ]] || { echo "Refusing: '$target' must be lowercase and contain restore, check, scratch or test" >&2; exit 2; }
[[ -z "${PGDATABASE:-}" || "$target" != "$PGDATABASE" ]] || { echo "Refusing: the target is the live database" >&2; exit 2; }
[[ -f "$dump" ]] || { echo "No such file: $dump" >&2; exit 2; }
if [[ -f "$dump.sha256" ]]; then ( cd "$(dirname "$dump")" && sha256sum --check "$(basename "$dump").sha256" ) || { echo "Checksum mismatch" >&2; exit 1; }; fi

q() { psql --no-psqlrc --tuples-only --no-align --set ON_ERROR_STOP=1 --dbname "$1" --command "$2"; }
q postgres "DROP DATABASE IF EXISTS $target" >/dev/null
q postgres "CREATE DATABASE $target" >/dev/null
cleanup() { [[ "$keep" == "--keep" ]] || q postgres "DROP DATABASE IF EXISTS $target" >/dev/null; }
trap cleanup EXIT

pg_restore --exit-on-error --no-owner --no-privileges --dbname "$target" "$dump"
echo "migration version: $(q "$target" 'SELECT version_num FROM alembic_version')"
for t in zones users hourly_power_entries audit_logs; do echo "$t: $(q "$target" "SELECT count(*) FROM $t")"; done
fail=0
check() { n="$(q "$target" "$2")"; echo "$1: $n"; [[ "$n" -ge 1 ]] || { echo "MISSING: $1" >&2; fail=1; }; }
check "no-overlap constraint present" "SELECT count(*) FROM pg_constraint WHERE conname = 'ex_feeder_assignment_no_overlap'"
check "user triggers present" "SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal"
check "postgis installed" "SELECT count(*) FROM pg_extension WHERE extname = 'postgis'"
check "btree_gist installed" "SELECT count(*) FROM pg_extension WHERE extname = 'btree_gist'"
[[ "$fail" -eq 0 ]] || exit 1
echo "RESTORE CHECK PASSED (database $target)."
