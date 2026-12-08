#!/usr/bin/env bash
# BPMS verification gate for Ubuntu (including WSL2): runs every backend and frontend check and writes ONE report to paste back.
#
#   ./verify-all.sh                 full run (needs a throwaway PostgreSQL, see TEST_DATABASE_URL below)
#   ./verify-all.sh --preflight     only check the machine (tools, versions, database); runs no tests
#   ./verify-all.sh --unit-only     backend unit tests only (no database needed) + all frontend steps
#   ./verify-all.sh --smoke         also boot the API once and call /health, /health/ready and /openapi.json
#   ./verify-all.sh --help
#
# It never stops at the first failure. It writes:
#   verify-output/<step>.log   full output of each step (passwords redacted)
#   verify-report.txt          summary table + tails of every step   <-- paste this file's contents
#
# What it changes on disk: `uv sync` (backend/.venv) and `npm install` (frontend/node_modules, and package-lock.json the first
# time; use --skip-install to avoid npm). It never touches a database except through the pytest suite and --smoke (read-only).
#
# SAFETY: the integration suite ends with a downgrade to base (test_migrations). The script therefore REFUSES to run pytest
# against a database whose name does not contain "test". Use a throwaway database, for example:
#   export TEST_DATABASE_URL="postgresql+psycopg://bpms_test:PASSWORD@localhost:5432/bpms_test"
# Without TEST_DATABASE_URL pytest still runs but every integration test is SKIPPED, which proves nothing about the database code.
#
# Exit status: 0 when no gate step failed, 1 otherwise, 2 for bad usage. "Advisory" steps (ruff, ruff format, mypy) are the
# project's lint baseline (docs/development_status.md, LINT policy); their failures are reported as WARN and counted separately.

set -u
set -o pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_DIR="$ROOT/verify-output"
REPORT="$ROOT/verify-report.txt"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"

SKIP_BACKEND=0; SKIP_FRONTEND=0; SKIP_INSTALL=0; UNIT_ONLY=0; SMOKE=0; PREFLIGHT_ONLY=0; VERBOSE=0; TAIL_LINES=40
SMOKE_PORT="${SMOKE_PORT:-8765}"

usage() { sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; }

while [ $# -gt 0 ]; do
  case "$1" in
    --skip-backend) SKIP_BACKEND=1 ;;
    --skip-frontend) SKIP_FRONTEND=1 ;;
    --skip-install) SKIP_INSTALL=1 ;;
    --unit-only) UNIT_ONLY=1 ;;
    --smoke) SMOKE=1 ;;
    --preflight) PREFLIGHT_ONLY=1 ;;
    --verbose) VERBOSE=1 ;;
    --tail) shift; TAIL_LINES="${1:-40}" ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

RESULTS=()          # "STATUS|CODE|SECONDS|NAME|NOTE|LOGFILE"
FAILS=0; WARNS=0

# ------------------------------------------------------------------------------------------------ helpers
redact() { sed -E 's#(://[^:/@[:space:]]+):[^@[:space:]]+@#\1:***@#g'; }
slug() { echo "$1" | tr '[:upper:]' '[:lower:]' | sed -E 's/[^a-z0-9]+/-/g; s/^-+|-+$//g'; }
have() { command -v "$1" >/dev/null 2>&1; }
ver() { if have "$1"; then "$@" 2>&1 | head -n 1; else echo "NOT FOUND"; fi; }
add_result() { RESULTS+=("$1|$2|$3|$4|$5|$6"); }

# run_step NAME DIR [--advisory|--info] [--note TEXT] -- COMMAND...
run_step() {
  local name="$1" dir="$2"; shift 2
  local advisory=0 info=0 note=""
  while [ "$1" != "--" ]; do
    case "$1" in
      --advisory) advisory=1 ;;
      --info) info=1 ;;
      --note) shift; note="$1" ;;
    esac
    shift
  done
  shift
  local log="$OUT_DIR/$(slug "$name").log"
  echo "==> $name   ($*)"
  local start=$SECONDS code
  if [ "$VERBOSE" -eq 1 ]; then
    { (cd "$dir" && "$@") 2>&1; } | redact | tee "$log"; code=${PIPESTATUS[0]}
  else
    { (cd "$dir" && "$@") 2>&1; } | redact > "$log"; code=${PIPESTATUS[0]}
  fi
  local secs=$((SECONDS - start)) status="PASS"
  if [ "$code" -ne 0 ]; then
    if [ "$advisory" -eq 1 ]; then status="WARN"; WARNS=$((WARNS + 1)); else status="FAIL"; FAILS=$((FAILS + 1)); fi
  fi
  [ "$info" -eq 1 ] && status="INFO"
  add_result "$status" "$code" "$secs" "$name" "$note" "$log"
  echo "    $status (exit $code, ${secs}s)"
}

