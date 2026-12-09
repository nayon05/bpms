# BPMS on Ubuntu (WSL2): environment setup and testing manual

Written 2026-12-04 for the project snapshot `bpms-phase11-fix21-b8` (Alembic head **0028**).
Audience: the person who installs BPMS on a Windows PC under WSL2 to test it. No programming knowledge is needed, but you will type commands.

## 0. Read this first: what is and is not proven

* **Most of this code has never run against its real dependencies.** What has run: the backend suite on Windows with PostgreSQL 18 (`1137 passed, 1 failed, 3 skipped`, task7 tree) and the frontend checks (`229` component tests, typecheck, lint, build). Everything added since then (Phase A, B1, B5, B6, B7, B8: migrations **0026, 0027, 0028**, the grace period, holiday calendar revisions, TOU assignment history, the unscheduled-PBS list) has only been checked with a stand-in test runner and pure logic. **Expect first-run failures there**, mostly in the new migrations and the new integration tests. That is what this manual is for: find them, send them back, get them fixed.
* **Linux may behave differently from Windows.** Three tests were skipped on Windows (file permissions, `time.tzset`). On Ubuntu they will run for the first time.
* **Nothing here uses real data.** Demo data is synthetic. The business has not approved a definition of demand, so forecasts are experimental and must never be presented as official or accurate.
* Do **not** use this setup for production. It uses development settings.

## 1. What you will have at the end

```
Windows 10/11
 └─ WSL2 · Ubuntu 24.04 LTS
     ├─ PostgreSQL 16 + PostGIS      port 5432   databases: bpms (development), bpms_test (throwaway, used by the automated tests)
     ├─ API  (FastAPI/uvicorn)       http://localhost:8000      /docs = interactive API page
     ├─ Worker (jobs: forecasts, training, scans, housekeeping)
     └─ Frontend (Vite dev server)   http://localhost:5173      <- the screen you use in your Windows browser
```

Two kinds of testing:

1. **Automated gate**: one command, `./verify-all.sh`, runs every backend and frontend check and writes `verify-report.txt` (section 7).
2. **Manual functional tests**: click-through and API tests with expected results (section 9).

## 2. Prerequisites

| Item | Requirement |
|---|---|
| Windows | 10 (build 19044 or newer) or 11, virtualization enabled in BIOS |
| RAM / disk | 8 GB RAM minimum (16 GB better), 15 GB free disk |
| Ubuntu | 24.04 LTS (22.04 also works if you install PostgreSQL 16 from the PostgreSQL apt repository; this manual assumes 24.04) |
| Internet | needed for installation (apt, uv, npm, PyPI) |

### 2.1 Install WSL2 and Ubuntu (Windows PowerShell, as Administrator)

```powershell
wsl --install -d Ubuntu-24.04
wsl --set-default-version 2
wsl -l -v          # Ubuntu-24.04 must show VERSION 2
```
Restart if Windows asks, then open "Ubuntu 24.04" from the Start menu and create your Linux user. Everything below is typed **inside Ubuntu** unless it says PowerShell.

### 2.2 Turn on systemd (so PostgreSQL starts like a normal service)

```bash
cat /etc/wsl.conf 2>/dev/null
sudo tee /etc/wsl.conf >/dev/null <<'EOF'
[boot]
systemd=true
EOF
```
Then, in **PowerShell**: `wsl --shutdown`, and reopen Ubuntu. Check: `ps -p 1 -o comm=` must print `systemd`.
If you cannot use systemd, everything still works; replace `sudo systemctl start postgresql` with `sudo service postgresql start` and run it after every Windows restart.

### 2.3 Give WSL enough memory (optional but recommended)

In Windows, create or edit `C:\Users\<you>\.wslconfig`:
```ini
[wsl2]
memory=8GB
processors=4
```
Run `wsl --shutdown` in PowerShell to apply.

### 2.4 Keep the project on the Linux disk

Work in your Linux home (`~/bpms`), **not** under `/mnt/c/...`. The Windows drive is slow from WSL, breaks file watching and file permissions, and the automated checks refuse to be comfortable there (the preflight reports a PROBLEM).

## 3. Install the tools

### 3.1 System packages
```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y curl git unzip ca-certificates build-essential openssl python3 python3-venv
```

