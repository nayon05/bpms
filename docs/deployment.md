# Deployment notes (backend/worker sections written in Phase 9; frontend section added in stage F14; the rest is completed in Phase 13)

## Processes
* **API**: `uv run uvicorn app.main:app` (behind a reverse proxy; see docs/security.md for the trusted-proxy caveat).
* **Workers** (separate processes, same server for now; they need only the database and the artifact directory, so they
  can move to another host unchanged):
  * `uv run python -m workers.main --types FORECAST`  - scheduled forecasts; also runs the hourly scheduler.
  * `uv run python -m workers.main --types TRAIN`     - training. Only ONE training job can run at a time (queue + unique index).
  Running them separately keeps long training from starving hourly forecasts. `--once` processes available jobs and exits.
* Resource controls: `WORKER_CPU_THREADS` caps OpenMP/BLAS threads (set before numeric libraries import) and the model fit;
  schedule training off-peak; one TRAIN job at a time.

## Supervision
**Production is Ubuntu 24.04 LTS with systemd (decision D-09).** The unit files are in `deploy/systemd/`; follow
"Ubuntu 24.04 production install (D-09)" below. A crash is safe: the lease expires and the job is requeued (training: one retry)
or failed. Windows remains a development platform only (a service manager such as NSSM could wrap the same commands).

## Artifact directory
`ARTIFACT_DIR` must be outside any web root and writable only by the worker account (directories are created 0700, files 0600
on POSIX; on Windows set ACLs equivalently). Artifacts are registered with a SHA-256 and verified before every load; scikit-learn
artifacts are joblib (pickle-based), so NEVER copy files into this directory by hand or load files not registered by the system.
If the worker moves to another host, give it the same directory (shared volume) or migrate artifacts and keep paths relative.

## Monitoring
`app.features.forecasting.monitoring.pipeline_status()` (exposed by the Phase 10 API) reports last successful forecast/training,
queue age, failures in 24h, worker liveness and alerts (STALE_FORECASTS, NO_WORKER_ALIVE, QUEUE_BACKLOG, FAILED_JOBS).
Alert on `critical` severities. Logs are structured JSON with the job id.

## Operations
* A failed training run is visible (`ml_training_runs.status/error`) and is never retried automatically unless the worker crashed.
* Forecast rows are idempotent per (PBS, model, origin, horizon); retrying never duplicates them. Forecast volume grows with
  PBS count x 24 rows per hour per ACTIVE model: plan retention/partitioning before it matters.

## Model drift monitoring (advisory)
The accuracy view reports drift findings (see `docs/ml-pipeline.md`, "Model drift monitoring"). Tunable, all with safe defaults: `DRIFT_MIN_MATCHED` (168),
`DRIFT_WAPE_MARGIN` (0.25), `DRIFT_MIN_TRAINING_FOLDS` (3), `DRIFT_BIAS_SHIFT_POINTS` (5.0), `DRIFT_COVERAGE_TOLERANCE` (0.10), `DRIFT_MIN_INTERVAL_POINTS` (100).
They only change what is reported; nothing is blocked or retrained automatically.

## Data-entry latency (optional)
`FORECAST_DATA_LATENCY_HOURS` (default **0**, maximum 48) tells the training how late entries arrive; see `docs/ml-pipeline.md` ("Data-entry latency"). Measure it from real
entry timestamps before setting it. It applies to models trained afterwards; each model stores the latency it was trained with, and forecasts then start that many hours after the
newest entered hour (the effective lead time is horizon + latency). Changing it requires retraining; existing models keep their own value.

## Prediction intervals (optional)
`FORECAST_INTERVALS_ENABLED` is **false** by default. When `true`, forecasts get 80% bounds only for models whose own evaluation passed the publication rule
(see `docs/ml-pipeline.md`); other models keep NULL bounds and the UI says "not available". Turning it on changes only forecasts generated afterwards (existing rows are never
rewritten). Migration 0016 must be applied first. Check the model's page (limitations list) and the accuracy view's live coverage before relying on a band.