skip_step() { echo "==> $1   SKIPPED: $2"; add_result "SKIPPED" "-" 0 "$1" "$2" ""; }

# ------------------------------------------------------------------------------------------------ environment header
HEADER=()
HEADER+=("BPMS verification report - $(date '+%Y-%m-%d %H:%M:%S')")
HEADER+=("Project root: $ROOT")
if grep -qi microsoft /proc/version 2>/dev/null; then HEADER+=("Platform: WSL2 ($(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-unknown}"))"); else HEADER+=("Platform: $(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-$(uname -s)}")"); fi
HEADER+=("node:   $(ver node --version)")
HEADER+=("npm:    $(ver npm --version)")
HEADER+=("python: $(ver python3 --version)")
HEADER+=("uv:     $(ver uv --version)")
HEADER+=("psql:   $(ver psql --version)")
DB_URL="${TEST_DATABASE_URL:-}"
if [ -n "$DB_URL" ]; then HEADER+=("TEST_DATABASE_URL: set ($(echo "$DB_URL" | redact))"); else HEADER+=("TEST_DATABASE_URL: NOT SET -> integration tests will be SKIPPED"); fi
if [ -f "$FRONTEND/package-lock.json" ]; then HEADER+=("package-lock.json present: yes"); else HEADER+=("package-lock.json present: no (npm install will create it; keep it)"); fi
for l in "${HEADER[@]}"; do echo "$l"; done

# ------------------------------------------------------------------------------------------------ preflight
PRE_PROBLEMS=0
pre() { # pre OK|PROBLEM|NOTE message
  case "$1" in OK) echo "  [ok]      $2" ;; PROBLEM) echo "  [PROBLEM] $2"; PRE_PROBLEMS=$((PRE_PROBLEMS + 1)) ;; *) echo "  [note]    $2" ;; esac
}
version_ge() { # version_ge FOUND MIN  (dotted numbers)
  [ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -n 1)" = "$2" ]
}

preflight() {
  echo; echo "PREFLIGHT"
  case "$ROOT" in /mnt/[a-z]/*) pre PROBLEM "The project is on the Windows drive ($ROOT). Under WSL2 copy it into your Linux home (cp -r) : file watching, permissions and speed are much worse on /mnt/c." ;; *) pre OK "Project is on the Linux filesystem" ;; esac
  if have python3; then
    local py; py="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
    version_ge "$py" 3.12 && pre OK "python3 $py (>= 3.12)" || pre PROBLEM "python3 $py is older than 3.12 (uv can install one: uv python install 3.12)"
  else pre PROBLEM "python3 not found (sudo apt install python3)"; fi
  if have uv; then pre OK "uv present"; else pre PROBLEM "uv not found (curl -LsSf https://astral.sh/uv/install.sh | sh)"; fi
  if have node; then
    local nv; nv="$(node --version | sed 's/^v//')"
    version_ge "$nv" 22.18 && pre OK "node $nv (>= 22.18)" || pre PROBLEM "node $nv is older than 22.18 (the frontend tests run TypeScript natively; install Node 22 LTS or newer)"
  else pre PROBLEM "node not found"; fi
  have npm && pre OK "npm present" || pre PROBLEM "npm not found"
  if have psql; then pre OK "psql present"; else pre NOTE "psql not found: the database checks below are skipped (sudo apt install postgresql-client)"; fi
  if [ -n "$DB_URL" ]; then
    local name; name="$(echo "$DB_URL" | sed -E 's/\?.*$//; s#^.*/##')"
    case "$name" in *test*) pre OK "database name '$name' looks like a throwaway test database" ;; *) pre PROBLEM "database name '$name' does not contain 'test': pytest will be REFUSED (it downgrades the schema to base)" ;; esac
    if have psql; then
      local pgurl; pgurl="$(echo "$DB_URL" | sed -E 's#^postgresql\+[a-z0-9]+://#postgresql://#')"
      if psql "$pgurl" -Atc "select 1" >/dev/null 2>&1; then
        pre OK "database reachable"
        local ext; ext="$(psql "$pgurl" -Atc "select name from pg_available_extensions where name in ('postgis','btree_gist') order by 1" 2>/dev/null | tr '\n' ' ')"
        case "$ext" in *btree_gist*postgis*|*postgis*btree_gist*) pre OK "extensions available: $ext" ;; *) pre PROBLEM "extensions missing on the server (found: ${ext:-none}); install postgresql-16-postgis-3 and postgresql-contrib" ;; esac
        local have_ext; have_ext="$(psql "$pgurl" -Atc "select extname from pg_extension where extname in ('postgis','btree_gist') order by 1" 2>/dev/null | tr '\n' ' ')"
        case "$have_ext" in *btree_gist*postgis*|*postgis*btree_gist*) pre OK "extensions created in this database" ;; *) pre NOTE "extensions not yet created in this database (found: ${have_ext:-none}). A non-superuser cannot create postgis: run  sudo -u postgres psql -d $name -c 'CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS btree_gist;'" ;; esac
      else pre PROBLEM "cannot connect to the database (is PostgreSQL running? sudo service postgresql start)"; fi
    fi
  else pre NOTE "TEST_DATABASE_URL not set: integration tests will be SKIPPED"; fi
  [ -f "$BACKEND/.env" ] && pre OK "backend/.env exists" || pre NOTE "backend/.env not found (only needed for --smoke, the API and seed_demo)"
  echo "  preflight problems: $PRE_PROBLEMS"
}