### 3.2 PostgreSQL 16 with PostGIS
```bash
sudo apt install -y postgresql postgresql-contrib postgresql-16-postgis-3 postgresql-client
sudo systemctl enable --now postgresql       # no systemd: sudo service postgresql start
pg_isready                                   # expect: /var/run/postgresql:5432 - accepting connections
sudo -u postgres psql -c "select version();"
sudo -u postgres psql -c "select name, default_version from pg_available_extensions where name in ('postgis','btree_gist');"
```
The last query must list **both** `postgis` and `btree_gist`. If one is missing, the application will refuse to run (by design: the database rules need them).

> If you also run PostgreSQL on Windows, port 5432 may already be taken and WSL's localhost forwarding can send you to the Windows one. Stop the Windows service, or change the Linux port (`/etc/postgresql/16/main/postgresql.conf`, `port = 5433`) and use 5433 in every URL below.

### 3.3 uv (Python package manager used by the project)
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
exec bash -l                                  # reload the shell so `uv` is on PATH
uv --version
```
The project needs Python 3.12 or newer. Ubuntu 24.04 has 3.12. If `python3 --version` is older, run `uv python install 3.12`.

### 3.4 Node.js 22 LTS (the frontend needs 22.18 or newer)
```bash
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt install -y nodejs
node --version      # v22.18 or higher
npm --version
```

## 4. Create the databases

Two databases: `bpms` for development and `bpms_test` for the automated tests. **The tests rebuild and empty `bpms_test`** (the migration test downgrades it to nothing), which is why the script insists its name contains `test`.

```bash
DB_PASSWORD="$(openssl rand -hex 16)"          # letters and digits only: safe inside a database URL
sudo -u postgres psql <<SQL
CREATE ROLE bpms LOGIN PASSWORD '$DB_PASSWORD';
CREATE DATABASE bpms      OWNER bpms;
CREATE DATABASE bpms_test OWNER bpms;
SQL
for db in bpms bpms_test; do
  sudo -u postgres psql -d "$db" -c "CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS btree_gist;"
