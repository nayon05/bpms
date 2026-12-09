# CLAUDE.md — Bangladesh Power Monitoring System

Read this file at the start of every session. Update it when a command, rule, or decision changes. Detailed design lives in `docs/architecture.md`; phase status lives in `docs/implementation-plan.md`.

## 1. Purpose

Web application for monitoring hourly electricity data across Zones, PBS organizations, Grids, and Feeders in Bangladesh, with PBS-level demand forecasting (next hour, next 24 hours). History is expected to be only ~3–12 months, so evaluation must be conservative and uncertainty communicated honestly.

## 2. How to work

- Inspect before changing. Run `git status` and read the relevant code first. Never overwrite or discard user changes.
- One phase at a time (see implementation plan). Do not build the whole app in one change.
- For risky work (migrations, authorization, assignment history, ML data pipeline) write a short plan first: affected files/tables, compatibility risks, tests. Then implement.
- Never claim code, migrations, tests, or deployments worked unless you ran them and saw the result. Report real output, including failures.
- Do not commit unless asked. Never reset, force-push, or drop/reset a database without explicit authorization.
- If a prerequisite is missing (PostGIS, `btree_gist`, an unapproved business definition), implement the safe parts, mark the rest BLOCKED, and say so. Do not substitute a weaker guarantee silently.

## 3. Stack

- Backend: Python, FastAPI, Pydantic v2, **synchronous** SQLAlchemy 2.x with psycopg 3 (decision D1; do not mix async), Alembic, PostgreSQL + PostGIS + `btree_gist`, JWT auth, pytest + HTTPX.
- Frontend: React, TypeScript (strict), Vite, React Router, TanStack Query/Table, React Hook Form + Zod, Tailwind, shadcn/ui, Recharts, Leaflet (maps).
- ML: pandas, NumPy, scikit-learn, XGBoost (native model format preferred over pickle), seasonal baselines, chronological/rolling-origin evaluation.
- Jobs: PostgreSQL-backed job table (`FOR UPDATE SKIP LOCKED`), separate worker process. No Redis/Celery unless justified in an ADR.

## 4. Layout

```
backend/app/{core,shared,features/<feature>/{router,schemas,service,repository,models,permissions}.py}
backend/app/ml/        # pure Python: dataset, features, baselines, evaluation, registry (NO FastAPI imports)
backend/workers/       # worker entrypoint + scheduler; imports app.ml
backend/migrations/    backend/tests/
frontend/src/{app,components,features,lib}
docs/
```

Routers = HTTP only. Services = business rules. Repositories = DB access + scope filtering. No business rule is implemented twice; no circular imports between features.

## 5. Non-negotiable business rules

1. `pbs.zone_id` NOT NULL. A PBS belongs to exactly one Zone.
2. `feeders.grid_id` NOT NULL. Grids are NOT assigned to Zones or PBS. Never create a PBS–Grid table; derive it via feeders + assignments.
3. `feeder_pbs_assignments`: effective-dated, **inclusive** `[effective_from, effective_to]`, `effective_to` NULL = open-ended. One PBS per feeder at a time. No overlaps (GiST exclusion constraint). Adjacent periods OK (ends 03-31, next starts 04-01). Never hard-delete an assignment that has measurements. Reassignment happens in one transaction. Never rewrite history from the current assignment.
4. `hourly_power_entries` grain = assignment + date + hour. Unique `(assignment_id, entry_date, entry_hour)`, hour 0–23, MW values non-negative where confirmed, `NUMERIC` not float. The entry date must fall inside the assignment's range (DB trigger + service check).
5. Corrections never silently overwrite: every value change writes an append-only revision.
6. Workflow states and transitions are explicit (see architecture doc); enforced server-side.
7. Grid reports aggregate feeder entries by feeder→grid at measurement time. Zone reports attribute by the PBS's Zone via the assignment effective at measurement time. The same Grid can feed several Zones. Avoid double counting.