## Retention (the MAINTENANCE job)
One `MAINTENANCE` job is enqueued per UTC day by any worker that serves that type (a worker started with no `--types`, or with
`--types MAINTENANCE`). It is idempotent and safe to retry. **Status: written, not yet run against PostgreSQL.**

| Setting (env) | Default | What it removes |
|---------------|---------|-----------------|
| `MAINTENANCE_INTERVAL_HOURS` | 24 (24-168) | how often a worker schedules the job (at most one per UTC day) |
| `RETAIN_REFRESH_TOKEN_DAYS` | 30 | refresh tokens that expired more than this many days ago (expired tokens are already refused; live and revoked-but-unexpired tokens are never touched) |
| `RETAIN_JOB_DAYS` | 30 | finished (SUCCEEDED) jobs older than this |
| `RETAIN_FAILED_JOB_DAYS` | 90 (>= `RETAIN_JOB_DAYS`) | FAILED or CANCELLED jobs older than this |
| `RETAIN_WORKER_STATUS_DAYS` | 7 | worker rows not seen for this long |
| `FORECAST_RETENTION_DAYS` | **0 = keep forever** | forecast rows whose target time is older than this; when set it must be at least 30. Forecasts are the evidence behind the accuracy history, so this is an explicit choice; size it from your PBS count (rows per year are roughly PBS x 24 x 8760 per active model) |
| `ORPHAN_ARTIFACT_DAYS` | **0 = report only** | model files in `ARTIFACT_DIR` that no model version refers to; when set it must be at least 7 days (see below) |

Orphaned model files: the job lists them in its audit entry (`artifacts.orphans_found`) and deletes nothing until you set `ORPHAN_ARTIFACT_DAYS`.
Only files named exactly `model_<32 hex>.joblib|json` (and their `.tmp` leftovers) are ever considered. A file is kept if **any** model version
refers to it (candidate, active, archived or rejected), if it is younger than the grace period, or if the database references no model file at all
(a wrong or empty database, or files restored before the database, must never turn the directory into "orphans": it then refuses and says why).
Symlinks are never followed, at most 50 files go per run, and a file modified after it was planned is skipped. The job must run on the host that holds `ARTIFACT_DIR`.

Never purged by this job: the audit log, entry revisions, model versions, training runs, anomaly flags, and any job a training
run points to. Unfinished (QUEUED/RUNNING) jobs are never purged. Each run writes an audit entry (`maintenance.purge_completed`)
with the counts; invalid settings (for example `RETAIN_FAILED_JOB_DAYS` below `RETAIN_JOB_DAYS`) stop the API from starting.
Forecast deletion runs in committed batches of 10,000 rows (up to 10 million per run; the next run continues).