done
```
Why the extra step: only a superuser can create `postgis`. The migration says `CREATE EXTENSION IF NOT EXISTS`, which then does nothing and needs no privilege.

Save the credentials once, privately, and load them in every shell:
```bash
cat > ~/.bpms-env <<EOF
export BPMS_DB_PASSWORD='$DB_PASSWORD'
export TEST_DATABASE_URL='postgresql+psycopg://bpms:$DB_PASSWORD@localhost:5432/bpms_test'
EOF
chmod 600 ~/.bpms-env
grep -q bpms-env ~/.bashrc || echo '[ -f ~/.bpms-env ] && . ~/.bpms-env' >> ~/.bashrc
. ~/.bpms-env
PGPASSWORD="$BPMS_DB_PASSWORD" psql -h localhost -U bpms -d bpms_test -c "select extname from pg_extension order by 1;"
```
You must see `btree_gist` and `postgis` in the list. Never put these passwords in the project folder or in chat messages (the report redacts passwords in URLs, but do not rely on it).

## 5. Install the project

Copy the zip from Windows into Linux (adjust the Windows user name and file):
```bash
mkdir -p ~/bpms && cd ~/bpms
cp /mnt/c/Users/<you>/Downloads/bpms-phase11-fix21-b8.zip ~/ && unzip -q ~/bpms-phase11-fix21-b8.zip
ls            # CLAUDE.md  backend  frontend  docs  verify-all.sh ...
chmod +x verify-all.sh deploy/backup/*.sh
# If a script says "bad interpreter" or "\r": it picked up Windows line endings. Fix with:
#   sed -i 's/\r$//' verify-all.sh deploy/backup/*.sh
```
The zip has its files at the top level (no extra folder), so unzip inside an empty `~/bpms`.

### 5.1 Backend configuration file
```bash
cd ~/bpms/backend
cp ../.env.example .env
KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$KEY|" .env
sed -i "s|^DATABASE_URL=.*|DATABASE_URL=postgresql+psycopg://bpms:$BPMS_DB_PASSWORD@localhost:5432/bpms|" .env
mkdir -p var/artifacts && chmod 700 var/artifacts
grep -E "^(DATABASE_URL|SECRET_KEY|CORS_ORIGINS|ARTIFACT_DIR)=" .env | sed -E 's#(://[^:/@]+):[^@]+@#\1:***@#; s#^(SECRET_KEY=).+#\1***#'
chmod 600 .env
```
Leave `CORS_ORIGINS` and `TRUSTED_PROXIES=[]` as they are: the frontend dev server forwards `/api` to the backend, so no CORS setup is needed. `APP_ENV` is not a setting of the application.

### 5.2 Install dependencies
```bash
cd ~/bpms/backend  && uv sync            # creates backend/.venv (a few minutes the first time)
cd ~/bpms/frontend && npm install        # creates node_modules and, the first time, package-lock.json (keep it)
```

## 6. First run of the development system

### 6.1 Build the database schema
```bash
cd ~/bpms/backend
uv run alembic current                   # empty on a new database
uv run alembic upgrade head              # runs migrations 0001 ... 0028
uv run alembic current                   # must print: 0028 (head)
```
**If `upgrade head` fails**, stop and send me the full error: it is the most valuable thing this manual can find (the migrations 0025 to 0028 have never run). Do not delete the database to "fix" it.

Check the schema yourself:
```bash
PGPASSWORD="$BPMS_DB_PASSWORD" psql -h localhost -U bpms -d bpms -c "select version_num from alembic_version;" -c "\dt" | head -60
```

### 6.2 First administrator
```bash
uv run python -m scripts.create_superuser admin@example.test
# Password: (typed, hidden)   at least 12 characters; not repetitive; must not contain the email name
```

### 6.3 Optional: the least-privilege database role (recommended once, as in production)
The API and worker should connect as `bpms_app`, which cannot edit the audit log or change the schema.
```bash
export APP_DB_PASSWORD="$(openssl rand -hex 16)"
export DATABASE_ADMIN_URL="postgresql+psycopg://bpms:$BPMS_DB_PASSWORD@localhost:5432/bpms"
uv run python -m scripts.db_grants --apply
uv run python -m scripts.db_grants --verify
sed -i "s|^DATABASE_URL=.*|DATABASE_URL=postgresql+psycopg://bpms_app:$APP_DB_PASSWORD@localhost:5432/bpms|" .env
echo "APP_DB_PASSWORD=$APP_DB_PASSWORD  <- write this down privately"
```
Re-run `--apply` and `--verify` after every new migration (new tables need grants). Skip this section if you only want a first look; then the API connects as the owner `bpms`.
Only a SCRAM-SHA-256 hash of the password reaches PostgreSQL. The role is cluster-wide: `bpms` and `bpms_test` share it and its password.

To run the opt-in least-privilege tests (`tests/integration/test_least_privilege_role.py`), also export, in a private mode-600 file:
`TEST_DB_ADMIN_URL` = an owner or superuser URL for **the same host, port and database as `TEST_DATABASE_URL`** (a name containing `test`;
anything else fails every test), and `TEST_APP_ROLE_PASSWORD` = the **current** `bpms_app` password (the tests never change it, so the
development API keeps working; a wrong value fails with an explanation).

### 6.4 Optional: synthetic demo data (development database only)
```bash
cd ~/bpms/backend
APP_ENV=development uv run python -m scripts.seed_demo --dry-run          # shows what it would create, touches nothing
APP_ENV=development uv run python -m scripts.seed_demo                     # creates zones, PBS, grids, feeders, ~70 days of entries
# add  --with-demo-geography  for placeholder map points,  --approve-demo-target  to approve the demo forecasting target
```
It prints random passwords for demo users **once**: copy them immediately. It refuses to run twice on the same database. The demo data creates **no schedule assignments**, so entries cannot be edited until you assign an operational schedule (test D below).

### 6.5 Start the three programs (three Ubuntu terminals, or `tmux`)
```bash
# Terminal 1: API
cd ~/bpms/backend && uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
# Terminal 2: worker (serves every job type: forecasts, training, anomaly scans, housekeeping, drift checks)
cd ~/bpms/backend && uv run python -m workers.main
# Terminal 3: frontend
cd ~/bpms/frontend && npm run dev
```
Open **http://localhost:5173** in the Windows browser (WSL2 forwards `localhost`). If it does not load, run `npm run dev -- --host` and browse to the address printed, or use the WSL address from `hostname -I`.

Quick health checks (a fourth terminal):
```bash
curl -s http://localhost:8000/health ; echo
curl -s http://localhost:8000/health/ready ; echo      # 200 and "ready" only when the database, postgis and btree_gist are all fine
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8000/api/v1/auth/me     # 401: protected routes refuse anonymous callers
```
Interactive API page: **http://localhost:8000/docs** (use "Authorize" and paste an access token to call protected routes).

## 7. Automated verification: `./verify-all.sh`

`verify-all.sh` sits in the project root. It never stops at the first failure, redacts passwords, and writes the report you send back.

```bash
cd ~/bpms
./verify-all.sh --preflight        # 1) check the machine only (tools, versions, database, extensions). Fix every [PROBLEM] first.
./verify-all.sh --unit-only        # 2) quick first run: unit tests (no database) + all frontend steps
./verify-all.sh                    # 3) the full gate (needs TEST_DATABASE_URL: section 4)
./verify-all.sh --smoke            #    full gate + boot the API once and call /health, /health/ready, /openapi.json
```
Options: `--skip-backend`, `--skip-frontend`, `--skip-install` (no `npm install`), `--verbose` (show output live), `--tail N` (lines kept per step in the report), `--help`.
Output: `verify-report.txt` (paste this back) and `verify-output/*.log` (full logs). Exit status: 0 = no gate step failed, 1 = something failed.

### 7.1 How to read the report

| Status | Meaning |
|---|---|
| PASS | the step succeeded |
| FAIL | a gate step failed: must be fixed |
| WARN | an **advisory** step failed (ruff, ruff format, mypy): the known lint/typing baseline, tracked separately; not a gate |
| REFUSED | pytest was not run because the database name does not contain `test` |
| SKIPPED | not run (the reason is shown) |
| INFO | informational only |

**Two things make a "green" backend meaningless**: `TEST_DATABASE_URL` not set (all integration tests SKIPPED) and a step marked SKIPPED/REFUSED. The report says so in the pytest line's note.

### 7.2 What to expect on the first run

| Step | Last known real result (Windows, task7 tree) | What to expect now |
|---|---|---|
| backend pytest | 1137 passed, 1 failed (metrics test, fixed since), 3 skipped | the 3 skipped Linux-capable tests now **run**; new failures are likely in tests for migrations 0026 to 0028 and Phase A/B1/B5/B7/B8 integration tests (never run). Send every failure |
| ruff check / format / mypy | 127 errors / 261 files / 9 errors (7 are missing type stubs for `openpyxl` and `reportlab`) | WARN, similar numbers; new files should not add many. Not a gate |
| pip-audit, contract check, grants file check | passed | pass |
| frontend typecheck, lint, test, build, bundle | all passed (229 tests; 148.7 kB gzip of 250) | the new React code (grace card, coverage card, import/late-reason changes) was **never compiled**: errors here are plausible |
| npm audit (prod, high) | 0 vulnerabilities | pass |

Do not "fix" failures by deleting tests or editing the database by hand. Send the report.

## 8. Opening the report for me: what to send back

1. The whole `verify-report.txt` (it is long on purpose; passwords are redacted).
2. For each FAIL: the matching file from `verify-output/` if the tail is cut.
3. The section 9 results table (below), with only the cases that FAILED or looked wrong, plus what you saw on screen.
4. Output of `uv run alembic current` and, if migrations failed, the full error.

## 9. Manual functional test plan

Tools: the browser (screens), `/docs` or `curl` (API-only features), `psql` (database checks).
Mark every case PASS / FAIL / BLOCKED with a note. A case that cannot run because an earlier one failed is BLOCKED, not PASS.
Use the **demo database** or a fresh one. Use **test emails ending in `@example.test`**.

> Each log-in below needs a password that satisfies the policy (12 or more characters). The Users screen shows the temporary password once; copy it then.

### A. Platform and sign-in

| ID | Steps | Expected |
|---|---|---|
| A1 | `curl localhost:8000/health` and `/health/ready` | both answer 200; `ready` mentions the database is fine |
| A2 | Open `http://localhost:8000/docs` | the API page loads and lists the routes |
| A3 | `curl -i localhost:8000/api/v1/auth/me` | 401 |
| A4 | Browser `http://localhost:5173`, sign in as the administrator | lands on a home page; the menu on the left shows Administration items including *Operational schedules*, *Users*, *Audit log* |
| A5 | Create a throwaway user (B1) and enter a wrong password **5 times**, then the right one | every failure shows the **same** generic message (it never reveals whether the account exists or is locked). After 5 failures even the right password is refused for about a minute (the wait doubles on further failures, up to 15 minutes); the *Users* screen shows the lock. Many failures from one computer can also answer 429 with a wait time. **Never test this on the administrator account** |
| A6 | Sign out, press the browser back button | you are sent to the sign-in page; no data is shown |

### B. Users and roles (as SUPER_ADMIN)

| ID | Steps | Expected |
|---|---|---|
| B1 | *Users*: create a PBS_ADMIN, a PBS_OPERATOR and a REPORT_VIEWER, each assigned to a PBS (create the PBS first: C1) | created; a one-time temporary password is shown once; closing the dialog hides it for good. A new user must **change that password at the first sign-in** before anything else works (until then the API answers 403 `password_change_required`; this rule was written but never run, so note exactly what happens) |
| B2 | Sign in as each new user | each sees only the menu items allowed by `docs/screen-permissions.md` (operators: no Users or Audit; viewers: no entry screens) |
| B3 | As PBS_ADMIN open *Users* | sees only users of the own PBS; cannot create a SUPER_ADMIN |
| B4 | As PBS_ADMIN open the address `/admin/schedules` directly | access refused (schedules are SUPER_ADMIN only) |
| B5 | As SUPER_ADMIN deactivate the operator, then try to sign in as the operator | sign-in refused; reactivating restores it |

### C. Master data (SUPER_ADMIN)

| ID | Steps | Expected |
|---|---|---|
| C1 | Create Zone Z1; PBS "Test PBS A" (code TPA) in Z1; PBS B (code TPB) in Z1 | saved; the PBS list shows both |
| C2 | Create Grid G1 and feeders F1 and F2 in G1 | saved; a feeder cannot change its grid afterwards |
| C3 | *Feeder assignments*: assign F1 to TPA from the first of this month (open-ended) | saved |
| C4 | Assign F1 to TPB for a range that overlaps | **refused** (overlap); message explains |
| C5 | Reassign F1 to TPB from a future date | the TPA assignment ends the day before; both rows visible; adjacent ranges are allowed |
| C6 | Delete a PBS that has an assignment | refused (still in use) |

### D. Operational schedule and unscheduled PBS (U-7, U-15, U-9 area)

| ID | Steps | Expected |
|---|---|---|
| D1 | *Operational schedules* page, section "PBS without a schedule" | TPA, TPB and every other PBS appear under **Operational schedule** and **Time-of-use** as "No schedule ever assigned"; the page says none is applied automatically |
| D2 | Assign the schedule `STANDARD-60-BEGINNING` to TPA from the day its feeder was assigned (first of the month) | allowed for a PBS **without entries**; TPA leaves the operational list |
| D3 | After saving an hourly value for TPA (test E4), try to assign a *new* operational schedule to TPA starting **today** | refused: it must start after today (this stays the rule for operational schedules) |
| D4 | Assign the schedule to TPB starting tomorrow | accepted; TPB shows as "starts later" for today, and covered if you change the date filter through the API (`GET /api/v1/schedule-coverage?kind=OPERATIONAL&as_of=<tomorrow>`) |
| D5 | "Assign to all without schedule" action | assigns only to PBS without any assignment; each result is listed; nothing else changes |

### E. Hourly entry and workflow (U-3, U-14, D-03)

Needs: TPA with a feeder assignment (C3) and an operational schedule (D2). Sign in as the **operator**.

| ID | Steps | Expected |
|---|---|---|
| E1 | *Hourly entry*, choose TPA and today | hours that have not ended are read-only with "Opens at HH:MM"; ended hours are editable |
| E2 | Type a value in an hour that ended **more than 15 minutes ago** | the form asks for **"Reason for late entry"**; Save stays disabled |
| E3 | Reason of 9 characters; then 10; then 200; then 201 | 9: "too short" and Save disabled; 10 and 200: accepted; 201: "too long" |
| E4 | Save with a valid reason | saved as DRAFT; the summary counts the late items |
| E5 | In the entry review screen, open the entry's history | shows a "Late entry" badge, the reason and the server time |
| E6 | Operator submits the entry | status SUBMITTED |
| E7 | **Operator** (or the submitter) tries to approve | operators cannot (no permission) |
| E8 | PBS admin A **submits** an entry, then tries to approve **their own** | **refused** with "different person" (403 `self_approval_denied`); the entry stays SUBMITTED; as SUPER_ADMIN the *Audit log* shows an `entry.approve_denied` row for it. **The same applies to SUPER_ADMIN** |
| E9 | Another PBS admin B approves it | APPROVED |
| E10 | Take the operator's entry that admin B approved in E9. Admin B **corrects** it (a reason is required); then admin B tries to approve the corrected entry | refused (B is the corrector). The operator who submitted it cannot approve (no permission). **Admin A** (neither submitter nor corrector) can approve it. A person who is both the submitter and an approver is always refused |
| E11 | Lock an approved entry; try to edit it | refused; only SUPER_ADMIN can unlock, with a reason |
| E12 | *Import*: upload a small CSV (the dialog shows the expected columns), with and without a late reason | rows are checked before import; invalid rows are listed and nothing is half-saved |

### F. Grace period (U-5, U-10): SUPER_ADMIN

| ID | Steps | Expected |
|---|---|---|
| F1 | *Operational schedules* → "Grace period (global)" | shows 15 minutes in force, range 5 to 60, default 15, one baseline version |
| F2 | "Schedule a change": 4, then 61, then `abc`, then 30 with a time in the past | each refused with a clear message before sending |
| F3 | 30 minutes, effective tomorrow, reason "test" | accepted: listed as **Scheduled**; "in force" still 15 |
| F4 | A second change effective **earlier** than the first | refused (must come after every existing version) |
| F5 | "Cancel change" on the scheduled version | removed; the baseline cannot be cancelled |
| F6 | **Does the new grace apply?** At a time shortly before a full hour (say 14:50), schedule **60 minutes** effective 14:55 (Asia/Dhaka). After 15:00 enter the 14:00 hour at about 15:40 | no late reason is asked (grace 60 applies because the period ended after the change). Compare with the same action on a period that ended **before** 14:55: it still needs a reason |
| F7 | As PBS admin, call `GET /api/v1/operational-grace` | 403 |

### G. Time-of-use schedules, holiday calendar, assignment history (API only: no screens yet)

Get a token first (type the password when asked):
```bash
read -rsp "Admin password: " PW; echo
TOKEN=$(curl -s -X POST localhost:8000/api/v1/auth/login -H 'content-type: application/json' \
  -d "{\"email\":\"admin@example.test\",\"password\":\"$PW\"}" | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
API=localhost:8000/api/v1; H="Authorization: Bearer $TOKEN"
```
The bands below are **test data only** (the system has no default clock ranges; real ones come from the business).

| ID | Steps | Expected |
|---|---|---|
| G1 | (the `id` in the answer is the version id used in the next steps) `curl -s -X POST $API/tou-schedules -H "$H" -H 'content-type: application/json' -d '{"schedule_key":"TEST-TOU","bands":[{"day_type":"NORMAL","category":"SUPER_OFF_PEAK","start_minute":1380,"duration_minutes":420},{"day_type":"NORMAL","category":"OFF_PEAK","start_minute":360,"duration_minutes":660},{"day_type":"NORMAL","category":"PEAK","start_minute":1020,"duration_minutes":360}]}'` | 201 with an id and a version id |
| G2 | Activate: `curl -s -X POST $API/tou-schedule-versions/<VERSION_ID>/activate -H "$H"` | 200; the version is active and can no longer be edited |
| G3 | **U-15** First TOU assignment today for a PBS that **has entries**: `curl -s -X POST $API/pbs-tou-assignments -H "$H" -H 'content-type: application/json' -d '{"pbs_id":<TPA_ID>,"tou_schedule_version_id":<VERSION_ID>,"effective_from":"<TODAY>","reason":"first rollout"}'` | **201** (TPA has entries from E4) |
| G4 | The same request again for the same PBS and today | **409** `assignment_backdated` (only the first assignment may start today) |
| G5 | `curl -s "$API/pbs-tou-assignments/history?pbs_id=<TPA_ID>" -H "$H"` | a CREATED row with your user, time and reason "first rollout" |
| G6 | Cancel a **future** assignment without a reason: `curl -s -X DELETE "$API/pbs-tou-assignments/<ID>" -H "$H"` then with `?reason=entered%20in%20error` | without: 422; with: 204; history shows CANCELLED with the reason |
| G7 | `curl -s "$API/pbs-tou-assignments/as-known?at=<an instant before G3, ISO with Z>&pbs_id=<TPA_ID>" -H "$H"` and again with the current time | before: empty; now: the assignment; a time without a timezone: 422 |
| G8 | **U-9** Add a holiday far in the future: `-d '{"holiday_date":"2099-02-21","name":"Test holiday"}'` to `$API/tou-holidays` | 201 |
| G9 | Add a holiday dated **yesterday** without a reason, then with `"reason":"gazette notice"` | without: 422 `retroactive_reason_required`; with: 201 |
| G10 | `curl -s "$API/tou-holidays/revisions" -H "$H"` | numbered revisions (ADD, REVOKE), newest first; the retroactive one is flagged `retroactive: true` |
| G11 | `curl -s "$API/tou-holidays/calendar" -H "$H"`, then with `?revision=<an older number>` | the older revision shows the calendar as it was; a number beyond the latest: 404 |
| G12 | `curl -s "$API/schedule-coverage?kind=TOU&limit=100" -H "$H"` | lists PBS without a TOU schedule today with a reason; TPA is no longer listed after G3 |
| G13 | Same calls as the PBS admin | 403 |

### H. Reports, data quality, data flags

| ID | Steps | Expected |
|---|---|---|
| H1 | *Reports* → PBS report for TPA over this month, hourly and daily | totals match what you entered; missing values show as a dash, never 0 |
| H2 | Completeness and missing-data tabs | expected vs present hours; the late-day gaps are listed |
| H3 | A Grid report for G1 and a Zone report for Z1 | numbers agree with the PBS reports (no double counting) |
| H4 | *Data flags* (needs a few days of entries; the demo data has them) | unusual or repeated values are flagged as prompts, not as errors; reviewing needs the review permission (SUPER_ADMIN, PBS_ADMIN) |
| H5 | CSV export from a report | a file downloads; a cell that starts with `=` is neutralised |

### I. Forecasting (only with demo data; experimental)

| ID | Steps | Expected |
|---|---|---|
| I1 | Seed with `--approve-demo-target`, open *Target definitions* | the demo target shows as **demo / experimental** (not an approved business definition) |
| I2 | *Training runs* → request a run (the worker from 6.5 must be running) | status QUEUED then RUNNING then finished; a model **candidate** appears in *Models* |
| I3 | Promote the candidate | the promote dialog requires five explicit acceptance numbers (nothing is prefilled); promotion fails if they are not met |
| I4 | *Forecast dashboard* | shows forecasts with the data-quality status, **no prediction interval**, and no claim of accuracy |

### J. Security checks

| ID | Steps | Expected |
|---|---|---|
| J1 | Sign in as an operator of PBS A; call `GET $API/entries/<id of an entry of PBS B>` | **404**, not 403 |
| J2 | Edit the browser address to a screen you may not use | "not found" or "not allowed" screen; no data |
| J3 | `curl -i localhost:8000/metrics` (or wherever the metrics route is, see `/docs`) | 404 while `METRICS_TOKEN` is empty; 401 with a wrong token once it is set |
| J4 | Look in `backend/.env` permissions | `-rw-------` |
| J5 | In `psql` as `bpms_app` (if 6.3 done): `UPDATE audit_logs SET action='x';` | permission denied or "append-only" error |

### K. Database integrity (psql as `bpms`, inside a transaction you roll back)

```bash
PGPASSWORD="$BPMS_DB_PASSWORD" psql -h localhost -U bpms -d bpms
```
```sql
select version_num from alembic_version;                        -- 0028
select extname from pg_extension where extname in ('postgis','btree_gist');
BEGIN; UPDATE audit_logs SET action = 'x'; ROLLBACK;            -- error: append-only
BEGIN; DELETE FROM tou_holiday_calendar_revisions; ROLLBACK;    -- error: append-only
BEGIN; DELETE FROM pbs_tou_assignment_history; ROLLBACK;        -- error: append-only
BEGIN; UPDATE operational_grace_versions SET grace_minutes = 20 WHERE version_no = 1; ROLLBACK;   -- error: immutable
BEGIN; INSERT INTO operational_grace_versions (version_no, grace_minutes, effective_from, reason)
       VALUES (2, 4, now() + interval '1 day', 'bounds test'); ROLLBACK;      -- error: ck_grace_minutes (5 to 60)
select count(*) from hourly_power_entry_revisions;              -- grows with every value change
```
Every `ERROR` line above is the **expected** result (the database refusing). A statement that *succeeds* is a failure of the test.

### L. Backup and restore check

```bash
cd ~/bpms
export PGHOST=localhost PGUSER=bpms PGPASSWORD="$BPMS_DB_PASSWORD" PGDATABASE=bpms
./deploy/backup/backup.sh -o ~/bpms-backups -k 7
ls -l ~/bpms-backups                        # a .dump and a .sha256 file
```
The restore check drops and creates its scratch database through the `postgres` maintenance database and the dump re-creates `postgis`, which needs a superuser. For this **test installation only**, give `bpms` that right for the check and take it away again:
```bash
sudo -u postgres psql -c "ALTER ROLE bpms SUPERUSER;"
./deploy/backup/restore-check.sh ~/bpms-backups/bpms-bpms-<stamp>.dump bpms_restore_check
sudo -u postgres psql -c "ALTER ROLE bpms NOSUPERUSER;"
```
Expected: the check restores into a scratch database named `bpms_restore_check` (it refuses any other name and refuses the live database), prints the migration version (`0028`), row counts, and `RESTORE CHECK PASSED`; the scratch database is dropped at the end. (These scripts were written but never run; report anything odd.)

### M. Results table (copy and fill in)

| ID | Result (PASS / FAIL / BLOCKED) | What you saw (screen text, error, request id) |
|---|---|---|
| A1 | | |

## 10. Troubleshooting (WSL2 specific)

| Symptom | Cause and fix |
|---|---|
| `./verify-all.sh: Permission denied` | `chmod +x verify-all.sh` |
| `bad interpreter: /usr/bin/env bash^M` or `$'\r': command not found` | Windows line endings: `sed -i 's/\r$//' verify-all.sh` |
| `uv: command not found` after installing | open a new shell or `exec bash -l`; the installer adds `~/.local/bin` |
| `psql: could not connect` / `pg_isready` says no response | `sudo systemctl start postgresql` (or `sudo service postgresql start`). Without systemd, repeat after every Windows restart |
| `password authentication failed for user "bpms"` | wrong password in `.env` or `~/.bpms-env`; check `echo $BPMS_DB_PASSWORD`; reset with `sudo -u postgres psql -c "ALTER ROLE bpms PASSWORD 'new'"` and update both files |
| `permission denied to create extension "postgis"` | create the extensions as `postgres` (section 4) |
| `could not open extension control file ... postgis.control` | `sudo apt install postgresql-16-postgis-3`, then repeat section 4 |
| `/health/ready` returns 503 | read its message: it names the missing extension or the unreachable database |
| Frontend page blank / API errors in the browser | the API (terminal 1) is not running or is on another port; `npm run dev` proxies `/api` to `http://localhost:8000` |
| `http://localhost:5173` unreachable from Windows | `npm run dev -- --host` and use the printed address; or `hostname -I` for the WSL address |
| `EADDRINUSE: port 5173/8000/5432` | something else uses the port: `ss -ltnp | grep :8000`; stop it or change the port (`--port`) |
| `npm ERR! EACCES` | do not use `sudo npm`; `rm -rf frontend/node_modules` and run `npm install` as your user |
| Very slow commands | the project is on `/mnt/c`: move it into `~` (section 2.4) |
| Time-based tests flaky, clock wrong after sleep | `sudo hwclock -s` (WSL clocks can drift after Windows sleep) |
| Out of memory during `npm run build` or tests | raise `memory=` in `.wslconfig` (section 2.3) |
| `alembic upgrade head` fails | **do not** drop the database. Send the full error and `uv run alembic current` |
| Integration tests "SKIPPED" | `TEST_DATABASE_URL` is not set in this shell: `. ~/.bpms-env` |
| verify-all says REFUSED | the database name in `TEST_DATABASE_URL` does not contain `test`: this protects the real database |

## 11. Safe reset (test database only)

```bash
sudo -u postgres psql -c "DROP DATABASE IF EXISTS bpms_test;" -c "CREATE DATABASE bpms_test OWNER bpms;"
sudo -u postgres psql -d bpms_test -c "CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS btree_gist;"
```
The development database `bpms` is **never** dropped or recreated by these instructions. If you want a fresh one, create a differently named database (for example `bpms_dev2`) and point `DATABASE_URL` at it.

## 12. Known limits of this test setup

* Development servers only (no reverse proxy, no HTTPS, no systemd units for the API and worker). Production is Ubuntu LTS with systemd (a later task).
* The TOU administration screens do not exist yet: TOU schedules, holidays and TOU assignments are tested through the API (section G).
* Forecast data is synthetic; nothing on the forecasting screens is evidence of real accuracy.
* The business decisions still open (official holiday source and owner, the demand definition, emergency grace changes) are not testable here.
* `pip-audit` and `npm audit` need internet access.