## 6. DEMAND DEFINITION (approved formula; source data incomplete)

**Official demand definition (approved by the business owner, recorded 2026-11-25; supersedes every earlier note that the formula was unconfirmed):**

    Supply = Local Generation + Received from Grid
    Demand (MW) = Local Generation + Received from Grid + Load Shed + Loss

Example: 120 + 80 + 10 + 5 = 215 MW. It applies to historical demand, PBS and Zone aggregation, forecasting datasets, training, actual-versus-forecast evaluation and accuracy monitoring, with consistent units and intervals, no double-counted losses, and missing or inconsistent components identified (never silently treated as zero).

**Source data (C10, migration `0018_entry_loss_mw`, 2026-11-26; corrected here 2026-12-09):** `hourly_power_entries.loss_mw` exists (CHECK >= 0; new rows default 0; historical rows keep loss NULL = unknown, never treated as zero) and flows through entries, revisions, reports and the as-of ML extract (`MEASURE_COLUMNS` in `app/ml/target.py`). The official formula is expressible as a 4-term LINEAR target spec; an hour with missing loss is unusable, not zero. `demand_mw` stays an independent operator-entered column (C10 conservative choice, still to be confirmed by the business). No approved official target-definition row exists yet: creating it needs the business approver. Integration tests `tests/integration/test_loss_mw.py` ran green in the 2026-12-09 full suite.

Production training still requires an **approved, versioned** row in `ml_target_definitions`; label any target that cannot express the official formula as experimental. Do not invent loss data or silently rewrite history.

## 7. Security

- Argon2id (or bcrypt) hashing; short-lived JWT access tokens; refresh tokens stored hashed and revocable.
- Scope (role, `pbs_id`) comes from the authenticated user and DB, never from client-supplied PBS/Zone/role values. Enforce in services and repositories, not just routers or UI.
- Roles: SUPER_ADMIN (`pbs_id` may be NULL), PBS_ADMIN, PBS_OPERATOR, REPORT_VIEWER; flexible role↔permission mapping.
- `audit_logs` is append-only (DB-level protection): actor, action, entity, old/new JSONB, timestamp, IP, user agent, request ID. Never log passwords, tokens, or secrets.
- Training, promotion, rollback, user management, and sensitive data changes are permission-gated and audited.
- Model artifacts live outside any web root, restricted permissions, SHA-256 verified on load. Never load user-supplied artifacts or execute user-supplied training code.
- No secrets in the repo. Configuration via typed settings + `.env` (`.env.example` committed with placeholders only).
- CORS allow-list, rate limiting on auth endpoints, parameterized ORM queries only.

## 8. Database and migrations

- Alembic only; small logical revisions; review every autogenerated migration before applying.
- Required extensions: `postgis`, `btree_gist` (creating them needs sufficient privileges; report if unavailable).
- Geometry: `geometry(Point,4326)` / `geometry(MultiPolygon,4326)` with GiST indexes; one authoritative geometry column per feature (no duplicated lat/lon columns); nullable until verified; never invent coordinates; proximity ≠ electrical connectivity.
- PostgreSQL-specific behavior is tested against a real PostgreSQL. SQLite results prove nothing about PostGIS, exclusion constraints, or triggers.
- Timestamps `timestamptz`; business timezone `Asia/Dhaka`. Entry hour convention (hour-beginning vs hour-ending) is an OPEN decision; do not guess in ML code.

## 9. ML leakage prevention

