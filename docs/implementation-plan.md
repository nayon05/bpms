# Implementation Plan — Bangladesh Power Monitoring System

Status legend: TODO · IN PROGRESS · DONE (only after tests actually ran) · BLOCKED.
Last updated: 2026-10-09 (draft; no repository inspected yet).

## 0. Phase 0 — Repository inspection (do first, in Claude Code)

Run and record actual output: `git status`, `git log -5`, directory tree, dependency manifests, existing tests, `python --version`, `node --version`, `psql --version`, and whether PostGIS and `btree_gist` are installable (`SELECT * FROM pg_available_extensions WHERE name IN ('postgis','btree_gist');`). Summarize existing vs missing components. Do not overwrite useful work.

Exit: inspection summary appended here; `CLAUDE.md` reconciled with reality (real commands).

## 1. Phases

| # | Phase | Key deliverables | Required tests | Exit criteria |
|---|-------|------------------|----------------|---------------|
| 1 | Setup & config | repo skeleton, typed settings, `.env.example`, DB session, health endpoints, compose file for PostgreSQL+PostGIS, CI skeleton, lint/type tooling | health test, settings validation | app boots; tooling runs; commands in CLAUDE.md verified |
| 2 | Migrations & core models | extensions revision, zones, pbs, grids, feeders, assignments (exclusion constraint + triggers), users/roles/permissions, entries + revisions, audit_logs protection | real-PostgreSQL tests: FKs, NOT NULL, overlap rejection, adjacency allowed, entry-outside-assignment rejected, audit UPDATE/DELETE rejected | migrations apply and downgrade cleanly on a fresh DB; constraints proven by tests |
| 3 | Auth, RBAC, audit | login, token lifecycle, refresh revocation, permission dependencies, scope resolver, audit service, rate limiting on auth | auth flows, permission matrix, cross-PBS denial, audit record creation, no secrets in logs | no endpoint reachable without auth/permission |
| 4 | Master data | CRUD for Zone/PBS/Grid/Feeder, transactional reassignment service, geography fields (nullable) | assignment overlap/adjacency, historical attribution after reassignment, delete protection | reassignment preserves history; audited |
| 5 | Hourly entry & workflow | entry CRUD, bulk upsert, state machine, revisions, optimistic locking, validations | transition table tests, locked-record protection, revision creation, uniqueness | unauthorized changes to approved/locked rows impossible |
| 6 | Reports & data quality | PBS/Grid/Zone hourly+daily, date ranges, missing-data and completeness | cross-zone grid attribution, no double counting, status/correction handling | Grid spanning multiple Zones reports correctly |
| 7 | Target definition & dataset (**partly BLOCKED**) | `ml_target_definitions` + approval gate, dataset builder (as-of cutoff, correct assignment history), data-quality summary | approval gate blocks training, as-of reconstruction, aggregation, gap handling | scaffolding done; production use BLOCKED until definition approved |
| 8 | Baseline, candidate, evaluation | seasonal baselines, features, XGBoost, rolling-origin eval, metrics (MAE, RMSE, WAPE, bias, coverage) by horizon/PBS/quality | leakage tests, chronological split, reproducibility, insufficient-history handling | measured comparison vs baseline recorded in `docs/model-evaluation.md` |
| 9 | Registry, worker, forecasts | `background_jobs`, worker loop, scheduler, registry/promotion/rollback, idempotent forecast persistence, restart recovery | job state, retry, single-training lock, lease expiry, idempotency | killing the worker mid-job recovers correctly |
| 10 | Forecast API | endpoints in the prompt §10, `202` for training, scoped access | permission and scope tests, schema validation | cross-PBS forecast access denied |
| 11 | Frontend | login, permission-aware nav, admin CRUD, entry/workflow, reports, forecast dashboard, accuracy, training status | form validation, nav by permission, loading/empty/error states, API integration | typecheck + lint + tests pass; no hard-coded data |
| 12 | Geography UI | GeoJSON endpoints, Leaflet map, spatial filters | GeoJSON validity, null-geometry handling | map renders only verified data |
| 13 | Hardening & deploy prep | security review, dependency scanning in CI, full integration run, docs, deployment guide | full suite, security checklist | documented limitations; deployment steps verified on a staging-like host |

Each phase ends with: files changed summary, formatters/type checks/tests run (real output), diff review, remaining issues, plan updated, next safe step.

## 2. Dependencies

2 → 3 → 4 → 5 → 6. Phase 7 needs 5 (data) and the approved definition. 8 needs 7. 9 needs 8. 10 needs 9. 11 can start after 4 for admin screens, forecast screens after 10. 12 needs 4 and verified location data.

## 3. Proposed first implementation step (Phase 1)

Files: `backend/pyproject.toml`, `backend/app/{main,config,database}.py`, `backend/app/core/logging.py`, `backend/app/features/health/router.py`, `backend/tests/test_health.py`, `backend/tests/test_config.py`, `.env.example`, `docker-compose.yml`, `.github/workflows/ci.yml`, `README.md`.
Tests: health endpoint, config rejects missing secrets, DB readiness check against real PostgreSQL.

## 4. Risks

| Risk | Impact | Mitigation |
|------|--------|-----------|
| Demand definition never approved or changes | forecasts meaningless | versioned target definitions; gate; relabel experimental outputs |
| PostGIS/`btree_gist` unavailable or privileges missing | no integrity guarantees | check in Phase 0; stop and report, do not weaken constraints |
| 3–12 months of data covers at most one seasonal cycle | cannot learn annual seasonality; unstable evaluation | conservative rolling-origin evaluation, baseline fallback, report uncertainty, no interval claims |
| Data entry gaps/late corrections | biased training | completeness metrics, as-of reconstruction, data-quality status on forecasts |
| Feeder reassignment mid-training window | series discontinuities | flag windows in dataset QA |
| Single-server contention | API latency during training | one training job, thread caps, off-peak scheduling |
| Hour-convention error | systematic misalignment | resolve before Phase 5 UI/validation and Phase 7 |

## 5. Definition of Done

Per the master prompt §16. Forecasting is not production-ready until the demand definition is approved, aggregation verified, leakage-safe evaluation completed and beating the agreed baseline against business acceptance thresholds, artifacts tracked, forecast APIs permissioned, scheduled forecasts monitored, and actual-vs-forecast evaluation available.

## 6. Open decisions

**All items below are DECIDED: see `docs/decisions.md` (BPMS-DEC-002, 2026-12-09). The table is kept as history.**

| # | Question | Blocks |
|---|----------|--------|
| 1 | Official definition of `demand_mw` (measured / entered / derived); feeder values independent or repeated totals; aggregation method; named approver | Phase 7+ production |
| 2 | Hour convention: hour-beginning or hour-ending; timezone fixed to Asia/Dhaka? | Phase 5, 7 |
| 3 | Which statuses are eligible for reports and ML | Phase 6, 7 |
| 4 | Workflow policy: approver ≠ submitter? who may lock/unlock? | Phase 5 |
| 5 | REPORT_VIEWER scope (own PBS, Zone, national) | Phase 3, 6 |
| 6 | May a PBS change Zone? Is historical Zone attribution required? | Phase 4, 6 |
| 7 | Can `demand_mw` be entered directly, or must it be derived? | Phase 2, 5 |
| 8 | Target OS and process supervisor: DECIDED (D-09, 2026-12-09) Ubuntu 24.04 LTS + systemd; units in `deploy/systemd/` | Phase 1 compose/CI, Phase 13 |
| 9 | Holiday calendar source | Phase 8 |
| 10 | Acceptance thresholds for promotion (e.g. required improvement over baseline) | Phase 8–9 |
| 11 | Package manager (uv proposed), Python/Node/PostgreSQL versions available | Phase 1 |
| 12 | Map tile source and whether offline use is needed | Phase 12 |
| 13 | Expected PBS/feeder counts (affects forecast table retention and entry UX) | Phase 5, 9 |

