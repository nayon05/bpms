#!/usr/bin/env bash
# Logical backup of the BPMS database (and optionally the model-artifact directory). Linux/macOS twin of backup.ps1.
# Connection from the libpq environment (PGHOST PGPORT PGUSER PGDATABASE) and PGPASSWORD or ~/.pgpass; never a parameter.
#   ./backup.sh [-o OUTDIR] [-k KEEP] [-a ARTIFACT_DIR] [-d DATABASE]
set -euo pipefail

out="./backups"; keep=14; artifacts=""; db="${PGDATABASE:-}"
while getopts "o:k:a:d:" opt; do
  case "$opt" in o) out="$OPTARG";; k) keep="$OPTARG";; a) artifacts="$OPTARG";; d) db="$OPTARG";; *) exit 2;; esac
done
[[ -n "$db" ]] || { echo "Set PGDATABASE or pass -d" >&2; exit 2; }
[[ "$keep" =~ ^[0-9]+$ && "$keep" -ge 1 ]] || { echo "-k must be a positive integer" >&2; exit 2; }
command -v pg_dump >/dev/null && command -v pg_restore >/dev/null || { echo "install the PostgreSQL client tools" >&2; exit 2; }

mkdir -p "$out"; out="$(cd "$out" && pwd)"
if [[ -n "$artifacts" ]]; then
  artifacts="$(cd "$artifacts" && pwd)"
  case "$out/" in "$artifacts"/*) echo "-o must not be inside -a" >&2; exit 2;; esac
fi

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
dump="$out/bpms-${db}-${stamp}.dump"
pg_dump --format=custom --no-owner --no-privileges --file "$dump" --dbname "$db" || { rm -f "$dump"; echo "pg_dump failed" >&2; exit 1; }
pg_restore --list "$dump" >/dev/null || { echo "dump written but unreadable: $dump" >&2; exit 1; }
( cd "$out" && sha256sum "$(basename "$dump")" > "$(basename "$dump").sha256" )
if [[ -n "$artifacts" ]]; then
  tar -C "$artifacts" -czf "$out/artifacts-${stamp}.tar.gz" .
fi

# Retention: only our own file names; newest $keep sets survive.
ls -1 "$out" | grep -E '^bpms-[A-Za-z0-9_]+-[0-9]{8}T[0-9]{6}Z\.dump$' | sort -r | tail -n +"$((keep + 1))" | while read -r old; do
  ts="$(echo "$old" | grep -oE '[0-9]{8}T[0-9]{6}Z')"
  rm -f "$out/$old" "$out/$old.sha256" "$out/artifacts-${ts}.tar.gz" "$out/artifacts-${ts}.zip"
done
echo "Backup written: $dump"