## Least-privilege database role
**Status: written, never run against PostgreSQL.** The application must not connect as the owner of its tables: an owner can
disable the append-only triggers, truncate the audit log or drop tables, so a SQL-injection or a bug would be unlimited.
Two roles are used: the **owner** (migrations, grants, backups; never in the app's `.env`) and **`bpms_app`** (API and worker).
The privilege matrix is written once, in `backend/scripts/db_grants.py` (`GRANTS`), generated into
`deploy/postgres/app_role_grants.sql`, and tied to the migrations and to the code by unit tests: a new table, a new `DELETE`
somewhere, or a widened privilege fails the tests until the matrix is updated on purpose.

What `bpms_app` can do: read and write master data (deletes are still refused by foreign keys when data depends on a row); insert
and update measurements, never delete them; **only SELECT and INSERT** on `audit_logs` and `hourly_power_entry_revisions` (the triggers
write those as the calling role); only SELECT on roles and permissions; no `TRUNCATE`, `REFERENCES` or `TRIGGER` anywhere; no
`CREATE` in the schema; it owns nothing; it is not a superuser and has none of the other powerful role attributes.

First-time setup (PowerShell; use the owner's URL, a superuser creates the database and extensions once):
```powershell
# 1. as a superuser, once:  CREATE DATABASE bpms;  then in bpms:  CREATE EXTENSION postgis;  CREATE EXTENSION btree_gist;
# 2. migrate as the OWNER
$env:DATABASE_URL = "postgresql+psycopg://bpms_owner:OWNER_PASSWORD@localhost:5432/bpms"
uv run alembic upgrade head
# 3. create/configure the runtime role (password: >= 24 random URL-safe characters; only its SCRAM-SHA-256 hash, computed
#    on this machine, is ever sent to PostgreSQL, so it cannot appear in an error message or the server log)
$env:DATABASE_ADMIN_URL = $env:DATABASE_URL
$env:APP_DB_PASSWORD = "<24+ random characters: letters, digits, - _ . ~>"
uv run python -m scripts.db_grants --apply
uv run python -m scripts.db_grants --verify      # exit 0 and "least-privilege role verified" or it lists every difference
# 4. run the API and worker with DATABASE_URL = postgresql+psycopg://bpms_app:<APP_DB_PASSWORD>@localhost:5432/bpms
```
Run Alembic and the development-only demo seed with the **owner** URL; the runtime role is deliberately unable to do what they do. `--apply` is idempotent (it resets and re-grants); `--rotate-password` changes the password of an existing role (the role is cluster-wide: every database's `DATABASE_URL` that uses it must be updated together). `--apply` also corrects a drifted role attribute, and names only the attributes that are wrong, so the table owner (CREATEROLE, not superuser) can run it on PostgreSQL 16, where only a superuser may even write `NOSUPERUSER`. **After every migration
that adds a table**, add it to `GRANTS`, run `python -m scripts.db_grants --print-sql > deploy/postgres/app_role_grants.sql`, apply, verify;
CI runs `--check` so the committed SQL cannot go stale. On PostgreSQL 14 and older, `PUBLIC` may still `CREATE` in schema `public`:
run `REVOKE CREATE ON SCHEMA public FROM PUBLIC;` once (`--verify` reports it if you forget). Limits: a superuser or the owner can still do
anything, so keep those credentials away from the application host's `.env`; the role cannot stop the application itself from doing
what it is allowed to do, which is why the application's own authorization and audit trail remain the main controls.
Behavioural proof (opt-in, because roles are cluster-wide): set `TEST_DB_ADMIN_URL` (owner or superuser connection to the SAME host, port
and database as `TEST_DATABASE_URL`, whose name must contain `test`; otherwise every test fails) and `TEST_APP_ROLE_PASSWORD` (the CURRENT
`bpms_app` password when the role exists: the suite never re-sets it, and fails with an explanation if it does not log in), then
`uv run pytest tests/integration/test_least_privilege_role.py -v`; it connects as `bpms_app` and confirms that tampering with the audit log,
deleting measurements, truncating, creating or dropping objects and disabling triggers are all refused, that the stored password is a SCRAM
verifier, and (on a temporary role it drops again) that a client-side verifier logs in. VERIFIED 2026-12-08 on PostgreSQL 16.16: 23 passed.

## Backup and restore
**Status: scripts written, never run.** What must be backed up: (1) the database, (2) `ARTIFACT_DIR` (trained models; loaded only after a
SHA-256 check, so a damaged copy is refused rather than trusted), (3) your secrets (`.env`, the owner password) in a proper secret store,
never next to the backups. Nothing else is needed: the code comes from git and the frontend is rebuilt.

```powershell
# credentials from the libpq environment, never on the command line: PGHOST PGPORT PGUSER PGDATABASE + PGPASSWORD or pgpass.conf
.\deploy\backup\backup.ps1 -OutDir D:\backups\bpms -Keep 14 -ArtifactDir D:\bpms\artifacts
.\deploy\backup\restore-check.ps1 -DumpFile D:\backups\bpms\bpms-bpms-20261107T020000Z.dump -TargetDatabase bpms_restore_check
```
Linux/macOS: `deploy/backup/backup.sh -o /var/backups/bpms -k 14 -a /var/bpms/artifacts` and `deploy/backup/restore-check.sh DUMP bpms_restore_check`.
`backup.*` writes a custom-format `pg_dump` (`--no-owner --no-privileges`), verifies it can be read (`pg_restore --list`), records a SHA-256, archives
the artifacts, and keeps the newest N sets (it only ever deletes files that match its own naming pattern). `restore-check.*` restores into a
**throwaway** database (the name must be lowercase and contain `restore`, `check`, `scratch` or `test`, and may not be the live database)
and verifies the things a row count would miss: the migration version, the exclusion constraint that forbids overlapping feeder
assignments, that triggers (the append-only guards) came back, and that PostGIS and `btree_gist` are present.
Schedule both (Windows Task Scheduler, or cron: `15 2 * * * /opt/bpms/deploy/backup/backup.sh ...`), run `restore-check` at least monthly, and
copy the backup directory off the machine. **A backup that was never restored is a hope.**

Expect a recovery point of up to one backup interval (a daily logical backup can lose a day of entries). If that is too much, add
continuous WAL archiving / point-in-time recovery; that is a PostgreSQL feature, not provided here.

Real restore, in order: stop the API and worker; create an empty database and (as a superuser) `CREATE EXTENSION postgis; CREATE EXTENSION btree_gist;`;
`pg_restore --no-owner --no-privileges --exit-on-error --dbname bpms <dump>` as the owner role; run `python -m scripts.db_grants --apply` then `--verify`
(ownership and grants are deliberately not in the dump); unzip the artifacts into `ARTIFACT_DIR`; start the API, then the worker; check the Pipeline status page.

## Docker images and the full stack
**Status: written, never built or run (no Docker in the authoring environment).** `backend/Dockerfile` (one image for API, worker, migrations and
the grants tool; unprivileged user; `libgomp1` for xgboost/scikit-learn; `uv.lock` used if present), `frontend/Dockerfile` (build, then unprivileged nginx),
and `docker-compose.yml`. The default `docker compose up -d db` still starts only PostgreSQL. The stack is opt-in:
```powershell
Copy-Item deploy\stack.env.example .env            # fill in DB_PASSWORD, APP_DB_PASSWORD, SECRET_KEY (see the comments in that file)
docker compose --profile stack up -d --build
docker compose --profile stack run --rm api python -m scripts.create_superuser you@example.test    # first administrator
# open http://localhost:8080
```
Order: `db` (healthy) -> `migrate` (as the owner) -> `grants` (creates/updates `bpms_app`) -> `api` and `worker` (as `bpms_app`) -> `web` (nginx).
Ports are published on `127.0.0.1` only; put a TLS-terminating reverse proxy in front for anything else, and set `Strict-Transport-Security` there.
The browser talks to nginx only; `/api/` is proxied, so there is no CORS and the client address is passed in `X-Forwarded-For` (set from `$remote_addr`,
never from the client). The API trusts it only from the compose network (`TRUSTED_PROXIES` matches `172.28.0.0/24`; change both if that subnet clashes).
The API mounts the artifact volume read-only (it only verifies checksums); the worker writes it. The worker gets 90 s to finish a job on shutdown.
`docker compose down` keeps the volumes; **`docker compose down -v` deletes the database and the models.** Passwords go into database URLs, so use only
letters, digits and `- _ . ~`. `npm ci` (frontend image) fails without `frontend/package-lock.json`: commit it. The CSP is shipped as
`Content-Security-Policy-Report-Only` (see `frontend/nginx/security-headers.conf`): use every screen, look for violations in the browser console, then rename the header to
enforce it; if you use your own map tile server, change `img-src` there and pass `--build-arg VITE_MAP_TILE_URL=...`.

## Frontend (static build)

Status: **written, not yet exercised on a real host.** The nginx and CSP values below are a starting point; nothing here has been run
against a browser or a proxy yet (no build has ever been produced; see stage F0 in `frontend_implementation_plan.md`).

### Build
```bash
cd frontend
npm ci                      # needs the committed package-lock.json
npm run build               # type-checks, then writes frontend/dist (hashed, immutable assets + index.html)
npm run check:bundle        # initial JS+CSS must stay within the gzip budget (default 250 kB; calibrate after the first real build)
```
`VITE_*` variables are **baked into the bundle at build time** and are visible to every user: never put a secret in them.
Build with `VITE_API_BASE_URL` unset when the API is served from the same origin (recommended).

### Serve it behind the same reverse proxy as the API
Same origin is REQUIRED since B4: the refresh token is an `HttpOnly; SameSite=Strict` cookie that the browser sends only to the same site, and `CSRF_TRUSTED_ORIGINS` must list exactly the address users open. Example (nginx, adapt):
```nginx
server {
  listen 443 ssl;                                   # terminate TLS here
  root /var/www/bpms;                               # contents of frontend/dist; NOT the artifact directory
  location /api/ { proxy_pass http://127.0.0.1:8000; proxy_set_header X-Forwarded-For $remote_addr; }
  location /assets/ { add_header Cache-Control "public, max-age=31536000, immutable"; }   # filenames are content-hashed
  location = /index.html { add_header Cache-Control "no-cache"; }
  location / { try_files $uri /index.html; }        # SPA fallback so deep links and reloads work
}
```
Windows/IIS: the equivalent is a static site with a URL Rewrite rule sending non-file, non-`/api` requests to `/index.html`, and a
reverse-proxy rule for `/api`. Behind a proxy, configure the backend's trusted-proxy setting before relying on the login rate limiter
(see `docs/security.md`).

### Security headers (start in report-only mode)
Roll the policy out as `Content-Security-Policy-Report-Only` first, watch for violations from real pages (the map and charts are the
likely sources), then enforce it.
```
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: https://tile.openstreetmap.org;
  connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'
X-Content-Type-Options: nosniff
Referrer-Policy: strict-origin-when-cross-origin
Strict-Transport-Security: max-age=31536000          # only once HTTPS works everywhere on the host
Permissions-Policy: geolocation=(), camera=(), microphone=()
```
* `img-src` must list your **map tile host** (`VITE_MAP_TILE_URL`). The default public OpenStreetMap server is for development and light
  internal use only; use your own, a licensed, or an offline tile server for production (open decision #12).
* If a library needs inline styles, prefer fixing the source of the violation over adding `'unsafe-inline'`.
* The dev proxy (`/api` -> backend) only exists in `npm run dev`; it is not part of the production build.

### Token storage (B4)
The access token lives in memory only. The refresh token is the `bpms_refresh` cookie (`HttpOnly; Secure; SameSite=Strict;
Path=/api/v1/auth`), set and read only by the API; nothing is kept in `sessionStorage` or `localStorage`. See `docs/security.md`,
"Refresh cookie and CSRF".

| Setting | Development (Vite, plain HTTP) | Docker stack (`--profile stack`) | Production (Ubuntu + nginx, HTTPS) |
|---|---|---|---|
| `CSRF_TRUSTED_ORIGINS` | `["http://localhost:5173"]` | `["http://localhost:8080"]` | `["https://<the address users open>"]` |
| `REFRESH_COOKIE_SECURE` | `false` | `false` | `true` (default; `false` is refused) |

Behind nginx the browser's `Origin` header must reach the API unchanged (the shipped site does not touch it). If users reach the site
under two names, list both origins.

#### B4 release checklist (force re-login, owner decision Option A)
1. Before: tell users they will have to sign in again once; confirm the site is served over HTTPS on ONE origin with the API under `/api/`.
2. Add `CSRF_TRUSTED_ORIGINS` to `/etc/bpms/bpms.env` (do not set `REFRESH_COOKIE_SECURE`). No database migration is needed.
3. Deploy backend and frontend TOGETHER (the old frontend cannot sign in against the new API and vice versa).
4. Restart `bpms-api`; it refuses to start if the origin list is empty or invalid: read `journalctl -u bpms-api` and fix the value.
5. As the service account, from `/opt/bpms/backend`: `uv run python -m scripts.revoke_all_sessions` (dry run: counts only), then
   `... --apply` (revokes every live pre-B4 session row and writes one `auth.all_sessions_revoked` audit row; it prints no token).
   Pre-B4 tokens are already refused by shape; this step makes the "signed-in devices" lists truthful.
6. Verify: sign in, reload (still signed in), DevTools > Application > Cookies shows `bpms_refresh` HttpOnly/Secure/Strict and
   session storage holds no token; open a second tab, sign out in one, the other shows the sign-in page;
   `curl -X POST -H 'Origin: https://evil.example' -H 'X-BPMS-CSRF: 1' https://<site>/api/v1/auth/refresh` answers 403.

#### Rollback
Redeploy the previous backend AND frontend builds together (no database change to undo; `CSRF_TRUSTED_ORIGINS` and
`REFRESH_COOKIE_SECURE` are ignored by older builds and may stay). Users sign in again once more: `rt2.` tokens issued by B4 are still
accepted by the old code, but the old frontend cannot read the HttpOnly cookie, so it has no token to send. Browsers keep a stale
`bpms_refresh` cookie scoped to `/api/v1/auth` until it expires; it is harmless (the old API ignores cookies). Do not re-run
`revoke_all_sessions` for a rollback unless you want to end the B4 sessions too.

### Quality gates
CI runs the `frontend` job: contract and generated-doc drift checks, both type-checks, lint, core and component tests, build, the bundle
budget, and `npm audit --omit=dev`. The job fails with an explicit message until `frontend/package-lock.json` is committed.

## Behind a reverse proxy: tell the API which proxies to believe
By default the API treats the TCP peer as the client. Behind nginx/IIS that peer is the proxy, so **every user would look like one address**:
the login limiter would share one bucket and the audit log would record the proxy's address for every action.

1. Make the proxy overwrite (not append to) the header, so a client cannot supply its own: nginx `proxy_set_header X-Forwarded-For $remote_addr;`.
2. Set `TRUSTED_PROXIES` in `backend/.env` to the proxy's address or range, as a JSON list, for example `["127.0.0.1"]` when it runs on the same host.
   `0.0.0.0/0` and invalid values are refused at startup. Never list a range that clients can reach directly.
3. Verify: sign in from a known workstation and check that the new `auth` rows in the audit log (Audit log screen, filter `auth.`) show that
   workstation's address, not the proxy's.

Sign-in throttling counts failed attempts only; the defaults (`LOGIN_MAX_ATTEMPTS`, `LOGIN_IP_MAX_ATTEMPTS`, `LOGIN_WINDOW_SECONDS`,
`REFRESH_IP_MAX_ATTEMPTS` in `.env.example`) suit a PBS office signing in together. The limiter lives in the process: run one API process, or
move it to a shared store before running several.

Per-account lockout (`LOCKOUT_THRESHOLD`, `LOCKOUT_BASE_SECONDS`, `LOCKOUT_MAX_SECONDS`, `LOCKOUT_RESET_SECONDS`) is stored on the user row,
so it survives restarts and works with several API processes. `LOCKOUT_RESET_SECONDS` must not be shorter than `LOCKOUT_MAX_SECONDS`
(the API refuses to start otherwise). Locked accounts appear on the Users screen; an administrator can unlock them there.


## Ubuntu 24.04 production install (D-09)
Status: **written 2026-12-09; the unit files pass `systemd-analyze verify` (systemd 255, as on Ubuntu 24.04) but have NOT been
installed or started on a real server.** The nginx site passes `nginx -t` on nginx 1.24.0 (the Ubuntu 24.04 package) with only its
paths, ports and a test certificate substituted, and serves HTTP/2 with the security headers (2026-12-11, WSL2 Ubuntu); HTTP/2 is
a `listen ... ssl http2` flag because nginx 1.24 has no `http2 on;` directive. Run this once on a fresh host and report the output.

Layout and accounts (owner decisions 2026-12-09):

| Path | Owner : group, mode | Purpose |
|---|---|---|
| `/opt/bpms` | root : root, 0755 | release checkout (code is read-only to the services) |
| `/opt/bpms/backend/.venv` | root : root | Python environment (`uv sync --frozen --no-dev`) |
| `/etc/bpms/bpms.env` | root : bpms-config, 0640 | runtime settings (`deploy/systemd/bpms.env.example`) |
| `/etc/bpms/admin.env` | root : root, 0600 | owner login for migrations and grants only |
| `/var/lib/bpms/artifacts` | bpms-worker : bpms-artifacts, 2750 | model files (setgid: group inherited; files 0640) |
| `/var/www/bpms` | root : root, 0755 | built frontend (`frontend/dist`) |
| `/var/backups/bpms` | postgres : postgres, 0700 | nightly dumps + artifact tarballs |

* `bpms-api` runs the API (one process: the login limiter is in memory). It is in `bpms-config` and `bpms-artifacts`, so it can
  read (hash) model files before promotion but never write them.
* `bpms-worker` runs both workers and alone writes artifacts (`ARTIFACT_GROUP_READABLE=true`, `UMask=0027`).
* `postgres` runs the nightly backup over the local socket (peer authentication, no password anywhere) and reads artifacts
  through `bpms-artifacts`.

```bash
# 1. packages (Ubuntu 24.04 archive: PostgreSQL 16, nginx)
sudo apt install postgresql-16 postgresql-16-postgis-3 nginx git curl
curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin sh    # or install uv from your mirror
# 2. accounts and directories
sudo groupadd --system bpms-config; sudo groupadd --system bpms-artifacts
sudo useradd --system --no-create-home --shell /usr/sbin/nologin --groups bpms-config,bpms-artifacts bpms-api
sudo useradd --system --no-create-home --shell /usr/sbin/nologin --groups bpms-config,bpms-artifacts bpms-worker
sudo usermod -aG bpms-artifacts postgres
sudo install -d -o root -g bpms-config -m 0750 /etc/bpms
sudo install -d -o bpms-worker -g bpms-artifacts -m 2750 /var/lib/bpms/artifacts
sudo install -d -o postgres -g postgres -m 0700 /var/backups/bpms
# 3. code and Python environment (as root; the services only read it)
sudo git clone <repository> /opt/bpms        # or unpack a release archive
cd /opt/bpms/backend && sudo env UV_PROJECT_ENVIRONMENT=/opt/bpms/backend/.venv uv sync --frozen --no-dev
# 4. settings: runtime file for the services, owner file for migrations (both from placeholders; never commit them)
sudo install -o root -g bpms-config -m 0640 /opt/bpms/deploy/systemd/bpms.env.example /etc/bpms/bpms.env
sudo install -o root -g root -m 0600 /dev/null /etc/bpms/admin.env   # DATABASE_URL and DATABASE_ADMIN_URL = owner login; APP_DB_PASSWORD
sudoedit /etc/bpms/bpms.env /etc/bpms/admin.env
# 5. database: see "Least-privilege database role" (create database + extensions, migrate as the owner, then grants)
cd /opt/bpms/backend
sudo sh -c 'set -a; . /etc/bpms/admin.env; set +a; .venv/bin/alembic upgrade head && .venv/bin/python -m scripts.db_grants --apply && .venv/bin/python -m scripts.db_grants --verify'
# 6. frontend: build on a build machine (Node >= 22.18) with VITE_API_BASE_URL unset, then copy dist/
sudo rsync -a --delete frontend-dist/ /var/www/bpms/
# 7. nginx with the organisation's certificate
sudo install -d -m 0755 /etc/ssl/bpms
sudo install -m 0644 bpms-fullchain.pem /etc/ssl/bpms/; sudo install -m 0600 bpms.key /etc/ssl/bpms/
sudo cp /opt/bpms/frontend/nginx/security-headers.conf /etc/nginx/snippets/bpms-security-headers.conf
sudo cp /opt/bpms/deploy/nginx/bpms.conf /etc/nginx/sites-available/bpms    # then set server_name
sudo ln -s /etc/nginx/sites-available/bpms /etc/nginx/sites-enabled/bpms && sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
# 8. services and the backup timer
sudo cp /opt/bpms/deploy/systemd/*.service /opt/bpms/deploy/systemd/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now bpms-api bpms-worker-scheduled bpms-worker-train bpms-backup.timer
# 9. checks
systemctl status bpms-api bpms-worker-scheduled bpms-worker-train --no-pager
journalctl -u bpms-api -n 50 --no-pager        # expect "Application startup complete"
curl -fsS http://127.0.0.1:8000/health/ready     # the API itself (health routes are not under /api, so nginx does not expose them)
curl -fsSI https://bpms.example.org/ | head -1   # nginx + TLS + the frontend: expect HTTP/2 200
systemctl list-timers bpms-backup.timer; sudo systemctl start bpms-backup.service; ls -l /var/backups/bpms
```

Upgrades: stop the workers (`systemctl stop bpms-worker-train bpms-worker-scheduled`; each finishes its current job), update
`/opt/bpms`, re-run `uv sync --frozen --no-dev`, migrate and re-apply grants (step 5), copy any changed unit files and
`daemon-reload`, restart the API and the workers. Training can take minutes: `bpms-worker-train` waits up to 10 minutes on stop
before it is killed (the job is then requeued).

Notes:
* `/metrics` is served by the API on 127.0.0.1:8000 only; nginx does not expose it. Point a local Prometheus at it with `METRICS_TOKEN`.
* The units are hardened (`ProtectSystem=strict`, `NoNewPrivileges`, no capabilities): the API writes nothing to disk, the workers
  write only `/var/lib/bpms/artifacts`, the backup only `/var/backups/bpms`. Logs go to the journal (`journalctl -u bpms-*`).
* A remote PostgreSQL: run the backup as a dedicated account with a `~/.pgpass` file instead of `postgres` peer authentication,
  and drop `After=postgresql.service`.
* Copy backups off the host; a backup on the same disk does not survive the disk. Test a restore with `restore-check.sh`.

## Ubuntu / WSL2 test installation
See `docs/wsl2-ubuntu-setup-and-testing-manual.md` (setup, `./verify-all.sh`, manual test plan). Production remains Ubuntu LTS with systemd (decision D-09), documented above in "Ubuntu 24.04 production install (D-09)".

## Windows notes (2026-11-04)
* Restrict the artifact directory with ACLs (see security.md); chmod does not work there.
* Run the worker types you need as separate managed processes: `python -m workers.main --types TRAIN`, `--types FORECAST`, `--types ANOMALY_SCAN`, `--types MAINTENANCE`, `--types DRIFT_CHECK` (or one process without `--types`). Scheduled drift checks (`DRIFT_CHECK_INTERVAL_HOURS`, default 24; `DRIFT_CHECK_WINDOW_DAYS`, default 14) are only scheduled and executed by a worker that serves `DRIFT_CHECK`; without one the Pipeline status shows "Drift checks have not run yet". They are advisory monitoring defaults, not business thresholds. Prefer running it beside ANOMALY_SCAN/MAINTENANCE rather than in the FORECAST worker.
* Creating symlinks needs a privilege (or Developer Mode); the symlink-escape test is skipped without it.


## Bring-up smoke test (PowerShell, development only)
Nothing below has been reported as run yet except the API start; do it once, in this order, in a throwaway database (`APP_ENV=development` is required and the seed refuses non-local databases).
1. Backend folder: `uv run alembic upgrade head`, then `$env:APP_ENV="development"; uv run python -m scripts.seed_demo --dry-run` (prints counts, writes nothing), then without `--dry-run`. The seed prints the demo accounts and one-time passwords; keep them out of any shared place.
2. Terminal A: `uv run uvicorn app.main:app --reload`. Terminal B: `uv run python -m workers.main` (all job types; on Windows it logs the artifact-permissions notice). Terminal C (frontend folder): `npm run dev`, open http://localhost:5173.
3. Sign in as each demo role and check what the menu shows (the matrix is in `docs/screen-permissions.md`). As the demo admin: Reports (data present), Data entry, Data flags (empty at first).
4. Wait for the first scan (or lower `ANOMALY_SCAN_INTERVAL_MINUTES` in `backend/.env`), then check Pipeline status: "Last data-flag scan" should fill in and no `STALE_ANOMALY_SCANS` alert should appear.
5. Optional forecasting path: approve the demo target (`seed_demo --approve-demo-target` on a fresh database), request training from Training runs, promote with explicit criteria, and watch the Forecast dashboard. These numbers come from synthetic data and say nothing about real accuracy.
Report anything that fails with its full output; the seed's SQL and the worker running as a real process are the least-tested pieces.