preflight
if [ "$PREFLIGHT_ONLY" -eq 1 ]; then
  [ "$PRE_PROBLEMS" -eq 0 ] && exit 0 || exit 1
fi

mkdir -p "$OUT_DIR"

# ------------------------------------------------------------------------------------------------ backend
echo
if [ "$SKIP_BACKEND" -eq 1 ]; then
  skip_step "backend (all)" "--skip-backend"
elif [ ! -d "$BACKEND" ]; then
  skip_step "backend (all)" "backend folder not found next to the script"
else
  run_step "backend uv sync" "$BACKEND" -- uv sync
  if [ "$UNIT_ONLY" -eq 1 ]; then
    run_step "backend pytest (unit only)" "$BACKEND" --note "no database: integration tests NOT run" -- uv run pytest tests/unit -q -rs
  else
    DB_OK=1
    if [ -n "$DB_URL" ]; then
      DB_NAME="$(echo "$DB_URL" | sed -E 's/\?.*$//; s#^.*/##')"
      case "$DB_NAME" in
        *test*) ;;
        *) DB_OK=0; FAILS=$((FAILS + 1))
           echo "==> backend pytest   REFUSED: database name '$DB_NAME' does not contain 'test'"
           add_result "REFUSED" "-" 0 "backend pytest" "database name '$DB_NAME' does not contain 'test'. test_migrations downgrades to base. Use a throwaway database." "" ;;
      esac
    fi
    if [ "$DB_OK" -eq 1 ]; then
      NOTE="integration tests RUN"; [ -z "$DB_URL" ] && NOTE="WARNING: TEST_DATABASE_URL not set, integration tests SKIPPED"
      run_step "backend pytest" "$BACKEND" --note "$NOTE" -- uv run pytest -q -rs
    fi
  fi
  run_step "backend ruff check (statistics)" "$BACKEND" --advisory --note "lint baseline" -- uv run ruff check . --statistics
  run_step "backend ruff format check" "$BACKEND" --advisory --note "format baseline" -- uv run ruff format --check .
  run_step "backend mypy" "$BACKEND" --advisory --note "typing baseline" -- uv run mypy app
  run_step "backend pip-audit" "$BACKEND" -- uv run pip-audit
  run_step "backend contract check" "$BACKEND" -- uv run python -m scripts.export_frontend_contract --check
  run_step "backend grants file check" "$BACKEND" -- uv run python -m scripts.db_grants --check
fi

# ------------------------------------------------------------------------------------------------ smoke (optional)
if [ "$SMOKE" -eq 1 ]; then
  echo
  if [ "$SKIP_BACKEND" -eq 1 ] || [ ! -f "$BACKEND/.env" ]; then
    skip_step "smoke: boot the API" "needs backend/.env and the backend enabled (see the manual, section 6)"
  else
    SMOKE_LOG="$OUT_DIR/smoke-api-server.log"
    ( cd "$BACKEND" && exec uv run uvicorn app.main:app --host 127.0.0.1 --port "$SMOKE_PORT" ) >"$SMOKE_LOG" 2>&1 &
    API_PID=$!
    stop_api() { kill "$API_PID" 2>/dev/null; pkill -f "uvicorn app.main:app --host 127.0.0.1 --port $SMOKE_PORT" 2>/dev/null; wait "$API_PID" 2>/dev/null; }
    trap stop_api EXIT
    UP=0
    for _ in $(seq 1 40); do
      if curl -fsS "http://127.0.0.1:$SMOKE_PORT/health" >/dev/null 2>&1; then UP=1; break; fi
      kill -0 "$API_PID" 2>/dev/null || break
      sleep 1
    done
    if [ "$UP" -eq 1 ]; then
      run_step "smoke: GET /health" "$ROOT" -- curl -fsS "http://127.0.0.1:$SMOKE_PORT/health"
      run_step "smoke: GET /health/ready" "$ROOT" --note "200 = database, postgis and btree_gist are available" -- curl -fsS "http://127.0.0.1:$SMOKE_PORT/health/ready"
      run_step "smoke: GET /openapi.json" "$ROOT" -- bash -c "curl -fsS http://127.0.0.1:$SMOKE_PORT/openapi.json | python3 -c 'import json,sys; d=json.load(sys.stdin); print(len(d[\"paths\"]), \"paths\")'"
      run_step "smoke: protected route refuses anonymous" "$ROOT" --note "expects HTTP 401" -- bash -c "test \"\$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$SMOKE_PORT/api/v1/auth/me)\" = 401"
    else
      echo "==> smoke: boot the API   FAIL (did not answer /health; see $SMOKE_LOG)"
      tail -n 30 "$SMOKE_LOG" | redact > "$OUT_DIR/smoke-boot-the-api.log"
      add_result "FAIL" "1" 0 "smoke: boot the API" "the server log tail is in the log file" "$OUT_DIR/smoke-boot-the-api.log"
      FAILS=$((FAILS + 1))
    fi
    stop_api; trap - EXIT
  fi