- Features at target time *t* use only data available before *t*. No future actuals, future corrections, or future assignments.
- Use the assignment effective at each historical timestamp when building training rows.
- Data-entry latency `L` (`FORECAST_DATA_LATENCY_HOURS`, default 0): features at a forecast moment may use only data up to moment - L; the effective lead time is horizon + L; the model stores the L it was trained with and inference reuses it. L is measured, never tuned.
- Reconstruct "as known at cutoff" from entry revisions; store the data cutoff on every training run and forecast.
- Chronological or rolling-origin splits only; no random shuffling. Fit scalers/encoders on training folds only.
- Always evaluate against the seasonal baseline (previous day / previous week same hour). Report MAE, RMSE, WAPE (where valid), bias, coverage separately for 1h and 24h horizons and per PBS. Do not rely on MAPE alone.
- Prediction intervals are split-conformal (`app/ml/intervals.py`), measured forward in time, OFF by default (`FORECAST_INTERVALS_ENABLED`), and written only when the model's own evaluation passed the documented publication rule; otherwise they stay NULL. Never present a bound the server did not send.
- Never state a model is "accurate" without measured results. Promotion requires explicit, recorded acceptance criteria.

## 10. Commands

Status as of 2026-11-07. **VERIFIED** = the user ran it on their own machine (Windows, PowerShell, Python 3.13, PostgreSQL with PostGIS) and pasted the output. **NOT YET RUN** = written and reviewed, never reported as run. The assistant's sandbox has no network, PostgreSQL or React packages, so it can only run pure logic.

```powershell
# ---- Backend (from backend/) ----
uv sync                                                  # NOT YET RUN by the assistant; the user's environment is built
uv run pytest                                            # VERIFIED 2026-12-09 (WSL2, PG16.16, port 5434): 1243 passed, 0 failed (least-privilege module excluded: its `postgres` admin login was refused); see docs/reports/stage2-integration-failures.md
uv run pytest tests/unit -v                              # VERIFIED
uv run pytest tests/integration/test_x.py::test_name -vv # VERIFIED (single test with full output)
uv run uvicorn app.main:app --reload                     # VERIFIED: reaches "Application startup complete"
uv run python -m scripts.export_frontend_contract --check   # VERIFIED ("frontend contract is up to date")
uv run alembic upgrade head                              # NOT YET RUN standalone (tests/integration/test_migrations.py does upgrade/downgrade: VERIFIED)
uv run python -m workers.main [--types TRAIN FORECAST ANOMALY_SCAN MAINTENANCE] [--once]   # NOT YET RUN as a real process (handlers are exercised by integration tests)
uv run python -m scripts.create_superuser EMAIL          # NOT YET RUN
$env:APP_ENV="development"; uv run python -m scripts.seed_demo --dry-run   # NOT YET RUN (the seed's SQL has never executed); see docs/demo-data.md
uv run ruff check . ; uv run ruff format --check . ; uv run mypy app      # RUN 2026-11-07, FAILED first time (ruff 1297 findings, format 174 files, mypy 68 errors); config + code fixes written, NOT re-run
uv run pip-audit                                         # VERIFIED 2026-11-07: no known vulnerabilities

# Integration tests need a THROWAWAY PostGIS database: test_migrations downgrades to base.
$env:TEST_DATABASE_URL="postgresql+psycopg://USER:PASSWORD@localhost:5432/bpms_test"   # without it all 133+ integration tests are SKIPPED (a skipped run proves nothing)

# ---- Frontend (from frontend/; Node >= 22.18) ----
npm install                                              # VERIFIED
npm run typecheck ; npm run lint                         # RUN 2026-11-07: 1 type error (CrudPage zodResolver) + 1 lint error (redirect.ts); both fixed, NOT re-run
npm run test:core                                        # VERIFIED: node:test, 266 tests at the last report
npm run test:ui ; npx vitest run src/path/File.test.tsx  # VERIFIED: 22 files, 171 tests at the last report
npm test                                                 # VERIFIED (= test:core + test:ui)
npm run build ; npm run check:bundle                     # last VERIFIED 122.2 kB gzip (2026-11-05); 2026-11-07 build blocked by the type error above, re-run needed
npm run check:contract ; npm run check:docs              # VERIFIED
npm run gen:contract ; npm run gen:docs                  # regenerate after changing permissions/workflow/limits or the nav list
npm run dev                                              # VERIFIED: http://localhost:5173
npm audit ; npm audit --omit=dev --audit-level=high      # VERIFIED 2026-11-07: production gate reports 0 vulnerabilities (after zod 4 / router 7)
OPENAPI_URL=http://localhost:8000/openapi.json npm run gen:api   # NOT YET RUN

# ---- Everything at once (project root) ----
.\verify-all.ps1                                         # writes verify-report.txt to paste back; refuses a database whose name lacks "test"

# ---- Local infra ----
docker compose up -d db                                  # NOT YET RUN (the user has PostgreSQL locally)
docker compose --profile stack up -d --build             # NOT YET RUN: full stack (db, migrate, grants, api, worker, web); needs .env from deploy/stack.env.example

# ---- Least-privilege database role (backend/) ---- 2026-12-08 WSL2/PostgreSQL 16.16: --check, the apply()/verify() functions (owner and superuser) and the opt-in test module VERIFIED by the assistant; the --apply/--verify CLI wrappers themselves NOT run
# Opt-in tests: TEST_DB_ADMIN_URL must name the SAME host/port/database as TEST_DATABASE_URL (name contains "test"); TEST_APP_ROLE_PASSWORD = the CURRENT bpms_app password (never re-set by tests).
# Only a client-side SCRAM-SHA-256 verifier is sent for the password; ALTER ROLE names only wrong attributes (PG16: only a superuser may write NOSUPERUSER).
uv run pytest tests/integration/test_least_privilege_role.py -v   # VERIFIED 2026-12-08: 23 passed
uv run python -m scripts.db_grants --check               # pure: committed deploy/postgres/app_role_grants.sql is current (unit-tested)
uv run python -m scripts.db_grants --apply               # needs DATABASE_ADMIN_URL (owner) + APP_DB_PASSWORD (>= 24 URL-safe chars)
uv run python -m scripts.db_grants --verify              # compares the live database with GRANTS; exit 1 on any difference

# ---- Backup / restore (project root) ---- NOT YET RUN
.\deploy\backup\backup.ps1 -OutDir D:\backups\bpms -Keep 14 -ArtifactDir D:\bpms\artifacts
.\deploy\backup\restore-check.ps1 -DumpFile <dump> -TargetDatabase bpms_restore_check   # throwaway DB only; refuses anything else
```

