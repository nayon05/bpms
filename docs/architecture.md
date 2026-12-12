# Architecture — Bangladesh Power Monitoring System

Status: DRAFT v0.1, based on MASTER_DEVELOPMENT_PROMPT only. No repository has been inspected yet; this must be reconciled with the actual repo in Phase 0.

## 1. System context

```mermaid
flowchart LR
  U[Browser: React SPA] -->|HTTPS /api/v1| API[FastAPI API]
  API --> DB[(PostgreSQL + PostGIS)]
  W[Worker process: jobs + scheduler] --> DB
  W --> ART[(Artifact store, private filesystem)]
  API -->|read-only, verified| ART
```

- API and worker are separate processes sharing code (`app.ml`, models) and communicating **only through PostgreSQL and the artifact directory**. Moving the worker to another host later means pointing it at the same DB and an artifact location (shared volume or object store), nothing more.
- The SPA is static; it holds no authority. All scope and permission checks are server-side.

## 2. Key decisions (ADR summary)

| ID | Decision | Rationale / trade-off |
|----|----------|----------------------|
| D1 | Synchronous SQLAlchemy 2.x + psycopg 3, plain `def` endpoints | Internal tool with modest concurrency; pandas/XGBoost code and the worker are naturally sync; simpler tests and Alembic. Async buys little here. Revisit only if profiling shows thread-pool saturation. |
| D2 | PostgreSQL-backed job queue (`background_jobs`, `FOR UPDATE SKIP LOCKED`, heartbeat/lease) | Persistent, restart-safe, no new infrastructure. Redis/Celery not justified for one server. |
| D3 | One authoritative geometry column per spatial feature | Satisfies "no duplicate coordinates". Lat/lon exposed in API via `ST_Y/ST_X`. |
| D4 | Pure `app/ml` package, no FastAPI imports; `features/forecasting` holds API/service/repo only | Deviation from the prompt's tree (which puts dataset/features code under `features/forecasting`). Keeps ML testable and worker-safe. |
| D5 | Entry corrections stored in append-only `hourly_power_entry_revisions` | `audit_logs` alone is a poor source for "value as known at time T", which ML leakage control needs. |
| D6 | Denormalize `feeder_id`, `pbs_id` onto entries with composite FK to assignment | Fast, scope-safe PBS/Zone/Grid reporting; DB guarantees consistency. |
| D7 | XGBoost native format (JSON/UBJ) + metadata + SHA-256 | Avoids pickle deserialization risk. Joblib only for sklearn objects, loaded solely from registry paths after checksum verification. |
| D8 | Leaflet (react-leaflet) with GeoJSON from API | Lightweight, sufficient for points/polygons. Tile source/offline needs are an open item. |

## 3. Data model (core)

```mermaid
erDiagram
  zones ||--o{ pbs : contains
  grids ||--o{ feeders : has
  feeders ||--o{ feeder_pbs_assignments : "assigned via"
  pbs ||--o{ feeder_pbs_assignments : serves
  feeder_pbs_assignments ||--o{ hourly_power_entries : records
  hourly_power_entries ||--o{ hourly_power_entry_revisions : history
  pbs ||--o{ users : employs
  users ||--o{ user_roles : has
  roles ||--o{ role_permissions : grants
  pbs ||--o{ power_forecasts : forecast
  ml_target_definitions ||--o{ ml_model_versions : defines
  ml_model_versions ||--o{ power_forecasts : produces
  ml_model_versions ||--o{ ml_training_runs : "trained by"
```

### 3.1 Assignments (authoritative, effective-dated)

Columns: `id`, `feeder_id` FK RESTRICT, `pbs_id` FK RESTRICT, `effective_from date NOT NULL`, `effective_to date NULL` (inclusive), `created_by`, `updated_by`, timestamps.

```sql
CREATE EXTENSION IF NOT EXISTS btree_gist;
ALTER TABLE feeder_pbs_assignments
  ADD CONSTRAINT ck_assignment_dates CHECK (effective_to IS NULL OR effective_to >= effective_from),
  ADD CONSTRAINT ex_feeder_assignment_no_overlap
  EXCLUDE USING gist (feeder_id WITH =, daterange(effective_from, effective_to, '[]') WITH &&);
ALTER TABLE feeder_pbs_assignments
  ADD CONSTRAINT uq_assignment_id_feeder_pbs UNIQUE (id, feeder_id, pbs_id);
```