fi

# ------------------------------------------------------------------------------------------------ frontend
echo
if [ "$SKIP_FRONTEND" -eq 1 ]; then
  skip_step "frontend (all)" "--skip-frontend"
elif [ ! -d "$FRONTEND" ]; then
  skip_step "frontend (all)" "frontend folder not found next to the script"
else
  if [ "$SKIP_INSTALL" -eq 1 ]; then skip_step "frontend npm install" "--skip-install"; else run_step "frontend npm install" "$FRONTEND" -- npm install; fi
  run_step "frontend installed versions" "$FRONTEND" --info --note "zod 4 and react-router-dom 7 are the bumps to watch" -- npm ls zod react-router-dom react vite vitest --depth=0
  run_step "frontend typecheck" "$FRONTEND" -- npm run typecheck
  run_step "frontend lint" "$FRONTEND" -- npm run lint
  run_step "frontend test (core + ui)" "$FRONTEND" -- npm test
  run_step "frontend build" "$FRONTEND" -- npm run build
  run_step "frontend check bundle" "$FRONTEND" -- npm run check:bundle
  run_step "frontend check contract" "$FRONTEND" -- npm run check:contract
  run_step "frontend check docs" "$FRONTEND" -- npm run check:docs
  run_step "frontend npm audit (prod, high)" "$FRONTEND" -- npm audit --omit=dev --audit-level=high
fi

# ------------------------------------------------------------------------------------------------ report
{
  for l in "${HEADER[@]}"; do echo "$l"; done
  echo
  echo "SUMMARY"
  echo "-------"
  for r in "${RESULTS[@]}"; do
    IFS='|' read -r status code secs name note log <<<"$r"
    line="$(printf '%-8s exit=%-3s %6ss  %s' "$status" "$code" "$secs" "$name")"
    [ -n "$note" ] && line="$line   [$note]"
    echo "$line"
  done
  echo
  echo "Steps: ${#RESULTS[@]}   FAIL: $FAILS   WARN (lint/type baseline): $WARNS   preflight problems: $PRE_PROBLEMS"
  echo
  echo "DETAILS (tail of each step; full logs are in verify-output/)"
  echo "-------"
  for r in "${RESULTS[@]}"; do
    IFS='|' read -r status code secs name note log <<<"$r"
    keep="$TAIL_LINES"
    [ "$status" = "PASS" ] && keep=8
    [ "$status" = "SKIPPED" ] || [ "$status" = "REFUSED" ] && keep=3
    if [ "$status" = "FAIL" ] || [ "$status" = "WARN" ]; then
      case "$name" in *"ruff check"*|*mypy*|*lint*|*typecheck*) keep=$((TAIL_LINES * 2)) ;; esac
    fi
    echo
    echo "### $name  [$status, exit $code]"
    if [ -n "$log" ] && [ -f "$log" ]; then
      total="$(wc -l < "$log")"
      if [ "$total" -gt "$keep" ]; then echo "... ($((total - keep)) earlier lines omitted; see $log)"; fi
      tail -n "$keep" "$log"
    else
      echo "$note"
    fi
  done
} | redact > "$REPORT"

echo
echo "Done. FAIL: $FAILS   WARN: $WARNS   of ${#RESULTS[@]} steps."
echo "Paste the contents of  $REPORT  into the chat."
echo "Reminder: if the report says integration tests were SKIPPED, the backend result proves nothing."
[ "$FAILS" -eq 0 ] && exit 0 || exit 1