Changes made after the last verified run and therefore unverified until the next one: zod 4 stack and react-router-dom 7 (package.json only), anomaly-scan monitoring and its status-page card, the Windows artifact notice, `safeRedirect`.

## 11. Conventions

- Type hints everywhere; Pydantic schemas separate from ORM models; consistent error envelope; pagination on list endpoints; OpenAPI kept accurate.
- API under `/api/v1/`; long-running work returns `202 Accepted` with a job/run ID.
- Frontend uses real API data only; every data view has loading, empty, error, stale, and unauthorized states.
- Docs to maintain: README, architecture, implementation-plan, database-schema, business-rules, api-guide, ml-pipeline, model-evaluation, security, deployment.

## 12. Deployment assumptions

API and ML worker on one server as separate managed processes; worker must be movable to another host without redesign (communicate only through the database and the artifact store). Production OS DECIDED (D-09): Ubuntu 24.04 LTS with systemd (Windows/WSL2 are development only). Units in `deploy/systemd/` (API `bpms-api`, workers `bpms-worker-scheduled` = FORECAST ANOMALY_SCAN MAINTENANCE DRIFT_CHECK and `bpms-worker-train` = TRAIN, nightly `bpms-backup.timer`), env template `deploy/systemd/bpms.env.example`, host nginx site `deploy/nginx/bpms.conf` (organisation certificate). Separate accounts: `bpms-api` (one process; reads model files through group `bpms-artifacts` to hash them before promotion, never writes) and `bpms-worker` (alone writes artifacts; `ARTIFACT_GROUP_READABLE=true` = 0750/0640). Runbook: `docs/deployment.md`, "Ubuntu 24.04 production install (D-09)". Units pass `systemd-analyze verify`; NOT yet installed on a real server; nginx site not yet checked with `nginx -t`.