- `daterange(..., '[]')` with NULL upper bound is unbounded, so open-ended assignments need no sentinel date.
- Adjacent ranges (…03-31 / 04-01…) do not overlap under inclusive bounds.
- A trigger on UPDATE/DELETE of assignments rejects changes that would leave existing entries outside the range, and DELETE is blocked when entries exist (FK RESTRICT plus trigger message).
- Reassignment service: lock the feeder row, close the current assignment (`effective_to = new_from - 1 day`), insert the new one, write audit log, one transaction.

### 3.2 Hourly entries

`id`, `assignment_id`, `feeder_id`, `pbs_id` (composite FK `(assignment_id, feeder_id, pbs_id)` → assignments), `entry_date`, `entry_hour smallint CHECK 0..23`, `received_from_grid_mw`, `local_generation_mw`, `loadshed_mw`, `demand_mw` (all `NUMERIC(12,3)`, nullable where not yet entered, `CHECK >= 0` where confirmed), `status`, `version int` (optimistic locking), `entered_by`, `submitted_by/at`, `approved_by/at`, timestamps. `UNIQUE (assignment_id, entry_date, entry_hour)`.

- BEFORE INSERT/UPDATE trigger: `entry_date` must lie within the assignment's range.
- `demand_mw` is stored as operator/source-entered raw data **only if** the business confirms it is an entered/measured value. Derived demand is computed in the dataset layer under a versioned target definition, never silently persisted as "official".
- Indexes: `(pbs_id, entry_date, entry_hour)`, `(feeder_id, entry_date, entry_hour)`, `(status)`; grid reporting joins feeders→grids.

### 3.3 Workflow (PROPOSED, needs business confirmation)

| From | To | Who | Notes |
|------|----|-----|-------|
| DRAFT | SUBMITTED | PBS_OPERATOR/PBS_ADMIN of owning PBS | validates completeness |
| SUBMITTED | APPROVED | PBS_ADMIN (own PBS) | approver ≠ submitter is a policy option |
| SUBMITTED | DRAFT | PBS_ADMIN | return with reason |
| APPROVED | CORRECTED | PBS_ADMIN | reason required; writes revision |
| CORRECTED | APPROVED | PBS_ADMIN | re-approval |
| APPROVED/CORRECTED | LOCKED | PBS_ADMIN or SUPER_ADMIN | period close |
| LOCKED | CORRECTED | SUPER_ADMIN only | reason required, audited |

All other transitions are rejected. Which statuses count as "eligible" for reports and for ML (e.g. APPROVED, CORRECTED, LOCKED) is an open decision.

### 3.4 Audit

`audit_logs` (JSONB old/new, actor, action, entity, IP, UA, request ID). Protection: application DB role gets INSERT/SELECT only (no UPDATE/DELETE/TRUNCATE), plus a trigger that raises on UPDATE/DELETE. Note a DB superuser/owner can still bypass this; document it and consider periodic export or hash chaining if the business requires stronger tamper evidence. Consider monthly partitioning if volume grows.

### 3.5 Geography

PBS: `office_point geometry(Point,4326)`, `service_area geometry(MultiPolygon,4326)`, address/division/district/upazila/postal code (text initially; lookup tables later if a verified admin-boundary source exists). Grid: `site_point`, `site_boundary` (site, **not** service/coverage), `elevation_m`. GiST indexes; CHECK via `ST_IsValid`; coordinate range validated at schema level. All nullable until verified.

### 3.6 ML tables

- `ml_target_definitions`: name, `version`, description, source semantics (measured / operator-entered / derived), formula spec (structured, not free-text-executed), feeder aggregation method, `status` (DRAFT/APPROVED/RETIRED), approved_by/at. Unique `(name, version)`. Approved rows immutable.
- `ml_model_versions`: target_definition_id, algorithm, scope (global vs per-PBS), artifact_path (relative), `artifact_sha256`, feature spec, hyperparameters, training_run_id, status (CANDIDATE/ACTIVE/ARCHIVED/REJECTED). Partial unique index: one ACTIVE per `(target_definition_id, scope)`.
- `ml_training_runs`: target def, data window, **data cutoff**, split config, dataset hash, metrics JSONB, status, error, job id, requested_by.
- `power_forecasts`: pbs_id, target_definition_id, model_version_id, `generated_at`, `forecast_origin`, `target_ts`, `horizon_hours`, `predicted_mw`, nullable `lower_mw/upper_mw`, `input_cutoff`, `data_quality_status`. Unique `(pbs_id, model_version_id, forecast_origin, target_ts)` makes forecast jobs idempotent. Index `(pbs_id, target_ts)`. At ~80 PBS × 24 horizons × hourly generation this reaches roughly 17M rows/year; plan retention or monthly partitioning before it hurts.
- `background_jobs` (added; not in the prompt list): type, payload, status, attempts, `locked_by`, `heartbeat_at`, `scheduled_for`, `idempotency_key` UNIQUE, error. A partial unique index limits RUNNING training jobs to one.
- `anomaly_detections`: statistical flags for human review (migration 0012, written, never applied). Produced by the pure detector `app/ml/anomaly.py`; nothing reads them to change or exclude data. No endpoint, worker job or UI yet.