## 7. Progress log

### Phase 0 — inspection (2026-10-09, sandbox, not the user's machine)
Sandbox: Python 3.12.3, Node 22.22.2, uv present. NOT present: PostgreSQL/psql, Docker, FastAPI, SQLAlchemy, pydantic, pytest, ruff, mypy; no network (pip install fails). No git repository. The user's real environment (OS, PostgreSQL/PostGIS availability, Python/Node versions) is still UNKNOWN — run Phase 0 commands there.

### Phase 1 — Setup & config: IN PROGRESS (files written, NOT verified)
Written: backend/pyproject.toml, app/{config,database,main}.py, core/logging.py, features/health/router.py, tests (config, health), .env.example, docker-compose.yml, CI workflow, README, .gitignore.
Actually verified here: all Python files compile; YAML/TOML parse; JSON log formatter and request-ID regex behave as expected.
NOT verified (dependencies/DB unavailable): pytest suite, ruff, mypy, app boot, /health/ready against PostgreSQL, docker compose, CI run, `uv lock`.
Exit for DONE: run `uv sync && uv run pytest && uv run ruff check . && uv run mypy app` and the readiness test against PostGIS on the user's machine; correct CLAUDE.md §10 commands with real results.
Next safe step after DONE: Phase 2 (extensions revision, core tables, assignment exclusion constraint + triggers) — write a plan first (risky migration).