## 13. Open decisions (blocking items first)

See `docs/implementation-plan.md` §6. Do not resolve these by assumption.

## 14. Operational Time and TOU (specification + pure operational-time and TOU engines; not wired in)
Baseline fix21. Specs: `docs/operational-time-tou-{architecture,data-model,api-contract,test-plan}.md` (Task 0A, 2026-11-28). **Nothing is wired into production behaviour**: entry identity is still `entry_date` + `entry_hour`, `_check_date` still accepts future hours of today, and the hour convention is still recorded per ML target definition (nullable).
Approved: Asia/Dhaka, day start 00:00, 60-min periods, HOUR_BEGINNING, grace 15 min, ALLOW_REASON, PBS-level schedules; TOU PEAK/OFF_PEAK/SUPER_OFF_PEAK, weekend = weekday, holiday override with normal-schedule fallback, boundary-crossing periods split, no energy allocation.
U-3 (resolved): entry available when `now >= period_end_at`; `is_late = now > period_end_at + 15 min` (strict); reason mandatory when late. U-2: schedule convention is authoritative for new data. U-1: only partially investigated (history unvalidated; no backfill before Task 9).
The pure operational-time engine is IMPLEMENTED (Task 1): `backend/app/shared/operational_time.py` with tests `backend/tests/unit/test_operational_time.py` (run: `cd backend; uv run pytest tests/unit/test_operational_time.py -q` - NOT yet run with real pytest; only a stand-in runner was used). Nothing calls it yet: entry validation, reports, ML, API and frontend are unchanged, so the first line above still describes production behaviour. It supports only the approved profile, rejects naive datetimes and non-24-hour operational days, and never reads the clock. The pure TOU classification engine is also IMPLEMENTED (Task 2): `backend/app/shared/tou.py` with `backend/tests/unit/test_tou.py` (run: `cd backend; uv run pytest tests/unit/test_tou.py -q`; only a stand-in runner has been used so far). It has no default band ranges, allocates no values, and takes the required `holiday_basis` parameter because U-4 (holiday date for midnight-crossing bands) is still OPEN. Also not wired in. Do not implement anything else from these documents without an authorized task; next is Task 3 (operational schedule data model and migrations; needs a real PostgreSQL to finish). Keep the legacy unique constraint; never edit migrations 0001-0020; B9 stays excluded.
Schema (Task 3; APPLIED and tested on PostgreSQL 18.0 by the owner on 2026-11-29 - see development_status.md; the compose file still targets PostgreSQL 16, which has not been run): migrations 0021 (`operational_schedules`, `operational_schedule_versions`, `pbs_operational_schedule_assignments`) and 0022 (nine nullable/defaulted period columns on `hourly_power_entries`, partial unique index, guard trigger) exist; Alembic head is 0022. The database accepts only the approved initial profile, period columns are NULL for all existing rows, the legacy key and its unique constraint are untouched, and no application code uses the new objects yet. The owner's run applied 0021-0022, passed the up/down/up and ORM-parity tests and 22 of 25 new integration tests; the 3 failures were wrong expectations in the tests (fixed, awaiting a re-run). After migrating, re-apply the runtime-role grants.
Schema update (Task 4; APPLIED and tested on PostgreSQL 18.0 by the owner, 2026-11-29): migration 0023 adds the TOU tables (`tou_schedules`, `tou_schedule_versions` with DRAFT/ACTIVE/RETIRED lifecycle and activation coverage check, `tou_time_bands`, `tou_holiday_calendar_entries`, `pbs_tou_schedule_assignments`); Alembic head is 0023; nothing seeded (no default band ranges) and nothing in the application uses them. Migrations 0021-0023 applied and round-tripped on PostgreSQL 18.0; re-run the two new integration files after the test-expectation fixes (Task 5 = admin APIs + `schedules:*` permissions in 0024).
Task 5 (WRITTEN, NEVER EXECUTED): permissions `schedules:read`/`schedules:manage` (migration 0024; SUPER_ADMIN only; managing ALSO requires the SUPER_ADMIN role, checked in `app/features/schedules/rules.py`), 25 admin routes in `app/features/schedules/` for operational schedules, TOU schedules/versions/bands/activation, the holiday calendar and PBS assignments, audited. Alembic head is 0024. The pure decision logic (`rules.py`) is unit-tested and mutation-tested; the API/service/repository code was only compiled, so verify it on PostgreSQL before building Task 6 on it. Runtime-role grants widened to what these services write: re-apply them (`python -m scripts.db_grants --apply`). OPEN decision U-15: an assignment must start after today (first-assignment exception only for PBS without entries), which blocks scheduling existing PBS effective today.
Task 6 (WRITTEN; integration tests NOT RUN; Tasks 3-5 and the metrics repair verified by the owner 2026-12-02): entry writes now use operational time. `data_entry/periods.py` (pure) decides availability/lateness from the schedule version in force on the operational date; `data_entry/service.py` reads the database clock ONCE per request (`server_now`), fails closed without a schedule (409 `operational_schedule_missing`), stores `period_*`, `schedule_version_id`, `is_late`, `late_reason`, `first_recorded_at` on new entries and the late reason/flag on the revision (migration 0025, `_set_write_context`, which MUST run before the entry is mutated and on every write). Legacy rows keep NULL period columns until the Task 9 backfill. `GET /operational-time/effective` serves the entry screen. U-15 accepted as implemented (no first-assignment-today exception). Not done: `period_start_at` input, frontend (Task 7), reports/TOU (Task 8), backfill/ML/anomaly (Task 9).
Task 7 (PARTIAL; React code written, not compiled/run here): the entry grid is driven by `GET /operational-time/effective` (closed hours read-only, late hours need a reason sent request-level on bulk), CSV import has an optional late reason, history shows late writes, `/admin/schedules` administers schedule assignments (SUPER_ADMIN). TOU admin screens not built. Pure logic in `frontend/src/lib/operationalTime.ts`.
Phase A (decision baseline BPMS-DEC-001 Amendment 1; WRITTEN, not executed against PostgreSQL): late-entry reason = 10 to 200 meaningful characters, new input only (`LATE_REASON_MIN_LENGTH`/`MAX_LENGTH` in `shared/operational_time.py`; `late_reason_invalid`; no DB constraint). First TOU assignment may start today even with entries (`schedules/rules.check_tou_effective_from`; operational assignments keep `check_effective_from`). Separation of duties (D-03) is unconditional: no setting, no role exemption; the approver of a corrected entry differs from the submitter and the latest corrector; refusals are audited as `entry.approve_denied` in their own commit (`data_entry/service._audit_denied_approval`). Forecasting target approval is separate and unchanged.
B1 (WRITTEN, not executed against PostgreSQL): the grace period is ONE global, versioned setting (table `operational_grace_versions`, migration 0026; `/operational-grace`; SUPER_ADMIN; audited; future-effective only). The grace of a period is the version in force at the period's END (`periods.profile_with_grace`). The `grace_minutes` on schedule versions is legacy (DB-pinned to 15, never consulted); never add a PBS or schedule override. Limits (grace 5 to 60, late reason 10 to 200) come from the generated contract.
B5 (WRITTEN, not executed against PostgreSQL): the national holiday calendar is versioned by an append-only revision log (`tou_holiday_calendar_revisions`, migration 0027) that a DATABASE TRIGGER fills; application code never inserts revisions. A retroactive change (date today or past, Asia/Dhaka) needs an explicit reason. Anything that classifies periods must pin and echo the calendar revision (`app/shared/holiday_calendar.py`). There is one calendar; forecasting must use the same one (D-07, not yet wired).
B6 (U-4 approved): TOU holiday classification is per minute by the minute's own Asia/Dhaka date (`shared/tou.py`, `holiday_basis=MINUTE_DATE` is the only value); never classify a crossing interval from its start date or the UTC date. No service uses the engine yet (Stage 2).
B7 (WRITTEN, not executed against PostgreSQL): PBS TOU assignments have a trigger-written, append-only history (`pbs_tou_assignment_history`, migration 0028). Services MUST call `repo.set_assignment_context(db, user_id, reason)` BEFORE mutating a TOU assignment (autoflush; the trigger reads `bpms.assign_actor` / `bpms.assign_reason`). Cancelling an assignment (DELETE) requires a reason. Application code never inserts history rows.
B8 (WRITTEN, not executed): U-7 is enforced by absence plus visibility: nothing assigns a schedule automatically (guarded by `test_schedule_coverage_wiring.py`: only the schedules feature may construct assignments) and `GET /schedule-coverage` lists PBS without a schedule per kind and date. Never default or borrow a schedule for an unscheduled PBS.
Ubuntu/WSL2 testing: `docs/wsl2-ubuntu-setup-and-testing-manual.md` and `./verify-all.sh` (bash twin of `verify-all.ps1`; `--preflight`, `--unit-only`, `--smoke`; refuses a database whose name lacks `test`; ruff/format/mypy are advisory WARN steps). The script and manual were written 2026-12-04 and tested only with stub tools in the authoring sandbox (harness, redaction, refusal, smoke start/stop), never against a real Ubuntu/WSL2 install.
U-8 (IMPLEMENTED and VERIFIED on PostgreSQL 16.16 by the assistant, 2026-12-09; owner decisions: default 24 h, Super Admin-managed and versioned): FLAT_RUN uses an ELAPSED-time threshold (`DetectorParams.flat_run_minutes`, first period start to last period end, at least two readings, a missing period ends a run; `PERIOD_MINUTES=60` until the GATE). The threshold is ONE global, versioned setting (`anomaly_flat_run_versions`, migration 0029, pure rules `app/shared/flat_run_config.py`, bounds 60 to 10080 min; API `/anomaly-settings/flat-run`; permission `anomalies:configure` AND the SUPER_ADMIN role; card on the Data flags page). A scan uses the version in force at the scan instant and records it on every flag (`parameters`) and in the scan audit; flags are reported when the run REACHES the threshold inside the report window. Re-apply runtime grants after migrating. Report: `docs/reports/u8-flat-run-threshold.md`.
D-02 (IMPLEMENTED and VERIFIED on PostgreSQL 16.16 by the assistant, 2026-12-09; 0029 and 0030 applied to the dev database `bpms` (0028 -> 0030) and runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved)): which entry statuses count is ONE central, versioned policy (`entry_eligibility_policy_versions`, migration 0030, Alembic head 0030; pure rules `app/shared/eligibility_policy.py` on the shared `app/shared/versioned_setting.py`; API `/eligibility-policy`; permission `eligibility:configure` AND the SUPER_ADMIN role; card on the Reports page). Baseline APPROVED, CORRECTED, LOCKED; DRAFT is never eligible; PENDING = SUBMITTED and REJECTED = returned to DRAFT (no new states). Reports without `status=` and `/meta` use the policy in force (the `REPORT_DEFAULT_STATUSES` setting is gone); a per-request or per-target choice is kept but recorded (`meta.statuses_overridden`, `eligibility_policy_version`). A target that names no statuses gets the policy at creation. Every training run records `dataset_policy` (policy version at the extraction instant, statuses used, `excluded_by_status`) and a `training.dataset_extracted` audit row. Report: `docs/reports/d02-eligibility-policy.md`.
D-04 (IMPLEMENTED and VERIFIED on `bpms_test` by the assistant, 2026-12-09; migration 0031 applied to the dev database `bpms` (0030 -> 0031) with runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved; `bpms_app` password untouched); Alembic head 0031): a Super Admin (`report_access:manage` AND the SUPER_ADMIN role) grants a REPORT_VIEWER extra PBS one by one (`report_viewer_pbs_grants`: history, never deleted, revocation written once, optional inclusive `valid_to`; API `/report-viewer-access`; card on the Users page). FAIL-CLOSED: `Scope.extra_pbs_ids` may exist only on a principal whose only role is REPORT_VIEWER, with a home PBS, holding only the four read permissions (`EXTRA_SCOPE_PERMISSIONS`); `Principal` raises otherwise, so writes never reach a granted PBS. `Scope.pbs_id` stays the HOME PBS: per-PBS views use `restrict_pbs_id` (home default); lists and totals use `readable_pbs_ids` / `pbs_filter` (home + grants). Repositories filter with `.in_(scope.readable_pbs_ids)`, never `== scope.pbs_id` (except user administration, which stays home-only). Triggers revoke every grant on a home-PBS change, deactivation, removal of REPORT_VIEWER, or a non-read permission added to the REPORT_VIEWER role. WSL2 note: the wall clock steps back about 1.5 s every 30 s; tests comparing a fixed instant with database-written timestamps can fail intermittently. Report: `docs/reports/d04-report-viewer-access.md`.
D-05 (IMPLEMENTED and VERIFIED on `bpms_test` by the assistant, 2026-12-09; migration 0032 applied to the dev database `bpms` (0031 -> 0032) with runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved; `bpms_app` password untouched); Alembic head 0032): what a PBS admin may do to accounts of their own PBS is ONE global, versioned matrix of (role, action) (`admin_delegation_versions`; roles PBS_OPERATOR, REPORT_VIEWER only, never PBS_ADMIN/SUPER_ADMIN; actions CREATE, EDIT, DEACTIVATE, RESET_PASSWORD, UNLOCK). Changes apply IMMEDIATELY (the trigger stamps `effective_from`), with a reason, audited; `admin_delegation:manage` AND the SUPER_ADMIN role; API `/admin-delegation` (`/current` for `users:manage`); card on the Users page. Baseline version 1 = all 10 pairs. Rules: `users/rules.may`; each change needs its own action (role change = EDIT old + CREATE new). The fixed limits (own PBS, no PBS moves, nothing on oneself, last super admin) are not configurable. The frontend offers a PBS admin nothing until the matrix loads. Re-apply runtime grants after migrating. Report: `docs/reports/d05-admin-delegation.md`.
D-07 (IMPLEMENTED and VERIFIED on `bpms_test` by the assistant, 2026-12-09; migration 0033 applied to the dev database `bpms` (0032 -> 0033) with runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved; `bpms_app` password untouched); Alembic head 0033): new forecasting models get ONE extra feature, `target_is_holiday` (Asia/Dhaka date of the target interval start, from the central holiday calendar; `app/ml/holidays.py`). A Super Admin declares the date range the calendar is complete for (`holiday_coverage_versions`, immutable, immediate, reason, audited; `schedules:manage` AND the SUPER_ADMIN role; API `/holiday-coverage`; card on the Training runs page). Outside the coverage the flag is NaN and training / holiday-aware forecasts are REFUSED (`HolidayCoverageError`, not retried); never treat an uncovered date as 'no holiday'. NEW TRAINING FAILS until coverage is declared. Training pins the calendar revision and coverage at the extraction instant (`feature_spec.holidays`, audit); a forecast uses those in force at the forecast moment and records them on `power_forecasts` (both or neither). Each model predicts with ITS OWN stored feature list (`checked_feature_columns`: only the two known sets; missing = pre-D-07 base set); `FEATURE_COLUMNS` is the unchanged base set. Re-apply runtime grants after migrating. Report: `docs/reports/d07-forecasting-holidays.md`.