## 4. Authorization

- Effective scope computed from the token's user id → DB (`users.pbs_id`, roles → permissions). Permission checks are FastAPI dependencies; **PBS scope filters live in repositories** so a forgotten check in a router cannot leak data.
- Cross-scope access returns 404 (not 403) where existence should not leak.
- A user with a non-super role must have `pbs_id` set (service-level check plus audit; DB check is not possible across tables without a trigger).
- REPORT_VIEWER scope (own PBS / Zone / national) is an open decision.

## 5. ML pipeline architecture

1. Gate: approved target definition required.
2. Extract entries as of cutoff (revisions + status eligibility), join the historically correct assignment.
3. Aggregate to PBS-hourly series per the definition; build a complete hourly index in `Asia/Dhaka`; record gaps rather than filling silently.
4. Data-quality summary (completeness, duplicates, outliers, assignment-change windows).
5. Features: calendar, lags (≥1h, 24h, 168h as available at forecast time), trailing rolling stats shifted by ≥1, completeness flags; holidays only from the central calendar inside its declared coverage (D-07).
6. Rolling-origin evaluation vs seasonal baselines; global XGBoost model with PBS feature vs per-PBS (decision after data review; short history favors a global model or baseline-fallback).
7. Register candidate; promotion requires recorded acceptance criteria; rollback re-activates the previous version atomically.
8. Scheduled inference writes idempotent forecasts; failures recorded in `background_jobs`; last-success monitoring exposed on the health/status endpoint.

Assignment changes inside the training window break series continuity at the PBS level (a feeder moving between PBS shifts both series). The pipeline must flag these windows; whether to exclude or adjust is a decision after reviewing real data.

## 6. Review findings (issues to resolve before/while building)

Blocking or high impact:

1. **Demand definition unapproved** – blocks Phases 7–10 production use. Everything before is unaffected.
2. **Hour convention** – is `entry_hour = 7` the interval 07:00–08:00 or ending at 07:00? Wrong guess shifts all lags and misaligns reports.
3. **Eligible statuses** for reporting/training undefined.
4. **Feeder aggregation semantics** – independent contributions vs repeated PBS totals; summing wrongly double-counts.
5. **Reproducibility** – "data as known at cutoff" requires revisions (D5); `audit_logs` alone is insufficient.

Medium:

6. **PBS Zone history** – `pbs.zone_id` is mutable; if a PBS moves Zone, historical Zone reports silently change. Either forbid changes (audited, rare) or add effective-dating later. Needs a business answer.
7. **Mid-day reassignment** – date-granular assignments cannot represent it. State the limitation in business rules.
8. **Concurrency** – `version` column + optimistic locking on entry updates and workflow transitions.
9. **Auth lifecycle** – JWT-only logout is impossible; use short access tokens + hashed, revocable refresh tokens.
10. **Pickle risk** – addressed by D7; never load artifacts not created by the worker and registered with a matching checksum.
11. **Admin-boundary free-text** (division/district/upazila) invites inconsistent spellings; use a controlled lookup when a verified source exists.
12. **Single-server resource contention** – cap worker CPU threads (`OMP_NUM_THREADS`, XGBoost `n_jobs`), one training at a time, run heavy jobs off-peak.
13. **Bulk entry** – 24 hours × many feeders per day needs a grid-style entry screen and bulk upsert endpoint; consider CSV import (not in the prompt).

Low:

14. Prediction intervals: split-conformal, evaluated forward in time, **off by default** and published only when the model's own evaluation passes a documented rule (`docs/ml-pipeline.md`). Bounds stay NULL otherwise.
15. `anomaly_detections` has no phase assigned; keep scaffolding only.

## 7. Observability

Structured JSON logs with request/correlation ID; `/health` (liveness) and `/health/ready` (DB, extensions); worker heartbeat; last successful forecast/training timestamps surfaced to the dashboard.

## 8. Frontend (stages F1-F14; see `frontend_implementation_plan.md` for status)

* **Layers.** `src/contract` (generated from the backend: permissions, workflow transitions, vocabularies, limits - never edited) ->
  `src/lib` (pure rules, tested with `node:test`) -> `src/api` (typed client, single-flight token refresh) -> `src/hooks` ->
  `src/components` (shared UI, `QueryState` for every data view) -> `src/features/<area>` (screens). Components stay thin; a rule that
  can be pure lives in `lib` with a test first.