### Phase 2 PLAN (written before implementation, 2026-10-09)
Scope: Alembic setup + 6 small raw-SQL revisions (authoritative) + ORM models mirroring them + real-PostgreSQL tests.
Revisions: 0001 extensions+shared trigger functions · 0002 zones/pbs/grids/feeders (+geometry, GiST) · 0003 users/roles/permissions (+seed 4 roles) · 0004 feeder_pbs_assignments (CHECK, GiST exclusion, trigger) · 0005 hourly_power_entries + revisions (+triggers) · 0006 audit_logs (append-only triggers).
Affected: all core tables; nothing exists yet, so no backward-compat risk. Migrations are hand-written SQL (geometry, exclusion, triggers are not autogenerate-safe); ORM models are checked against the DB by a drift test.
Assumptions that do NOT depend on open decisions: entry_hour stored 0-23 (hour-beginning vs hour-ending left undefined, documented); demand_mw is a nullable raw column (decision #7 open; nothing derives it); all four MW columns CHECK >= 0 (pending business confirmation, trivially relaxable); pbs.zone_id mutable with no Zone history (decision #6 open); status stored as varchar+CHECK, not a PG enum.
Tests (need real PostgreSQL+PostGIS, TEST_DATABASE_URL): NOT NULL zone/grid, overlap rejected, adjacency allowed, open-ended overlap rejected, inverted range rejected, entry outside range rejected, uniqueness, hour range, negatives, assignment delete/shrink blocked when entries exist, revisions written and immutable, audit UPDATE/DELETE/TRUNCATE blocked, historical attribution after reassignment, migration upgrade/downgrade/upgrade, ORM-vs-DB column drift.

### Phase 2 — Migrations & core models: IN PROGRESS (written, NOT verified)
Written: alembic.ini, migrations/env.py, revisions 0001-0006, ORM models for all core tables (app/models.py registry), tests/integration/{conftest,test_constraints,test_migrations}.py (19 tests).
Verified in sandbox: Python compiles; revision chain 0001→0006 is linear; parentheses balance. NOTHING executed against PostgreSQL (none available here) and geoalchemy2/alembic/sqlalchemy are not installed, so migrations, triggers, exclusion constraint and all 19 integration tests are UNTESTED. Expect to fix first-run errors.
To verify: `uv sync`; point TEST_DATABASE_URL at a THROWAWAY PostGIS database; `uv run pytest tests/integration -v`. Paste failures back.
Assumptions to confirm (see docs/database-schema.md): MW columns CHECK >= 0; revisions written by DB trigger; no PBS Zone history; hour convention undefined; permissions seeded in Phase 3.

### Phase 3 — Auth, RBAC, audit: IN PROGRESS (written; partly verified)
Written: core/{exceptions,permissions,rate_limit,password_policy,context,security}.py, dependencies.py, features/audit/{sanitize,service}.py, features/auth/{models,schemas,service,router,rate_limits}.py, features/users/repository.py, migration 0007 (refresh_tokens + permission/role seed), scripts/create_superuser.py, error envelope + validation handler in main.py, docs/security.md.
ACTUALLY RUN here (stand-in runner, not real pytest): 15 unit tests for permissions/scope matrix, rate limiter, audit sanitizer, password policy: 15 passed. Also verified the 0007 seed literal equals ROLE_PERMISSIONS (37 pairs, 16 permissions).
NOT run (missing argon2, PyJWT, FastAPI, SQLAlchemy, PostgreSQL): tests/unit/test_security.py (5), tests/integration/test_auth_api.py (8), test_rbac_seed.py (1); app boot; migration 0007.
Open items: REPORT_VIEWER scope (decision #5, defaulted to own-PBS), role/permission split needs business confirmation, no user admin API yet, API-level cross-PBS denial test arrives with the first scoped endpoints (Phase 4).

### Phase 4 — Master data, assignments, reassignment: IN PROGRESS (written; partly verified)
Written: features/{zones,pbs,grids,feeders,network_assignments}/{schemas,repository,service,router}.py, network_assignments/planning.py (pure), core/db_errors.py (pure), shared/{db,geo,pagination}.py, migration 0008 (PBS Zone guard), docs/business-rules.md, tests: unit (reassignment planning 7, db error mapping 2) and integration test_master_data_api.py (12 tests: auth/permissions, CRUD+geography+audit, validation, duplicates, delete protection, PBS-scope isolation incl. cross-PBS 404, overlap/adjacency/as_of, reassignment history, trigger-backed backdate block, Zone-change block).
ACTUALLY RUN here (stand-in runner, not pytest): all pure unit tests, 25 passed (permissions incl. ensure_visible, rate limiter, sanitizer, password policy, reassignment planning, DB-error mapping).
NOT run: everything needing FastAPI/SQLAlchemy/geoalchemy2/PostgreSQL: all routers/services/repositories, migration 0008, 12 new integration tests (plus earlier 28 integration + 5 security tests pending).
Decision taken (needs your confirmation): PBS Zone frozen once measurements exist.
Next safe step: Phase 5 (hourly entry workflow) — blocked on decisions #2 hour convention, #3 eligible statuses, #4 approver != submitter / who may lock, #7 can demand_mw be entered.

### Phase 5 — Hourly entry & workflow: IN PROGRESS (written; partly verified)
Written: features/data_entry/{workflow(pure),schemas,repository,service,router}.py, shared/timezone.py, migration 0009 (state guard trigger), config flags (WORKFLOW_REQUIRE_DISTINCT_APPROVER, ALLOW_DEMAND_ENTRY, BULK_ENTRY_MAX_ITEMS), tzdata dependency, tests: unit test_entry_workflow (11) and integration test_entries_api (9) + 3 new trigger tests in test_constraints.
ACTUALLY RUN here (stand-in runner, not pytest): all pure unit tests: 36 passed (incl. full workflow table, permission split, DB-trigger pair parity with the Python table, Dhaka-vs-UTC date).
NOT run (no FastAPI/SQLAlchemy/PostgreSQL here): service/router, migration 0009, 12 new integration tests, and all earlier integration tests.
Defaults taken for OPEN decisions (all configurable/flagged): #2 hour convention NOT interpreted; #3 eligible statuses deferred to Phase 6; #4 approver may equal submitter, lock = PBS_ADMIN/SUPER_ADMIN, unlock = SUPER_ADMIN; #7 demand_mw accepted as raw entered value (flag to disable).
Known gaps: no CSV import; no grid-style entry UI yet (Phase 11); no "entries for a day" completeness view (Phase 6).
Next: Phase 6 (reports + data quality) — needs decision #3 (eligible statuses) and #5 (REPORT_VIEWER scope); default plan: report only APPROVED/CORRECTED/LOCKED, make the set a parameter.

### Phase 6 — Reports & data quality: IN PROGRESS (written; partly verified)
Written: features/reports/{logic(pure),schemas,repository,service,router}.py, config REPORT_DEFAULT_STATUSES, docs/business-rules.md reporting section, tests: unit test_report_logic (6) and integration test_reports_api (11: grid-spanning-zones no double count, status eligibility, daily avg/peak, reassignment attribution, PBS-scope no-leak + 404/403/401, range validation, completeness incl. reassignment split, missing hours, today excluded, data-quality counts).
ACTUALLY RUN here (stand-in runner, not pytest): all pure unit tests (42 passed).
NOT run: report SQL (generate_series CTE, FILTER aggregates, expanding bind params), service/router, and the 11 integration tests. Raw-SQL reports are the part most likely to need first-run fixes.
Defaults for OPEN decisions: #3 eligible = APPROVED/CORRECTED/LOCKED (parameter); #4 feeder values summed as independent (warned in every response); #5 REPORT_VIEWER own-PBS only.
Not done: CSV/Excel export, dashboard summary endpoint, anomaly detection, performance tuning (no EXPLAIN on real data yet; indexes exist on (pbs_id,date,hour), (feeder_id,date,hour)).
Next: Phase 7 (target definition + dataset builder). BLOCKED for production use until the demand definition is approved and hour convention decided; safe parts: ml_target_definitions table + approval gate, as-of dataset reconstruction from revisions, PBS-hourly series builder with gap recording, data-quality summary.

### Phase 7 — Target definition & dataset (safe scaffolding): IN PROGRESS (written; partly verified)
Written: migration 0010 (ml_target_definitions + CHECKs + immutability/delete trigger, two new SUPER_ADMIN permissions `forecast:target_manage|approve`, revision `recorded_at` default clock_timestamp()), features/forecasting/{models,schemas,repository,service,router}.py, app/ml/{target,gate,dataset,extract,quality}.py, config TARGET_APPROVAL_REQUIRE_DISTINCT_USER, docs/ml-pipeline.md.
Tests: unit test_ml_target_and_gate (3) + test_ml_dataset (11) — ACTUALLY RUN here with pandas 3.0.2: all pass (spec validation, gate, SUM/MEAN/MAX, partial/missing, coverage changes, both hour conventions, hash determinism, quality heuristics, empty input, regular grid). Integration (NOT run): 4 constraint tests, test_target_definitions_api (6), test_dataset_extraction (4: as-of cutoff, latest-status eligibility, per-period PBS attribution, assignments created after cutoff).
ACTUALLY RUN total: 57 pure unit tests pass (all unit tests except test_security.py, which needs argon2-cffi and PyJWT) (stand-in runner, not pytest).
BLOCKED for production use until the business (a) approves a target definition (demand semantics, feeder aggregation, eligible statuses) and (b) the approval records the hour convention. Resolving open decisions #1 and #2 now happens through the approval record rather than by assumption.
Known limitations: assignment edits after cutoff not reconstructed; float64 used for modelling (DB keeps NUMERIC); data-quality endpoint is synchronous and bounded (1 PBS, 400 days).
Next: Phase 8 (features, seasonal baselines, XGBoost, rolling-origin evaluation). It can be built and unit-tested on synthetic series now (all code is gated by assert_trainable for real runs), but NO accuracy claim is possible without real approved data; xgboost is not installed in this sandbox, so the candidate model code would be untested here.

### Phase 8 — Baselines, candidate, evaluation: IN PROGRESS (written; verified on SYNTHETIC data only)
Written: app/ml/{errors,features,baselines,models,evaluation,acceptance}.py, tests/unit/{synth,test_ml_features,test_ml_evaluation}.py, docs/model-evaluation.md, ML dependencies added to pyproject (pandas, numpy, scikit-learn, xgboost, joblib; NOTE: Phase 7 used pandas/numpy without them being declared - fixed now).
ACTUALLY RUN here (stand-in runner): 21 new unit tests all pass, incl. leakage property test (future data mutated, earlier features unchanged), a MUTATION test proving the guard catches injected leaks, split-invariant test via a spy on the fit call, determinism (identical JSON on re-run), insufficient/invalid history, missing data, all 24 horizons, acceptance logic. Total pure unit tests run: 78 (all except test_security.py).
Candidate model run here = scikit-learn HistGradientBoostingRegressor. XGBoost is NOT installed in the sandbox: make_model('xgboost') path is untested; run the ML tests with xgboost installed.
Synthetic smoke numbers (pipeline sanity only, NOT accuracy): candidate WAPE 3.1% (h1) / 4.5% (h24) vs seasonal-day 6.7% / 7.1% on an AR(1)+seasonal synthetic series.
No real evaluation exists. Promotion criteria intentionally have no defaults (decision #10 open).
Next: Phase 9 (registry, worker, forecast persistence). Safe to build: ml_model_versions/ml_training_runs/power_forecasts/background_jobs tables, job queue with SKIP LOCKED + lease recovery, registry with checksummed artifacts and promotion/rollback guarded by assert_trainable + AcceptanceCriteria, idempotent forecast writes. Still blocked for real use: approved target definition, real data, accepted criteria.

### Phase 9 — Registry, worker, forecast persistence: IN PROGRESS (written; pure parts verified, SQL NOT run)
Written: migration 0011 (background_jobs, worker_status, ml_training_runs, ml_model_versions, power_forecasts + CHECKs, unique partial indexes, model lifecycle trigger), app/jobs/{states,schedule,queue,scheduler}.py, app/ml/{artifacts,pipeline,health,registry_states,tasks}.py, features/jobs/models.py + forecasting models, features/forecasting/{registry_service,monitoring}.py, workers/main.py, docs/deployment.md, config + .env.example. No HTTP endpoints (Phase 10).
ACTUALLY RUN here (stand-in runner): 19 new unit tests pass - retry/backoff/lease policy, idempotency buckets, model-transition parity with the DB trigger, artifact path safety (traversal, symlink escape, drive/UNC), joblib roundtrip with identical predictions, restrictive file modes, TAMPERED PICKLE REJECTED BEFORE DESERIALIZATION, train->save->load->forecast end to end on synthetic data, input-quality statuses, insufficient-data refusal, health alert rules. Total pure unit tests run: 97 (all unit tests except test_security.py).
NOT run (needs PostgreSQL): migration 0011, all queue SQL (claim/lease/recovery/single-TRAIN), registry services, worker loop, and 20 new integration tests (test_jobs_queue 10, test_registry 7, test_worker_e2e 3: request->train->candidate->promote->schedule->forecast->monitor on synthetic entries, failure paths, crash recovery).
Known limitations: no HTTP API yet; per-PBS models only; xgboost path untested; orphan artifacts possible if the worker dies between writing the file and committing (cleanup attempted on handled errors only); forecast table growth needs retention/partitioning; heartbeat thread shares nothing with the handler session by design.
BLOCKED for real use: approved target definition + real data + accepted criteria (decision #10); no accuracy claim exists.
Next: Phase 10 (forecast API: GET forecasts/actuals/accuracy/models/data-quality/status, POST training-runs (202), promote/rollback) on top of the Phase 9 services.

### Phase 10 — Forecast API: IN PROGRESS (written; pure parts verified, HTTP/SQL NOT run)
Written: features/forecasting/{api_schemas,forecast_service,models_service,router_forecasts,router_models}.py, app/ml/{accuracy,summary}.py, docs/api-guide.md; endpoints: GET pbs/{id} (+horizon), pbs/{id}/actuals, pbs/{id}/accuracy, models, models/{id}, training-runs, training-runs/{id}, status; POST training-runs (202 + Location), models/{id}/promote|rollback|reject.
ACTUALLY RUN here (stand-in runner): 6 new unit tests (accuracy scoring: per model/horizon metrics, unfinished intervals pending, missing actuals counted-not-scored, no-match -> nulls, timezone independence, evaluation summary). Total pure unit tests run: 103 (all except test_security.py).
NOT run: all routers/services/SQL and 4 new integration tests (test_forecast_api: availability/scope/staleness, actuals with gaps, hand-computed accuracy, training->promote->rollback->reject->status with permissions).
Decisions: unknown/empty states are HTTP 200 with an explicit `availability`; `/status` restricted to forecast:train because it exposes infrastructure; accuracy never reports metrics for unmatched forecasts (null, not 0).
Known gaps: no dashboard summary endpoint; no exports; accuracy recomputes actuals per request (cache/precompute if slow on real volumes); no pagination on actuals (<= 31 days) or accuracy groups.
Next: Phase 11 (React frontend). Needs the real API contract; since nothing has run against PostgreSQL yet, generate TypeScript types from the OpenAPI document once the backend boots on your machine.


### Phase 11 — Frontend: IN PROGRESS (see docs/frontend_implementation_plan.md)
Done: pure core verified (106 `node:test` tests, strict `tsc`): permissions/nav rules, dates, formatting, query strings, chart-series merge, entry-grid validation and bulk-item building, workflow hints from the generated backend contract, promotion-criteria and target-spec parsers, paging, API-error mapping, geo validation, reassignment preview, HTTP client with single-flight token refresh, typed endpoints, pagination helper. Generated contract `src/contract/generated.ts` from `backend/scripts/export_frontend_contract.py` (with `--check`).
Written but UNVERIFIED (never compiled/rendered; no npm registry in the sandbox): app shell + router, providers/auth, layout, UI primitives, shared form/table/feedback components, login/profile, forecast dashboard (chart, accuracy), master-data screens (Zones, PBS, Grids, Feeders, Assignments), component tests.
Entry grid (F4): pure grid model verified, page written (unverified). Entry review (F5): pure logic verified, screens written (unverified). Not started:, reports (F6), models/training/targets/status screens (F7-F10), map (F12), users/audit (blocked on backend B1/B2), E2E/CI (F14).

### Anomaly detection foundation (2026-11-03)
**Verified here (stand-in runner, not pytest):** `app/ml/anomaly.py` pure detector, 16 unit tests (spike, drop, flat run, no look-ahead, point excluded from its own baseline, missing hours never filled, input validation) and 5 static parity tests between the detector and migration 0012. Unit total 295 pass (274 before). 19 mutations run (look-ahead, self-in-baseline, floors, min_points, imputation, threshold boundaries, validation, migration/guard parity); every behaviour-changing one is caught; two (`sort_index`, duplicate check) are equivalent because pandas `asfreq` already does both. One design flaw was found by a test and fixed: a plain 168 h median/MAD missed a drop to zero (z about 5), so the rule now uses a same-hour-of-day baseline.
**Written, never run:** migration 0012 (table, checks, idempotency index, immutability trigger), ORM model `features/anomalies/models.py` (registered in `app/models.py`, so the existing ORM-vs-DB drift test covers it), `tests/integration/test_anomaly_db.py` (7 tests).
**Not built:** worker job, API endpoints, review workflow service, UI, threshold tuning on real data.

### F0 backend results from the user's machine (2026-11-03, Windows, Python 3.13.9, real pytest 9.2.0, real PostgreSQL)
**Reported by the user (pasted output, not re-run by the assistant):** `pytest tests/unit` 300 passed (this includes `test_security.py`, never run before); `pytest tests/integration` 126 passed, 7 failed. All 12 migrations applied and the 7 new `anomaly_detections` tests passed on real PostgreSQL. The 7 failures were fixed in the sandbox WITHOUT being re-run against PostgreSQL (to be confirmed by the user):
1. `auth.refresh_reuse_detected` was audited again every time a token of an already-dead family was replayed. Now audited only when the replay actually revoked live tokens (`_revoke_family` returns the count). Behaviour change: further replays of a dead family still get 401 but no extra audit row.
2. Entry responses echoed Python values (`"13"`) while the database stores `NUMERIC(12,3)` (`"13.000"`) because sessions use `expire_on_commit=False`. `create_entry`, `update_entry` and `transition` now `refresh` the row before auditing and returning, so the audit snapshot and the response show the stored values. Regression assertion added for create.
3-4. Test helper `principal()` created a second zone with the default code `Z1`; now unique per principal.
5. `test_today_is_excluded_from_completeness` signed the same user up twice; now once.
6. `test_a_super_admin_sees_everyone_and_can_filter` expected 7 users; `_world` creates 6 (the API was right).
7. `test_request_train_promote_schedule_forecast_monitor` read `run.id` after the expected `Conflict` rolled the session back and expired `run`; ids are captured first.
Also: `dayofweek` replaced by `day_of_week` (Pandas4Warning) in `ml/features.py`, `tests/unit/synth.py`, `test_ml_features.py`.
Still unreported: ruff, mypy, seed_demo, the frontend (`npm install/typecheck/lint/test`), the XGBoost path.

### Backend re-run on the user's machine (2026-11-03, second report)
`uv run pytest` with `TEST_DATABASE_URL` set: **439 passed, 3 failed** (all 133 integration tests ran this time, including the 7 `anomaly_detections` tests and all migrations). The first `uv run pytest` of the `f0fix` folder had skipped all 133 integration tests because the variable was not set, so that run proved nothing about the fixes.
Of the 7 earlier failures, 6 now pass. The 3 failures:
1. `test_full_workflow_permissions_and_revisions`: **real bug, fixed.** `transition()` modified the entry and then ran `set_config('app.change_reason', ...)`; SQLAlchemy autoflushes before any statement, so the UPDATE and its revision trigger ran first and **every transition revision was stored with `change_reason = NULL`**. It stayed hidden because this assertion was unreachable until the earlier ones were fixed. `_set_reason` now runs before the entry is touched; static guard `tests/unit/test_entry_reason_order.py` (fails if it moves back) plus the existing integration assertion.
2. `test_request_train_promote_schedule_forecast_monitor`: the training run ends FAILED instead of SUCCEEDED. First time real training code runs against PostgreSQL. **Cause unknown**; the test now prints the recorded `ml_training_runs.error`. Needs the user's re-run output.
3. `test_ml_artifacts.py::test_path_safety`: Windows refuses symlink creation without a privilege (WinError 1314). Test environment, not the product: the symlink assertion is split into its own test that skips when symlinks cannot be created.
Stand-in unit total here: 298 passed.

### Backend third report (2026-11-03): 443 passed, 1 failed, 1 skipped (user's machine, real PostgreSQL)
Confirmed on a real database: the entry change-reason fix (`test_entries_api` now fully passes, 9/9), the 7 `anomaly_detections` tests, all 12 migrations, and the earlier 6 fixes. `test_path_safety` symlink case now skips on Windows without the privilege.
Remaining failure was the training run, with the recorded error `InsufficientHistoryError: only 19% of hours are usable (< 50%)`. **Real product bug, fixed:** `evaluate_series` computed the usable fraction over the whole requested window (default 365 days) and only afterwards trimmed to the first..last observed hour, so hours before the PBS had any data counted as missing. 70 perfect days / 365 = 19%. With the 3-12 months of history the project expects, any PBS with under about six months of data could never train. It now measures missingness only between the first and last observed hour (gaps inside the history still count; a test with 70% missing inside a padded series still fails). `span_days` now reports the history span, not the window length. Regression tests: padding with 300 empty days before or after perfect data must give usable_fraction 1.0; mutation (old order) is caught. Stand-in unit total 300.
**Unknown:** this is the first time the e2e test gets past training, so its later steps (promote, scheduled forecast, monitoring) have never run against PostgreSQL and may reveal further failures.


### Anomaly flags: worker job and API (2026-11-04)
**Verified here (stand-in runner, not pytest):** pure scan module `app/ml/anomaly_scan.py` (13 tests; 7 mutations run, 6 caught, the survivor is equivalent because pandas rejects hour 24 itself); `scan_window`; wiring checks between `JobType`, migration 0013 and the handler table (6 tests, 3 mutations caught); rules (2 tests). The existing static route-security audit now sees the 3 new routes (76 total, was 73), with `reports:read` / `entries:approve`, and the one route taking a client `pbs_id` reaches a scope check. Unit total here: 321 passed.
**Written, never run:** migration 0013 (adds ANOMALY_SCAN to `ck_job_type`; downgrade deletes ANOMALY_SCAN job rows), `features/anomalies/{scan,rules,schemas,repository,service,router}.py`, scheduler/worker hooks, settings `ANOMALY_SCAN_INTERVAL_MINUTES` / `ANOMALY_SCAN_LOOKBACK_DAYS`, and 14 integration tests in `test_anomaly_scan.py` (8) and `test_anomalies_api.py` (6).
**Decision to confirm:** existing permissions are reused (see security.md).
**Not built:** frontend screen, notifications, threshold tuning.


### Fourth report (2026-11-04, user's machine, folder bpms-phase11-anomaly-job)
Frontend: typecheck, lint, test:core 251/251, test:ui 157/157 all pass (see the frontend plan).
Backend: `uv run pytest` 479 passed, 3 failed. All 6 anomaly API tests, all 7 `anomaly_detections` DB tests, the worker e2e (training now succeeds, promotion and scheduled forecast included) and 6 of the 8 anomaly scan tests passed on real PostgreSQL.
1. **Real bug (mine), fixed:** `queue.enqueue` indexes `MAX_ATTEMPTS[job_type]` and `ANOMALY_SCAN` had no entry, so the scheduler would have crashed on its first scan (2 integration tests, `KeyError`). My earlier wiring tests compared the enum, the migration and the handler table but not this table. Added the budget (3: scans are idempotent) and `test_every_job_type_has_an_attempt_budget`; mutation (entry removed) is caught.
2. `test_roundtrip_predictions_identical_and_permissions_restrictive` asserted POSIX modes 0600/0700, which Windows cannot provide (reported 0666). Split into a round-trip test (runs everywhere) and a permissions test that is skipped on Windows. **Deployment consequence, open:** on Windows the artifact directory must be restricted with ACLs; the application cannot do it with chmod (see security.md).
Correction: the anomaly API suite has 6 tests, not 7; scan suite 8; so 14 new integration tests, not 15.
Not re-run after these fixes: the 3 tests above.


### Fifth report (2026-11-04): backend fully green, then the Data flags screen
User's machine (Windows, Python 3.13.5): `uv run pytest` **482 passed, 2 skipped, 0 failed** (the 2 skips are the Windows-only symlink and file-mode tests); `uvicorn` starts and shuts down cleanly. This confirms on real PostgreSQL: migrations 0001-0013, the `ANOMALY_SCAN` job type with scheduler idempotency and queue claiming, the anomaly API (scope, 404 across PBS, review rules, audit), and the earlier fixes.
Next feature built: the frontend Data flags screen (see the frontend plan). No backend change.
Still not reported: `npm run build`, `check:bundle`, `check:contract`, `check:docs`, `npm audit`, `pip-audit`, ruff, mypy, the Playwright flows, and running the worker as a separate process against a live server.


### Sixth report (2026-11-05): quality gates
Backend (user's machine): `uv run pytest` **483 passed, 1 skipped**, 0 failed; uvicorn starts and reaches "Application startup complete".
Frontend: see the frontend plan: typecheck, test:core (266), test:ui (171 in 22 files), build, bundle (122.2 kB gzip of a 250 kB budget), contract and docs checks all pass; lint had 2 accessibility errors in my new dialog (fixed, not re-run); `npm audit` reports 16 findings, triaged in security.md (zod and react-router ship to users, the rest is dev tooling).
Still not reported: ruff, mypy, `pip-audit`, the Playwright flows, running the worker as its own process.


### Monitoring and notices (2026-11-05)
**Verified here (stand-in runner):** the `STALE_ANOMALY_SCANS` rule in `ml/health.py` (5 unit tests, 5 mutations caught: never-scheduled is not stale, warning not critical, never-succeeded flagged, exact boundary, zero threshold off); the Windows `permissions_warning` (2 tests, 3 mutations caught). Unit total here: 330.
**Written, never run:** the monitoring SQL (`last_anomaly_scan_success`, "scans seen"), the integration test of it (`test_pipeline_status_reports_the_last_scan_and_warns_only_when_scans_stall`), the "Last data-flag scan" card and 3 new Vitest tests on the status page.
**Open:** the dependency upgrades from the audit triage (zod 4, react-router 7); ruff, mypy, pip-audit; Playwright flows; the bring-up smoke test in deployment.md.

### 2026-11-07 - first `verify-all.ps1` report (user's machine), tooling cleanup

Reported by the user (Windows, Python 3.13.5, uv 0.13.7, integration tests RUN against `bpms_test`): `pytest` 490 passed / 2 skipped (Windows-only symlink and file-mode tests); `pip-audit` clean; ruff check 1297 findings (1209 E501), ruff format would change 174 of 230 files, mypy 68 errors in 30 files.

Changed here (pure unit suite 332/332 with the stand-in runner; **ruff and mypy NOT run here - unavailable**; integration suite NOT re-run):
- `app/ml/gate.py`: new `require_trainable()` (runs `assert_trainable`, returns the narrowed object); used by both worker handlers and `_approved_target`. Tests added, 3 mutations caught.
- mypy findings fixed by hand: `NotFound` guard in `update_assignment`; typed `request_training(date_from/date_to)`; `-> Any` on three report routes (stale `type: ignore` lines removed); `backoff_seconds` integer shift; `_jsonable` typed result; typed `one()` helper in `monitoring.py`; `CursorResult` cast for `rowcount`; typed `geo` dict in `pbs/service.py`; unused `type: ignore` removed from `config.py`.
- `pyproject.toml`: `E501` ignored (formatter owns line length); mypy `ignore_missing_imports` for pandas, sklearn, joblib, threadpoolctl, xgboost.
- NOT changed: the ~20 SQLAlchemy `Select[tuple[X]]` annotation errors. mypy output suggests SQLAlchemy 2.1 (variadic `Select[A, B]`) while `pyproject.toml` allows `>=2.0.30`; the correct annotation depends on the installed version (decision pending).
- Pending, user machine: `git init` + baseline commit, then `ruff check --fix`, `ruff format`, re-run `verify-all.ps1`.

### 2026-11-07 - backlog steps S1 and S2 (see `docs/backlog.md`)

**S1 (hygiene):** `app_env` removed from `Settings` (security finding 3) with a guard test; stale docs refreshed; `docs/backlog.md` created.

**S2 (retention):** new `MAINTENANCE` job type (migration **0014**), one job per UTC day. Purges expired refresh tokens (after a 30-day grace), finished jobs (30 days; failed 90), stale worker rows (7 days) and, only if `FORECAST_RETENTION_DAYS` > 0, old forecasts in committed batches. Never purged: audit log, entry revisions, model versions, training runs, anomaly flags, jobs referenced by a training run, unfinished jobs. Invalid retention settings stop the API at startup.
Verified here (stand-in runner, **not pytest**): 346 unit tests pass (13 new for the retention policy, key, wiring and migration text); 11 mutations of the new rules/wiring were each caught; contract and screen-doc checks up to date.
**NOT verified:** the purge SQL and the 11 new integration tests (`tests/integration/test_maintenance.py`) have never run against PostgreSQL; the migration has not been applied; the worker has not run as a process; ruff/mypy not run on the new files.

### 2026-11-07 - backlog step S3: forced password change and account lockout

**Forced change (B1):** migration **0015** adds `users.must_change_password` (+ lockout counters). Set when an administrator creates an account or resets a password; cleared when the person changes it. Enforced centrally: `get_current_principal` (used by every route and by `require_permission`) raises `403 password_change_required`; only `GET /auth/me` and `POST /auth/change-password` use the relaxed `get_current_principal_allowing_pending`, and `tests/unit/test_route_security.py` now fails if any other route does. The temporary password cannot be reused as the new one.
**Lockout (B2):** pure policy `app/core/account_lockout.py` (5 consecutive failures, then 60 s doubling to 900 s; failures older than 3600 s forgotten). Counters live on the user row, the row is locked (`SELECT ... FOR UPDATE`) while a login is evaluated, a locked account refuses even the correct password with the same public message, attempts while locked neither count nor extend the lock. Audited: `auth.account_locked`, `user.unlock`. Admin `POST /users/{id}/unlock`; reset-password also clears the lock.
**Frontend:** pure helpers (`mustChangePassword`, `forcedPasswordRedirect`, nav and path access) with node tests; `RequireAuth` redirect; profile banner; Users screen badges and Unlock; login-page hint.
Verified here: backend unit 367 pass (stand-in runner, not pytest); frontend core 275 pass, strict tsc clean, scratch name/unused check clean over all of `src`; 10 backend and 7 frontend mutations each caught; contract and screen-doc checks up to date.
**NOT verified:** migration 0015, the 12 new integration tests (`tests/integration/test_password_change_and_lockout.py`), the login/lock SQL path, all new Vitest tests (3 files touched/added), the real React type-check, ruff and mypy.

### 2026-11-07 - backlog step S4: least-privilege role, backup/restore, Docker, full stack

* **F1:** `backend/scripts/db_grants.py` holds the privilege matrix (`GRANTS`) for the runtime role `bpms_app`, generates `deploy/postgres/app_role_grants.sql` and offers `--apply`, `--verify`, `--check`. Audit and revision tables are SELECT/INSERT only (triggers write them as the caller, there is no SECURITY DEFINER), measurements and evidence tables are never deleted, no TRUNCATE/CREATE/ownership. Unit tests tie the matrix to every table in the migrations and every DELETE / row-lock / upsert in the code, so a new table or delete fails CI until classified.
* **F2:** `deploy/backup/*` (PowerShell and bash): verified custom-format dump, SHA-256, artifact archive, own-pattern-only retention; `restore-check` restores into a throwaway lowercase `*restore|check|scratch|test*` database and verifies migration version, the no-overlap exclusion constraint, triggers and extensions. Passwords are never parameters.
* **F3/F4:** `backend/Dockerfile`, `frontend/Dockerfile` (+ `nginx/`), `docker-compose.yml` with an opt-in `stack` profile: migrate (owner) -> grants -> api + worker (restricted role) -> web. Ports on 127.0.0.1, API artifact mount read-only, `TRUSTED_PROXIES` equals the compose subnet, CSP report-only.
Verified here (stand-in runner, not pytest): 404 backend unit tests pass; the compose file parses with js-yaml and its structure was checked; the bash scripts pass `bash -n` and their refusal paths ran for real; ~45 mutations of the privilege matrix, generator and ops files were each caught after I tightened four tests that first let a mutation through.
**NOT verified:** any SQL in `--apply/--verify`, the opt-in `test_least_privilege_role.py`, every Docker build and the whole stack, the PowerShell scripts (no PowerShell here), backup/restore against a real database, ruff/mypy on the new Python.
**Design fixes found while writing:** compose interpolates the whole file regardless of profile, so a `${VAR:?}` in stack-only services would have broken `docker compose up -d db` (replaced by `:-` plus enforcement in the settings validator and the grants tool); a PowerShell password-generator snippet could only produce 16 characters; two checks that were satisfied by comments rather than code were tightened.

### 2026-11-07 - backlog step S4b: orphaned model-file cleanup (F7)

`app/ml/artifact_cleanup.py` plans and performs the cleanup; `MAINTENANCE` runs it and records the counts in its audit entry. **Report-only by default** (`ORPHAN_ARTIFACT_DAYS=0`); when set it must be at least 7. Only `model_<32 hex>.joblib|json` (and `.tmp` leftovers) are ever considered; a file is kept if any model version of any status refers to it, if it is younger than the grace period, or if the database references no model file at all (refuses instead); symlinks are never followed, at most 50 files per run, files modified after planning are skipped, paths are re-validated, the artifact root is never removed.
Verified here by **actually running** the code on real temporary directories (stand-in runner, not pytest): 424 backend unit tests pass; 18 mutations of the cleanup rules and wiring were each caught after I fixed four weak tests (a vacuous name-check test, an unprotected root directory, an unpinned referenced-set argument, an equivalent-mutant pair simplified away).
**NOT verified:** the maintenance integration tests (`tests/integration/test_maintenance.py`, 5 new) against PostgreSQL; behaviour on Windows (the symlink tests skip where links are not permitted); ruff/mypy on the new files.
**Harness note (for whoever repeats the mutation method):** `.pyc` caching can serve a stale mutated/restored module when a single-character change keeps the file size and lands in the same second; run mutation checks with `python -B`, clear `__pycache__`, and keep batches under the 300 s command limit (one interrupted batch once left a file mutated; it was detected by comparing against the harness backup and restored).

### 2026-11-07 - backlog step S5 (part 1): prediction intervals (C1)

**Method and evidence (`backend/app/ml/intervals.py`, pure):** split-conformal absolute-residual half-widths per horizon from the rolling-origin out-of-fold errors; coverage is **measured forward in time** (each fold scored with widths calibrated only on strictly earlier folds), reported with Wilson 95% intervals, per horizon, per fold. **Publication rule:** >= 3 later test folds, >= 200 held-out points overall and >= 50 per product horizon (1 h, 24 h), measured coverage >= nominal - 5 points overall and per product horizon, >= 100 calibration errors per product horizon. The evaluation stores the report as `intervals` and `interval_coverage` now mirrors the measured figure (it used to be `None`).
**Wiring:** migration **0016** (`interval_level`, `ck_forecast_interval_valid` replaces `ck_forecast_no_intervals`; downgrade clears stored intervals first); setting `FORECAST_INTERVALS_ENABLED` (**false** by default); the forecast job writes bounds only if enabled AND the model's own evaluation passed the rule (`bounds_for_insert`); the API returns `interval_level`, `intervals_available` and an honest note; the accuracy view reports LIVE coverage of published bounds (`n_interval`, `interval_coverage`, `interval_small_sample`); the chart draws a band only for a complete, ordered pair from the server, the table shows "Not available" otherwise.
**Verified here by actually executing the code (stand-in runner, not pytest):** 471 backend unit tests pass (incl. a statistical check of the conformal guarantee averaged over 60 calibrations, a no-leakage check, and the real evaluation end to end on synthetic series); frontend core 283/283, strict `tsc` clean, scratch name check clean. About 45 mutations of the interval maths, gate, wiring, accuracy scoring and frontend helpers were each caught after I fixed the weak tests they exposed.
**Honest results on synthetic data only:** an 8-fold evaluation measured 80.2% forward coverage (95% CI 78.5% to 81.8%) for the 80% level, with per-fold coverage ranging 68% to 92%. That demonstrates the mechanics; it says nothing about real data.
**Design correction found by running the real output:** the first rule let a 2-fold evaluation publish on a single test week; it now requires at least 3 later folds.
**NOT verified:** migration 0016 and the new integration tests (`tests/integration/test_forecast_intervals.py`, plus the updated constraint assertion in `test_registry.py`) against PostgreSQL; the forecast job's insert with the new columns (covered by the existing worker end-to-end test once you run it); the new Vitest cases and the Recharts band rendering in a browser; ruff/mypy. **Not done:** C2 (data-entry latency in the forecast origin).

### 2026-11-07 - backlog step S5 (part 2): data-entry latency (C2)

You did not choose between the two options offered, so I implemented the simpler one: a **configured** latency (`FORECAST_DATA_LATENCY_HOURS`, 0 to 48, **default 0 = behaviour unchanged**). Measuring it per PBS from submission timestamps stays open as backlog C9.
**Semantics (information time):** with latency L the newest known value at the forecast moment t is the one at t - L. Lag, rolling and completeness features are computed as of t - L; the seasonal "same hour yesterday" reference is NaN when it would be later than the cutoff (horizon + L > 24); the weekly reference is always known; the effective lead time is horizon + L. Evaluation purges the newest L hours of training labels at every fold. Forecasting treats the forecast moment as the newest entered hour + L, builds features on the series padded with NaN (never invented values), and judges staleness from that moment (the expected delay is not "stale" or "missing"). The latency a model was trained with is stored in its `feature_spec` and reused by the forecast job (older models without the key behave as 0).
**Verified here by executing the code (stand-in runner, not pytest):** 515 backend unit tests pass (45 new). The key guard is a **perturbation test**: for six latencies, rewriting every value after the information cutoff leaves every feature at the forecast moment unchanged, with a companion test proving the check is not vacuous. About 35 mutations (shift, off-by-one on the seasonal reference, an "always known" leak, validation bounds, label purge, origin, staleness, wiring, defaults) were each caught; four initially survived and exposed missing tests (including one that now spies on the exact rows handed to the model).
**Existing behaviour at L = 0 is unchanged:** all 471 earlier unit tests still pass unmodified.
**NOT verified:** a worker end-to-end run with a non-zero latency against PostgreSQL (the existing end-to-end test covers L = 0 once you run it); behaviour on real data; ruff/mypy on the changed files. **Not done:** surfacing the latency in the API/UI (it appears in the model's evaluation limitations, which the Models page already lists).

### 2026-11-07 - backlog step S6: test scaffolding and the five-states audit (A1, A2, A3)

Nothing in this step could be executed against its real tooling (no network, no browser), so the value delivered **and verified here** is the static audit and what it found:
`frontend/src/lib/stateAudit.test.ts` reads the source and fails if a `useQuery` result in a feature file is neither rendered through `QueryState` nor has its failure handled, or if `QueryState` loses one of its five states. It found two **real** gaps that the plan's own rule forbids and that no earlier test caught: the reassign dialog silently showed nothing when the feeder's current assignments failed to load, and the data-quality explorer showed empty selectors with no message when the target-definition list failed. Both now show an error notice, with component tests written (unrun). Mutations that reintroduce either bug, or degrade `QueryState`, are each caught by the audit.
Written but **never run**: vitest-axe accessibility tests on six screens, the v8 coverage setup, a Playwright scaffold with four specs (including axe in a real browser, which also checks colour contrast, and a flow that proves the forced-password-change rule from S3 end to end), `typecheck:e2e`, CI steps. `package.json` gained four dev dependencies, so **the lockfile must be regenerated (`npm install`) and committed before `npm ci` works again**.
Not done: G2 (dashboard overview endpoint), the six larger E2E business flows, the manual keyboard/screen-reader and responsive walkthroughs (A4).

### 2026-11-07 - developing the not-yet-built features, step 1: model drift detection (C7, part 1)

**What:** `backend/app/ml/drift.py` (pure) compares a live window with the model's own training-time evaluation and the accuracy endpoint now returns advisory `drift` findings; the accuracy panel shows them. Error is compared with the **per-week training WAPE range** (flag only above the worst training week plus a margin, because week-to-week variation is large), bias with the pooled training bias, interval coverage with the nominal level. With too little live data (default 168 scored forecasts) or too few training weeks it says so and judges nothing. Findings never change a model's status, block a forecast or trigger retraining; thresholds are configurable monitoring defaults (`DRIFT_*`), not business acceptance criteria. Frontend: only severity "warning" can raise an alert; any other or unknown severity is a quiet note.
**Verified here by executing the code (stand-in runner, not pytest):** 543 backend unit tests pass (28 new in `test_drift.py`); frontend core 297/297 (5 new), strict `tsc` clean, no true syntax errors in the edited panel. 25 mutations were each caught (13 on the drift rules, 6 on settings/service/schema wiring, 6 on the frontend helper). **A real bug was found by the tests:** boundary comparisons were exposed to floating-point noise (`0.8 - 0.1 = 0.7000000000000001` made a coverage of exactly 70% look "below the limit"); all three boundaries are now float-safe with a regression test.
**NOT verified:** the accuracy endpoint's new query against PostgreSQL; the new Vitest cases (4 in `ForecastDashboardPage.test.tsx`) and the panel rendering in a browser; ruff/mypy. **Not built (rest of C7):** a scheduled drift check that raises an alert on the pipeline status page, and automatic retraining.


### 2026-11-25 - developing the not-yet-built features, step 2: scheduled drift check (C7-2, C7-3)

**Baseline:** `bpms-phase11-fix13.zip` (Step 1 only; the interrupted Step 2 work was NOT in the zip: no migration 0017, no drift job). No working repository existed besides the ZIP.
**What:** migration 0017 (`model_drift_checks`, `DRIFT_CHECK` job type, immutability trigger, downgrade refuses to drop evidence), `app/ml/drift_check.py` (pure), `features/forecasting/scoring.py` (scoring extracted from `get_accuracy`, used by both), `features/forecasting/drift_job.py` (handler), scheduler + worker wiring, settings `DRIFT_CHECK_INTERVAL_HOURS` / `DRIFT_CHECK_WINDOW_DAYS`, grants, ORM model, `drift` in the pipeline status plus alerts, Pipeline status card, frontend view model `lib/driftMonitoring.ts`. Docs updated; official demand definition recorded and the missing loss source documented (no loss column exists).
**Executed here (stand-in runner, NOT pytest; no PostgreSQL, no npm registry):** see the test table in the final report; pure drift-check rules, job wiring, migration text checks and the frontend view model.
**NOT verified:** migration 0017 and every SQL statement, the trigger, `tests/integration/test_drift_check.py` (written, never run), the refactored `get_accuracy` against PostgreSQL, the worker loop, the Vitest cases, the page in a browser, ruff, mypy, pytest. Automatic retraining (C7-4) is not built and not authorized.

### 2026-11-26 - first real verification run of fix14 (user's Windows machine; report `verify-report.txt`) and fixes (fix15)

**Reported by the user's run (Python 3.13.9, Node 26.13, PostgreSQL via `TEST_DATABASE_URL`, integration tests RAN):** backend pytest 9 failed / 775 passed / 21 skipped (skips: least-privilege role opt-in, POSIX modes); migrations 0001-0017 applied; frontend typecheck 1 error; lint clean; Vitest 2 failed / 208 passed (27 files); build blocked by the typecheck error; `check:contract` and `check:docs` pass; pip-audit and `npm audit` (prod, high) pass. Ruff: 110 findings; ruff format: 205 files differ (formatting policy never applied); mypy: 22 errors (mostly SQLAlchemy typing in older repositories).
**Step 2 specific findings:** (1) six drift integration tests failed because my tests used a fake `job_id` (FK to `background_jobs`): test bug, fixed with real job rows; (2) the same scenario scored 0 matched forecasts because entries created today are not "known" at a fake March 2026 cutoff (as-of rule): test clock bug, fixed by using the real clock; (3) one mypy error in `drift_check.py`, fixed. Migration 0017 itself applied cleanly and the table/trigger/constraint tests that ran passed; the six fixed tests have NOT been re-run.
**Older failures also fixed (not caused by Step 2):** maintenance scheduling test never committed its session (rolled back); the audit key `replaced_temporary_password` was redacted by the sanitizer (key renamed `was_temporary`); a users API test treated the `must_change_password` flag as a secret; two Vitest cases used `findByRole` for options listed in two selectors; `test-a11y.ts` typing of the axe matcher (was blocking `build`).
**Still open from that run:** ruff (110) and ruff format (205 files) need a policy decision before bulk changes; 20 remaining mypy errors (repositories' `Select` typing, `intervals.py:118`, `forecast_service.py:29,134`).

### 2026-11-26 - second real verification run (fix15) and fix16

**Reported by the user's run (PostgreSQL 18.1, integration tests ran):** backend pytest **802 passed, 2 failed, 1 skipped**; frontend typecheck, lint, Vitest (**210/210**, 27 files), build, bundle check (145.2 kB gzip of a 250 kB budget), contract and docs checks, pip-audit and `npm audit` (prod, high) all pass. Still failing: ruff check (110), ruff format (205 files), mypy (21).
**The 2 failures were again in my drift integration tests, not in the job:** (1) `model_version(evaluation={})` silently substituted a sample report (`evaluation or sample_report()`), so the "no training baseline" model had a baseline; the helper now only substitutes when `evaluation is None`; (2) the advisory-only snapshot counted the test's own DRIFT_CHECK job as a change; it now excludes DRIFT_CHECK rows and asserts exactly one. Also annotated `evaluations` in `forecast_service.py` (one mypy error). These changes have not been re-run on PostgreSQL.
**Not executed in this run:** `package-lock.json` was absent (so `npm install` resolved fresh versions); the least-privilege role tests are opt-in.

### 2026-11-26 - third real verification run (fix16) and fix17

**Reported:** backend pytest **803 passed, 1 failed, 1 skipped**, including all drift integration tests and the migration tests (PostgreSQL 18.1); frontend typecheck, lint, Vitest 210/210, build, bundle, contract/docs, audits all pass. Ruff (110), ruff format (205 files) and mypy (20) still fail; none are Step 2.
**The 1 failure** was `test_drift.py` reading the source text of `get_accuracy`: my fix16 type annotation changed `evaluations = ` and broke it. Fixed by typing `drift.assess_groups`/`assess_model` with `Mapping` (covariant) instead and restoring the original line. Not yet re-run on the user's machine.

### 2026-12-11 - role user manuals and Help (branch `feature/leftmenu`)

**What:** `GET /api/v1/help/manual` (no parameters; the caller's own manual chosen from the account's role in the database; sections filtered by the permissions held now; JSON, never HTML), seven manuals in `backend/app/features/help/manuals/`, the sidebar Help link and the `/help` viewer (contents, search within the received manual, links only to pages the user may open), `npm run check:manuals` (part of `check:docs`), a Help e2e spec, and a colour-contrast fix to the sidebar (section headings, avatar).
**Verified by the assistant:** backend full suite on `bpms_test` 1959 passed, 0 failed (final code; least-privilege module excluded as usual), ruff clean on the help feature; frontend typecheck, lint, test:core 411, test:ui 355, build, bundle 156.5 kB gzip, check:docs, check:contract; Playwright 16 passed against an isolated compose stack.
**Not verified:** the manuals' prose against a real user walk-through; REB-role behaviour may still change (commit "Users role not complete").