* **Authority.** The server decides. Menus, route guards and hidden buttons are conveniences generated from the same contract the backend
  exports; every screen still handles 401/403/404/409/422 from the server. Cross-PBS access is a 404 and is shown as "not found".
* **State.** Server state in TanStack Query (training runs poll only while a run is open; the pipeline status page and the forecast dashboard refresh on a timer); view state that is worth sharing lives in the
  URL (paging, filters, dashboard PBS/horizon, the open model) and is validated on read, never trusted.
* **Honesty rules.** Missing values are dashes, never zero; unapproved targets are labelled experimental; forecast screens state that
  intervals appear only when the server sends a published pair (otherwise "not available") and quote sample sizes; monitoring screens report "unavailable" rather than looking healthy when the status
  call fails.
* **Documentation that cannot drift.** `docs/screen-permissions.md` is generated from `NAV_ITEMS` plus the role contract, and CI fails
  when it or `generated.ts` is stale.
* **Quality gates.** CI job `frontend`: drift checks, strict type-checks, lint (incl. `jsx-a11y`), core and component tests, build, bundle
  budget, `npm audit`, and a type-check of the end-to-end specs (`typecheck:e2e`). The Playwright specs themselves (`frontend/e2e/`,
  see its README for the status of each run) run against a live stack by hand; CI does not run them.

## Scheduled drift monitoring (2026-11-25)
`DRIFT_CHECK` joins TRAIN / FORECAST / ANOMALY_SCAN / MAINTENANCE as a job type (registered in `JobType`, `MAX_ATTEMPTS`, `HANDLERS`, the `ck_job_type` constraint, the scheduler and `--types`). Flow: scheduler (per UTC day) -> `drift_job.run_drift_check_job` -> `scoring.score_pbs_window` (shared with the accuracy API) -> `ml.drift` (detector) -> `ml.drift_check` (classification) -> `model_drift_checks` -> `monitoring.drift_status` -> Pipeline status card. Advisory only.

## Reports (Task 8, Task 10, REP-2; 2026-12-12)

One feature, `backend/app/features/reports/`, serves the Reports page and every download:

| Layer | File | Role |
|---|---|---|
| HTTP | `router.py` | parameters only: dates, statuses, detail, place filters (`zone_id`, `pbs_id`, `grid_id`, `feeder_id`) and `hour_from`/`hour_to` are plain route parameters, so the route security audit (`tests/unit/test_route_security.py`) sees every id |
| Rules | `service.py`, `logic.py`, `tou_logic.py` | resolve the filters against the caller's scope (`_resolve_place`: `scope.pbs_filter` plus the scoped PBS, Zone, Grid and Feeder lookups; anything not visible is 404), validate ranges (`MAX_DAYS`), pick the eligibility policy, build `meta` (filters, warnings, policy version); `export_report` runs any report kind for a file |
| SQL | `repository.py` | three building blocks, each taking the same `PlaceFilter` (scope PBS ids, place ids, hour window), so a filter is applied once in SQL and never re-filtered in Python |
| Files | `export.py` | `ExportTable` (title, caveat lines, columns, rows) rendered to xlsx, pdf or streamed csv |

The SQL building blocks:
- `FEEDER_HOURS_SQL`: one row per feeder and Asia/Dhaka clock hour, with the PBS the feeder belonged to at that hour (the assignment in force). The entity reports (PBS, Grid, Zone, Feeder; Hourly, Daily, Monthly, Whole period) and TOU group it differently; they never read entries directly. This is why the levels add up and a moved feeder is counted once.
- `_FD_CTE`: feeder-days with their expected periods from each day's own schedule version (U-5 cut, hour window), used by completeness, missing data and data quality.
- `entry_stats`: status, null and revision counts for data quality.

Downloads never have their own query: `service.export_report` calls the screen's service function with one page of `limit + 1` rows, refuses above the format's limit (REP-2-Q4), then adds what only a file needs: the filters as codes and the account's reach. The router audits (`reports.export`) and commits before returning the file.

Frontend: `features/reports/ReportsPage.tsx` keeps its whole state in the address (`lib/reportUrl.ts`, `lib/place.ts`); the place and hour fields are shared with Entry review (`components/forms/PlaceFilterFields.tsx`, `HourRangeFields.tsx`); `lib/reports.ts` builds report and export queries and the column sets; limits come from the generated contract (`LIMITS`). E2E: `frontend/e2e/tests/reports.spec.ts`.
