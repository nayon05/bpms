# Development status (per requirement)

Legend: WRITTEN = code exists, only pure logic run here | VERIFIED = user pasted passing output | NOT RUN.

## C10 - Official demand formula (system loss) - 2026-11-26
Approved formula: Demand = Local Generation + Received from Grid + Load Shed + Loss.
Decisions taken (conservative; confirm or change): loss recorded per feeder-hour and summed to PBS-hour via the existing SUM feeder
aggregation; `demand_mw` stays an operator-entered raw column (nothing is derived or made read-only); historical rows keep loss NULL
(unknown), new rows default to 0.

| Part | Status | Evidence |
|---|---|---|
| Migration 0018 (column, CHECK >= 0, default 0 for new rows only, trigger functions replaced, guarded downgrade) | WRITTEN | text asserted by 10 unit tests; mutants (UPDATE of history, loss alone submittable, loss missing from MEASURE_COLUMNS) all killed; SQL NOT RUN on PostgreSQL |
| ORM, schemas (create/update/bulk/correct/revisions), workflow (loss alone is not an entered value), create default 0 | WRITTEN | compiles; schemas/service need pydantic, NOT RUN here |
| Target vocabulary + as-of extract include `loss_mw`; official spec = 4-term LINEAR, missing loss gives an unusable hour | WRITTEN | unit tests pass (stand-in runner) |
| Integration tests `tests/integration/test_loss_mw.py` (6) | WRITTEN, NOT RUN | needs TEST_DATABASE_URL |
| Reports (hourly/daily columns), anomaly scan measure, seed_demo | NOT DONE | anomaly CHECK constraint would need its own migration |
| Frontend: types, entry grid, review/revisions, CSV import/export, target builder, dashboard | NOT DONE | regenerate contract after backend run |
| Official target definition row (new version, approver) | NOT DONE | needs the business approver; no row is created by code |

Stand-in unit run (not pytest): 583 passed, 0 failed, 1 skipped; test_security.py not importable here.

## C10 - update 2 (reports + frontend), 2026-11-26
| Part | Status | Evidence |
|---|---|---|
| Reports: `loss_mw` (hourly), `loss_avg_mw`/`loss_peak_mw` (daily), `null_loss` in data quality; NULL stays NULL (never 0) | WRITTEN | compiles; SQL NOT RUN; integration report tests not extended yet |
| Frontend types, grid cells, review table, revision timeline, correction dialog, CSV import (columns `loss_mw`, aliases `loss`, `system_loss`), report columns/CSV, target-builder vocabulary | WRITTEN | node:test 306/306 (was 305; +1 new); component tests (Vitest) NOT RUN; typecheck NOT RUN (no @types/node here) |
| Rule mirrored in UI: loss alone does not count as an entered value (`MEASUREMENT_FIELDS`) | VERIFIED (pure) | new test + mutant killed |
| Anomaly scan, seed_demo, official target row | NOT DONE | see update 1 |
Existing CSV import templates now include a `loss_mw` column; files without it still import (blank = unchanged).

## Verification run 2026-11-26 15:50 (user, Windows, PostgreSQL 18.1, Python 3.13.9, Node 26.13) on fix18
| Step | Result |
|---|---|
| backend pytest (integration RUN) | **PASSED: 821 passed, 1 skipped** - includes migration 0018 and the 6 `test_loss_mw.py` tests |
| backend pip-audit, contract check, frontend lint, check:contract, check:docs, npm audit (prod, high) | PASSED |
| backend ruff check (111), ruff format (208 files), mypy (20) | FAILED (pre-existing; mypy cause: installed SQLAlchemy types `select(X)` as `Select[X]`) |
| frontend typecheck / build / bundle | FAILED: 1 stale fixture (ReportsPage.test.tsx lacked `loss_avg_mw/loss_peak_mw`) - caused by C10 |
| frontend Vitest | 207/210: 3 failures, all EntryGridPage option counts (the new "System loss" measure) - caused by C10 |
Fixes in fix19 (WRITTEN, not yet re-run by the user): both test fixtures/counts corrected (+assertion that loss is offered);
mypy: `Select[tuple[X]]` -> `Select[Any]` in 8 repositories, `notes_for(level: float | None)`, None-safe rounding in intervals.py.
Ruff/format: run `uv run ruff check . --fix` then `uv run ruff format .` and review the diff (78 fixable); the remaining ~30 need manual edits.


## Verification run 2026-11-26 16:03 (user) on fix19
backend pytest 821 passed / 1 skipped; frontend typecheck, lint, Vitest 210/210, build, bundle (145.2 kB), contract and docs checks, npm audit: all PASSED. Still failing: ruff check (111), ruff format (208 files), mypy (1 error: audit/repository.py:28, `Select[AuditLog, str]` vs `Select[Any]`; user will fix later).

## D4 - anomalies:review - WRITTEN
Migration 0019; `Perm.ANOMALIES_REVIEW` (SUPER_ADMIN, PBS_ADMIN); router and service require it; frontend `canReviewAnomaly` uses it; contract and screen-permissions doc regenerated.
Evidence here: stand-in unit run 588 passed; node:test 307 passed; mutants killed (router back to entries:approve, frontend back to ENTRIES_APPROVE). Integration tests (custom roles: reviewer-without-approve can review, approver-without-review gets 403, default roles unchanged) NOT RUN.

## G2 - dashboard overview - WRITTEN
`GET /forecasting/pbs/{id}/overview`; services split into scope-free bodies so one scope check serves all sections; section failures reported in `errors`. Frontend: one query, three `select` observers; invalidation keys updated. Integration test checks parity with the three endpoints, scope (404 across PBS, 401), validation. Vitest dashboard tests adapted (+2). NOT RUN: integration test, Vitest, typecheck.


## Phase 5 (2026-11-27) - all WRITTEN, none verified by a real run
Scope approved by the owner: B7, C8, G1 (minimal dependencies), G3, F8. B9 explicitly NOT approved and untouched (one role per user).

| Item | What was added | Migration | Tests written | Run here | NOT run (needs your machine) |
|---|---|---|---|---|---|
| B7 | `auth/sessions.py`, 4 routes, `SessionsCard` on Profile, `lib/sessions.ts` | none | integration 6; node 3; Vitest 6 | node:test, route audit | integration, Vitest, typecheck |
| C8 | revision log + `ml/assignment_history.py`; `extract_coverage` reads it; dataset meta `assignment_history_exact`; DB-grants matrix + SQL regenerated | 0020 | unit 8 + 2; integration 4 (+1 rewritten) | unit (mutants killed) | migration SQL, integration |
| G1 | `reports/export.py`, `GET /reports/export`, `http.download`, `FileExportButtons` | none | unit 7 (real openpyxl/reportlab, mutants killed); integration 5; node 4; Vitest 2 | unit, node | integration, Vitest, typecheck |
| G3 | `shared/near.py`, `shared/spatial.py`, `near_*` params on `/pbs` and `/grids` | none | unit 2; integration 5 | unit | PostGIS integration |
| F8 | `core/metrics.py`, `features/metrics`, `METRICS_TOKEN`, HTTP middleware | none | unit 7 + config 1; integration 4 | unit | integration |

Known limitations: G3 has no screen yet (the map still filters client-side; the API is ready); F8 HTTP series are per process; G1 caps at 20,000 rows and exports the entity report only (completeness / missing-data / data-quality stay CSV) (superseded 2026-12-12 by REP-2 R-4: every report downloads as Excel, PDF or CSV, limits 20,000 / 5,000 / 200,000); C8 cannot reconstruct history before migration 0020; B7 shows no admin view of other users' sessions.

## Task 0 / Task 0A - Operational Time and TOU architecture - SPECIFICATION COMPLETE (documentation only)
Baseline: `bpms-phase11-fix21.zip` (the first Task 0 report was also against Fix21; it was never a Fix20 report). Alembic head verified 0020; the tree is not a git repository. Task 0A (2026-11-28) re-verified the first report against Fix21 source (matrix in `docs/operational-time-tou-architecture.md` §2), corrected three points (ML lag list; anomaly rows are label timestamps; unsupported 3-character late-reason minimum removed) and added two (no monthly report exists; existing `*_peak_mw` is not an approved peak-demand definition).
Documentation only: no application code, model, migration, API, frontend, permission or data was changed; nothing was run against PostgreSQL; no tests were run. **Operational-time and TOU functionality is NOT implemented.**
Approved: profile Asia/Dhaka / 00:00 / 60 min / HOUR_BEGINNING / grace 15 min / ALLOW_REASON / PBS-level; TOU categories PEAK, OFF_PEAK, SUPER_OFF_PEAK, weekends = weekday bands, holiday = configurable override with normal-schedule fallback, boundary-crossing periods split into segments, no energy allocation. U-3 APPROVED-RESOLVED (available at `>= period_end_at`; late only when `> period_end_at + 15 min`; reason mandatory when late). U-2 APPROVED. U-1 PARTIALLY INVESTIGATED (one DRAFT target, NULL convention; history unvalidated).
Open: U-4, U-5, U-6, U-7, U-8, U-9, U-10, U-12, U-13, U-14 (none blocks Task 1).
Next authorized task: none until the owner authorizes **Task 1 - Pure Operational-Time Domain Engine** (then Task 2 pure TOU engine; Tasks 3-10 per the architecture §11).

## Task 1 - Pure Operational-Time Domain Engine - IMPLEMENTED; VERIFICATION PARTIAL (2026-11-28)
Baseline fix21 + Task 0A documents. New files: `backend/app/shared/operational_time.py` (engine, stdlib only), `backend/tests/unit/test_operational_time.py` (58 cases). Documentation updated: this file, `CLAUDE.md` section 14, architecture section 4.1/11, API-contract error mapping, test-plan section 8. No SQLAlchemy model, migration, API, schema, permission, frontend, reporting, ML, TOU, existing workflow or data was changed; the engine is not called by any existing code.
Supported profile only: Asia/Dhaka, 00:00, 60 min, HOUR_BEGINNING, grace 15 min, ALLOW_REASON, half-open periods. U-3 implemented exactly (available at `>= period_end_at`; late only `> period_end_at + 15 min`; reason mandatory when late; existing reason rule, <= 500 chars, no minimum).
Verification actually run (Linux sandbox, Python 3.12.3, no pytest/ruff/mypy/pydantic/pwsh/network): `python3 /tmp/standin/runner.py tests.unit.test_operational_time` -> 58 passed, 0 failed; 29/29 mutants killed; the other 45 unit modules run through the same stand-in give identical results on the pristine fix21 tree and on this tree (six modules have failures there that are stand-in limitations - missing `tmp_path`/`monkeypatch`, and several modules need pydantic/pytest features - not regressions). NOT run: real pytest, `ruff check`, `ruff format --check`, `mypy app`, `verify-all.ps1`, integration tests. Run on the project machine: `cd backend; uv run pytest tests/unit/test_operational_time.py -q`, then `.\verify-all.ps1`.
Next: Task 2 (pure TOU classification engine) after review of this task. Open decisions unchanged (U-4..U-10, U-12..U-14; none blocks Task 2 if U-4 is passed as an explicit input).

## Task 2 - Pure TOU Classification Engine - IMPLEMENTED; VERIFICATION PARTIAL (2026-11-28)
Started on the instruction "continue next" after Task 1; scope taken from Task 0A brief section 14.2 and architecture section 7 (no separate Task 2 prompt was supplied). New files: `backend/app/shared/tou.py` (engine), `backend/tests/unit/test_tou.py` (38 cases). Edited: `backend/app/shared/operational_time.py` (two small public wrappers, `require_aware` and `local_day_start_utc`, no behaviour change), docs (architecture section 7 and task table, test plan section 9, this file, `CLAUDE.md`). No SQLAlchemy model, migration, API, schema, permission, frontend, reporting, ML, existing workflow or data was changed; nothing calls the engine.
Behaviour: configurable bands only (no default ranges), NORMAL/HOLIDAY day types, weekends = NORMAL, holiday override with `NORMAL_FALLBACK` provenance, midnight-crossing bands, half-open segment splitting, MIXED/UNCLASSIFIED, no allocation of any value. U-4 stays OPEN (required `holiday_basis` parameter, only MINUTE_DATE implemented provisionally).
Verification run (stand-in runner, Python 3.12.3): `tests.unit.test_tou` 38 passed / 0 failed; `tests.unit.test_operational_time` 58 passed / 0 failed; mutation 33 TOU mutants (1 equivalent survivor documented) and 29/29 Task 1 mutants; route-security, entry-reason-order and app-env guard tests pass. NOT run: real pytest, `ruff check`, `ruff format --check`, `mypy app`, `verify-all.ps1`, integration tests. Run on the project machine: `cd backend; uv run pytest tests/unit/test_operational_time.py tests/unit/test_tou.py -q`, then `.\verify-all.ps1`.
Next: Task 3 (operational schedule data model + migrations 0021/0022) needs a real PostgreSQL to be completed; U-1 gates only the later backfill. Decide U-4 before any production use of holiday classification.

## Task 3 - Operational Schedule Data Model and migrations 0021/0022 - WRITTEN; NOT EXECUTED (2026-11-28)
Started on the instruction "continue next"; scope from the Task 0A sequence and `docs/operational-time-tou-data-model.md`. **Outcome: PARTIAL.** The sandbox had no PostgreSQL, SQLAlchemy or psycopg, so the migrations and the ORM were never run or imported; nothing here may be called verified until the commands below pass on a real PostGIS database.
New: `migrations/versions/0021_operational_schedules.py`, `0022_entry_period_columns.py`, `app/features/operational_schedules/{__init__,models}.py`, `tests/unit/test_operational_schedule_migrations.py` (16 cases), `tests/integration/test_operational_schedule_schema.py` (15 tests, NOT RUN). Edited: `app/models.py` (registers the 3 models), `app/features/data_entry/models.py` (nine new nullable/defaulted columns on `HourlyPowerEntry`), `scripts/db_grants.py` (SELECT-only grants for the three tables) and the regenerated `deploy/postgres/app_role_grants.sql`, plus docs (`database-schema.md`, data-model section 7, test-plan section 10, architecture task table, `CLAUDE.md`). Alembic head is now **0022**. No existing constraint, trigger, index, row, API, service, report, ML or frontend code was changed; the legacy key and `uq_entry_assignment_date_hour` remain. Nothing in the application reads or writes the new objects (a unit test guards this).
Behaviour of the schema: only the approved initial profile is accepted by the database; versions are immutable; PBS schedule assignments cannot overlap; period columns are NULL for every existing row and, when set, must equal the legacy hour (Asia/Dhaka) - see `database-schema.md`. Differences from the Task 0A proposal (no instant columns, no backdating or abutment trigger, revision-table columns deferred to Task 6, CHECKs instead of a derive trigger) are in data-model section 7.
Side effects to know: entry audit snapshots now carry nine extra keys; after migrating, re-apply the runtime-role grants (`python -m scripts.db_grants --apply`, `--verify`).
Verification run (stand-in runner): unit tests 16/16, grants tests 19/19, 32/32 static mutants killed, all 54 unit modules identical to the pristine Fix21 tree except the three new ones. NOT run: any SQL, `alembic upgrade/downgrade`, the 15 integration tests, `test_orm_matches_database_columns`, real pytest, ruff, mypy, `verify-all.ps1`.
Run on the project machine (throwaway PostGIS database!): `cd backend; uv run alembic upgrade head; uv run alembic downgrade 0020; uv run alembic upgrade head`, then `$env:TEST_DATABASE_URL=...; uv run pytest tests/integration/test_operational_schedule_schema.py tests/integration/test_migrations.py tests/integration/test_entries_api.py -q`, `uv run pytest tests/unit -q`, `.\verify-all.ps1`, and try 0022 on a COPY of production data. Send me the output of any failure; the first real run is likely to need SQL fixes.
Next: Task 4 (TOU data model, migration 0023) is also database work and would be equally unverified; recommend verifying Task 3 on PostgreSQL first. U-1 still gates only the backfill (Task 9).

## Task 4 - TOU Data Model, migration 0023 - WRITTEN; NOT EXECUTED (2026-11-28)
Started on "continue" after Task 3 although Task 3 was still unverified (I had recommended verifying it first); the same caveat now applies twice: **no SQL in 0021, 0022 or 0023 has ever run.** Outcome: **PARTIAL.**
New: `migrations/versions/0023_tou_schedules.py`, `app/features/tou_schedules/{__init__,models}.py`, `tests/unit/test_tou_schedule_migration.py` (18 cases), `tests/integration/test_tou_schema.py` (13 tests, NOT RUN). Edited: `app/models.py`, `scripts/db_grants.py` + regenerated `deploy/postgres/app_role_grants.sql` (SELECT-only on five tables), `tests/unit/test_operational_schedule_migrations.py` (head assertion made future-proof, ORM allow-list), docs (`database-schema.md`, data-model section 8, test-plan section 11, architecture task table, `CLAUDE.md`). Alembic head is now **0023**. No existing table, API, service, report, ML or frontend code changed; nothing uses the new tables (unit test guard).
Behaviour: five tables; versions DRAFT->ACTIVE->RETIRED with activation refused unless the day is covered exactly once; bands editable only in DRAFT; append-only holiday calendar; assignments only to ACTIVE versions; no default band ranges seeded.
Verification run (stand-in runner): TOU migration tests 18/18 including the SQL-formula-vs-engine property test; grants 19/19; Task 3 migration tests 16/16; 41/41 mutants killed. NOT run: any SQL, `alembic`, the 13 + 15 integration tests, ORM parity test, real pytest, ruff, mypy, `verify-all.ps1`.
Run on the project machine (throwaway PostGIS DB): `cd backend; uv run alembic upgrade head; uv run alembic downgrade 0020; uv run alembic upgrade head`, then `$env:TEST_DATABASE_URL=...; uv run pytest tests/integration/test_operational_schedule_schema.py tests/integration/test_tou_schema.py tests/integration/test_migrations.py -q`, `uv run pytest tests/unit -q`, `uv run python -m scripts.db_grants --apply` then `--verify`, `.\verify-all.ps1`. Send me every failure: expect SQL fixes.
Next: Task 5 (admin APIs, `schedules:*` permissions in migration 0024, audit) needs a running database to be meaningful. Recommend stopping new work until 0021-0023 pass on PostgreSQL. Open: U-4, U-9 (holiday calendar ownership, provisional here), U-7, U-10.

## Owner verification run, 2026-11-29 (project root `bpms-phase11-fix21-task4`) - results and repairs
Environment: Windows, Python 3.13.5, uv 0.13.7, Node 22.23.4, PostgreSQL **18.0** (compose/docs target 16; not tried), `package-lock.json` still absent (`uv sync` resolved unpinned versions: SQLAlchemy 2.1.9, psycopg 3.3.9, FastAPI 0.165.0, pandas 3.1.1, pytest 9.2.0, ...). Steps: PASS uv sync, pip-audit (no vulnerabilities), contract check, npm install, lint, frontend tests (220), check:contract, check:docs, npm audit (prod, high). FAIL: backend pytest (10 failed, 1002 passed, 26 skipped), ruff check (120), ruff format (243 files), mypy (9), frontend typecheck/build/check:bundle (one error).
**Tasks 1-4 status after real execution:** the pure engines' unit tests pass under real pytest; migrations 0021-0023 applied and the up/down/up and ORM-parity tests passed; 22 of 25 new integration tests passed; the other 3 were wrong test expectations (fixed). The schema work is therefore executed-and-mostly-verified on PostgreSQL 18.0, no longer "never executed"; still unverified: PostgreSQL 16, a trial of 0022 on a copy of production data, the 3 corrected tests, and the repairs below.
**Repairs made after this run (nothing re-run yet):** 3 of my tests; Fix21 test defects in `test_metrics_endpoint` (override on the wrong app instance), `test_sessions_api` (reused a rotated token), `test_dataset_extraction` (txn-start `created_at` in `Seed.assignment`, swallowed savepoint error); Fix21 frontend import of `ForecastOverview` in `src/api/endpoints.ts`. No production Python code was changed. Details and reasoning: test plan section 12.
**Next verification (owner):** `cd backend; uv run pytest tests/integration/test_operational_schedule_schema.py tests/integration/test_tou_schema.py tests/integration/test_metrics_endpoint.py tests/integration/test_sessions_api.py tests/integration/test_dataset_extraction.py -q`, then the full suite; `cd frontend; npm run typecheck; npm run build; npm run check:bundle`; and `uv run ruff check app/shared/operational_time.py app/shared/tou.py app/features/operational_schedules app/features/tou_schedules tests/unit/test_operational_time.py tests/unit/test_tou.py tests/unit/test_operational_schedule_migrations.py tests/unit/test_tou_schedule_migration.py tests/integration/test_operational_schedule_schema.py tests/integration/test_tou_schema.py migrations/versions/0021_operational_schedules.py migrations/versions/0022_entry_period_columns.py migrations/versions/0023_tou_schedules.py` (send the output). Task 5 stays unstarted until these pass.

## Task 5 - Schedule and TOU administration API, permissions, audit - WRITTEN; NOT EXECUTED (2026-11-29)
Started on "I shall test later, now start Task 5". **Outcome: PARTIAL.** Everything that could be run without FastAPI/SQLAlchemy/PostgreSQL ran (pure rules, static wiring, the existing guard suites, mutation tests); the API, services, repository and schemas were only compiled.
New: `migrations/versions/0024_schedule_permissions.py`; `backend/app/features/schedules/` (`rules.py` pure, `schemas.py`, `repository.py`, `service.py`, `service_tou.py`, `router.py`, `router_tou.py`); `tests/unit/test_schedule_rules.py` (35), `tests/unit/test_schedule_admin_wiring.py` (12), `tests/integration/test_schedules_api.py` (14, NOT RUN). Edited: `app/core/permissions.py` (+`SCHEDULES_READ`, `SCHEDULES_MANAGE`), `app/dependencies.py` (aliases), `app/main.py` (2 routers), `app/core/db_errors.py` (new constraint messages; PBS-specific overlap wording), `scripts/db_grants.py` + regenerated `deploy/postgres/app_role_grants.sql`, regenerated `frontend/src/contract/generated.ts` and `docs/screen-permissions.md`, the pinned-permission tests (`test_permissions`, `test_route_security`) and the Task 3/4 guard tests, docs (api-contract section 7, data-model section 9, test-plan section 13, architecture table, `CLAUDE.md`). Alembic head is **0024**. No entry, report, ML or frontend screen code changed; nothing uses the new schedule data yet (entry enforcement is Task 6).
Delivered: 25 routes under `/api/v1` (operational schedules, versions, PBS assignments with change/assign-missing/delete; TOU schedules, versions, bands, validate/activate/retire; holiday calendar; PBS TOU assignments). SUPER_ADMIN only: read = `schedules:read`; every other verb = `schedules:manage` AND the SUPER_ADMIN role (a custom role holding the permission is refused); every change audited in the same transaction.
**Open decision U-15 (new, blocks rollout):** the approved rule says a new assignment must start AFTER today (first-assignment exception only for PBS without entries). A PBS that already has entries therefore cannot be given a schedule effective today, so right after deployment existing PBS cannot start under a schedule until tomorrow. This is implemented as approved (no invented exception); the owner must decide whether the first assignment of an existing PBS may start today.
Verification run (stand-in runner): see test plan section 13. NOT run: any API code, the 14 integration tests, real pytest, ruff, mypy, `verify-all.ps1`. Owner steps (throwaway PostGIS DB): `cd backend; uv run alembic upgrade head` (applies 0024); `uv run python -m scripts.db_grants --apply` then `--verify`; `$env:TEST_DATABASE_URL=...; uv run pytest tests/integration/test_schedules_api.py -q` then the full suite; `uv run ruff check app/features/schedules app/core app/main.py`; `uv run mypy app`; `cd ../frontend; npm run check:contract; npm run check:docs`. Send me every failure: the first real run of ~1,500 lines of unexecuted API code will find defects.
Next: Task 6 (entry availability and late-entry enforcement) depends on a verified Task 5 and on U-15. Do not start it before the owner's run.

## Task 6 - Entry availability and late-entry enforcement, migration 0025 - WRITTEN; NOT EXECUTED (2026-12-02)
Preceded by the owner's verification of Tasks 3-5: 1095 passed, 1 failed (metrics route label), repaired by `route_template()` and confirmed by the owner (13 passed). U-15 was accepted; read as "keep the rule as implemented" (no first-assignment-today exception).
Outcome: **PARTIAL** (code, static and pure tests, mutation tests done; nothing database- or FastAPI-dependent executed here). Delivered: server-clock availability and strict-deadline lateness on create, DRAFT update and bulk (CSV import goes through bulk); late reason on entry and revision; fail-closed missing schedule; `GET /operational-time/effective`; migration 0025; guards for the autoflush ordering and the single clock. See api-contract section 8, data-model section 10, test-plan section 14.
Known follow-ups: Task 7 (frontend: late-reason UX, grid from the effective schedule, period_start_at input); the demo seed inserts legacy rows and assigns no schedule, so demo entries cannot be edited until a schedule is assigned (Task 7/10); input by `period_start_at`; Task 9 backfill. Open: U-4, U-5, U-6, U-7, U-8, U-9, U-10, U-12, U-13, U-14.
Next: owner runs the steps in test-plan section 14; then Task 7 (frontend) only after those pass.

## Task 7 - Frontend integration - PARTIAL (2026-12-03)
Delivered: schedule-driven entry grid with late-reason UX, import late reason, history late markers, Operational schedules admin page, nav/route/permission doc regeneration (`screen-permissions.md` regenerated, `check:docs` and `check:contract` up to date). Verified here: 323 node tests, strict core typecheck. NOT verified: React compile/lint, Vitest (components), build, bundle budget. Deferred to a follow-up: TOU administration screens. Owner steps: `npm run typecheck; npm run lint; npm test; npm run build; npm run check:bundle`, after the Task 6 backend steps pass.

## Phase A (decision baseline: A0-A3) - WRITTEN; NOT EXECUTED against PostgreSQL (2026-12-04)
Plan: BPMS-PLAN-002. Context: the owner's run of the task7 tree (1137 passed, 1 failed, 3 skipped; frontend 229 tests, typecheck, lint, build, bundle all pass) verified Tasks 6 and 7.
* **A0** the metrics test now checks `/pbs/999999`, not the bare number (a latency float contained `999999`).
* **A1 U-14** late reason 10 to 200 meaningful characters, new input only; `LateReasonInvalid` (`late_reason_invalid`); frontend minimum/maximum and hints; no DB change.
* **A2 U-15** `rules.check_tou_effective_from` for TOU only (first assignment may start today with entries); operational rule untouched; "first" = no TOU row of any kind.
* **A3 D-03** unconditional: setting `workflow_require_distinct_approver` removed (also from `/meta`, frontend types and policy); `SelfApprovalDenied`; corrected entries need an approver who is neither submitter nor latest corrector; refusals audited as `entry.approve_denied` (rollback, record, commit; a failing audit write never hides the denial). Target approval unchanged.
No migration. Verified here: stand-in unit runner (all Phase A unit tests; 822 passed, 1 pre-existing sandbox failure also present in the baseline), 323 node tests, strict core typecheck, contract and docs checks, mutation tests (A1 8 backend + 4 frontend, A2 5, A3 9 + 1 frontend; survivors closed). NOT run: pytest, the new and adapted integration tests, ruff, mypy, React compile/lint/Vitest, build.


## B1 (U-5, U-10) global versioned grace period - WRITTEN, NOT executed against PostgreSQL (2026-12-04)
Migration `0026_operational_grace_versions` (Alembic head 0026); `app/shared/grace.py` (pure); `features/schedules/{service_grace,router_grace}.py` (`/operational-grace`, SUPER_ADMIN, audited); entry write and effective endpoints resolve the grace per period end (`periods.profile_with_grace`); engine bounds 5 to 60; schedule versions keep the legacy 15 (admin rule + DB pin); grants and generated SQL updated; contract exports grace and late-reason limits (frontend now reads the late-reason limits from the contract); `GraceCard` on the schedules page. Verified here: stand-in unit suite (all 61 unit files pass except `test_c10_loss`, which fails identically on the task7 baseline because of sandbox limits), 332 node tests, strict core typecheck, contract/docs/grants checks, mutation tests. NOT run: pytest, `test_grace_api.py`, migration 0026, React compile/lint/Vitest/build, ruff, mypy.

## B5 (U-9) versioned holiday calendar - WRITTEN, NOT executed against PostgreSQL (2026-12-04)
Migration `0027_holiday_calendar_revisions` (Alembic head 0027): append-only revision log filled by a trigger; `app/shared/holiday_calendar.py` (pure replay as of a revision, retroactive rule); `GET /tou-holidays/revisions` and `/tou-holidays/calendar?revision=N`; a retroactive add needs a reason (`retroactive_reason_required`); grants regenerated. Verified here: stand-in unit suite (all 63 unit files pass except `test_c10_loss`, identical on the task7 baseline), 332 node tests, contract/docs/grants checks, mutation tests (one survivor closed by a stricter wiring test). NOT run: pytest, migration 0027, the 4 new integration tests, React checks (no frontend change in B5), ruff, mypy. Open business input: official holiday source and owner (U-9).

## B6 (U-4) per-minute holiday date - DONE for the pure engine; stand-in runner only (2026-12-04)
The engine already judged every minute by its own Asia/Dhaka date; B6 records that as the APPROVED rule (comments, error text, docs), keeps `holiday_basis=MINUTE_DATE` as the single explicit value, and adds `test_tou_midnight_holiday.py` (9 cases incl. a per-minute property test). No behaviour change, no migration, no frontend change. Delivered migration 0023 still says U-4 is open in its docstring (delivered migrations are not edited). Nothing calls the engine yet: wiring it into reports is Stage 2 (TOU reports) and must pin the holiday calendar revision (B5).

## B7 (U-12) TOU assignment history - WRITTEN, NOT executed against PostgreSQL (2026-12-04)
Migration `0028_tou_assignment_history` (Alembic head 0028): trigger-written append-only history of PBS TOU assignments; `app/shared/assignment_history.py` (pure as-known reconstruction); `GET /pbs-tou-assignments/history` and `/as-known`; reasons on create/assign-missing (optional) and DELETE (now required); grants regenerated. Verified here: stand-in unit suite, 332 node tests, contract and grants checks, mutation tests. NOT run: pytest, migration 0028, the 4 new integration tests, ruff, mypy. No frontend change (TOU admin screens are Stage 1). Operational-schedule assignments still have no history table.

## B8 (U-7) unscheduled-PBS visibility - WRITTEN, NOT executed against PostgreSQL or React (2026-12-04)
`app/shared/schedule_coverage.py` (pure), `GET /schedule-coverage` (read-only, schedules:read), `lib/coverage.ts`, a "PBS without a schedule" card on the schedules page (operational and TOU, with reason and dates). No migration; head stays 0028. TOU assignment screens (assign actions in the UI) are still Stage 1. Verified here: stand-in unit suite, 336 node tests, strict core typecheck, name/unused/syntax scan of the React code, mutation tests. NOT run: pytest, the 5 new integration tests, React compile/lint/Vitest (`CoverageCard.test.tsx`, updated `SchedulesPage.test.tsx`), build, ruff, mypy.

## Ubuntu/WSL2 verification script and manual (2026-12-04)
`verify-all.sh` (preflight, unit-only, smoke, advisory lint steps, redaction, database-name guard) and `docs/wsl2-ubuntu-setup-and-testing-manual.md` (setup, run, verify, 13 test groups with expected results, database checks, backup/restore check, troubleshooting). Checked here: `bash -n`, a harness run with stub `uv`/`npm` (report format, exit codes, password redaction, REFUSED on a non-test database, smoke start/stop with a stub server). NOT run: on a real Ubuntu/WSL2, apt/uv/node installation commands, PostgreSQL creation commands, the manual's test cases.

## Continuation Stage 1 - least-privilege role on PostgreSQL 16 - VERIFIED (2026-12-08, WSL2, PostgreSQL 16.16, by the assistant)
Root cause of the 20 fixture failures: `role_statement` always wrote `ALTER ROLE ... NOSUPERUSER ...`; on PostgreSQL 16 only a superuser
may name SUPERUSER, and `TEST_DB_ADMIN_URL` used the owner `bpms`. The same statement expanded the plaintext password server-side, so the
failure echoed it into the client error and the server log (security.md finding 9 update). Fixes: client-side SCRAM-SHA-256 verifier
(RFC 7677 vector test), ALTER names only wrong attributes, `--verify` also requires NOINHERIT, the test module refuses an admin URL that is
not the same throwaway database as `TEST_DATABASE_URL` and never re-sets an existing role's password. Evidence: least-privilege module
23 passed (20 original + 3 new); unit suite 915 passed; `g.verify()` = [] on bpms_test and bpms; owner (`bpms`) apply/verify and
owner ALTER ... PASSWORD on a probe role work; the bpms_app stored verifier is unchanged; 9/9 mutants killed. Details:
`docs/reports/stage1-least-privilege.md`. Still open: rotation of the exposed password and removal of the 3 old log lines (owner).

## Continuation Stage 2 - integration failures on PostgreSQL 16 - VERIFIED (2026-12-09, WSL2, PostgreSQL 16.16, by the assistant)
Five failures, three causes. (1) Two FK tests expected PostgreSQL 18 wording ("RESTRICT"); they now assert the constraint name and read
`confdeltype = 'r'` from `pg_constraint` (the schema was already right). (2) The metrics secrets test matched "password" in route
templates such as `/api/v1/auth/change-password` (process-wide series from earlier tests); route label values are blanked before that
check, the token check is unchanged. (3) Intermittent 401s (spatial filter, grace, entries, anomalies): the WSL2 wall clock steps back
(1.2 s measured), so a just-minted token was "not yet valid (iat)"; fix: 5-second JWT leeway (owner decision). Evidence: two full runs,
1244 passed / 0 failed (+22 least-privilege setup errors: `postgres` admin login refused) and 1243 passed / 0 failed; 7/7 mutants killed.
Details: `docs/reports/stage2-integration-failures.md`.

## U-8 flat-run elapsed-time threshold - VERIFIED (2026-12-09, WSL2, PostgreSQL 16.16, by the assistant)
Owner decisions: default 24 hours; Super Admin-managed and versioned (U-5 pattern). Migration 0029 (`anomaly_flat_run_versions`,
permission `anomalies:configure`), pure rules `app/shared/flat_run_config.py`, detector `flat_run_minutes` (elapsed time),
reporting by threshold-reaching slot, API `/anomaly-settings/flat-run`, frontend `FlatRunCard` on the Data flags page. The default
reproduces the former 24-reading rule exactly (the existing detector tests pass unchanged). Evidence: backend 1273 passed / 0 failed
(least-privilege module excluded: admin login refused, see Stage 2); frontend typecheck, lint, build, bundle (149.4 kB), contract,
docs and Vitest pass; node core 340 pass / 1 pre-existing fail (`repoHygiene`: `.gitignore` lacks `playwright-report/`, S4);
15 mutants killed, 2 equivalent. Details: `docs/reports/u8-flat-run-threshold.md`.

## D-02 central entry-eligibility policy - VERIFIED (2026-12-09, WSL2, PostgreSQL 16.16, by the assistant)
Owner decisions: PENDING = SUBMITTED and REJECTED = returned to DRAFT (no new states); one central policy; exclusions recorded as
counts per status; DRAFT never eligible; per-request/per-target overrides kept but recorded. Migration 0030
(`entry_eligibility_policy_versions`, `ml_training_runs.dataset_policy`, permission `eligibility:configure`), shared rules
`app/shared/versioned_setting.py` + `eligibility_policy.py`, API `/eligibility-policy`, reports and `/meta` read the policy
(`REPORT_DEFAULT_STATUSES` removed), training records policy and exclusions, `EligibilityCard` on the Reports page. Evidence: backend
1300 passed / 0 failed (least-privilege excluded); frontend typecheck, lint, build (149.4 kB), contract, docs, Vitest 255 pass; node
core 345 pass / 1 pre-existing fail (`repoHygiene`, S4); 21 mutants killed, 1 equivalent. Owner-approved the same day: 0029 and 0030 applied to the dev database `bpms` (0028 -> 0030) and runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved); `db_grants --verify` passes; `bpms_app` password unchanged.
Details: `docs/reports/d02-eligibility-policy.md`.

## D-04 report viewer access to other PBS - VERIFIED on bpms_test (2026-12-09, WSL2, PostgreSQL 16.16, by the assistant)
Owner decisions: Super Admin only; recipients = REPORT_VIEWER with a home PBS while read-only; optional end date; automatic
revocation on role, home PBS or active change. Migration 0031 (`report_viewer_pbs_grants`, guard and revocation triggers, permission
`report_access:manage`), set-valued `Scope` with a fail-closed `Principal` invariant, repositories and report SQL on the readable PBS
set, API `/report-viewer-access`, `/auth/me.extra_pbs_ids`, `ReportAccessCard` on the Users page. Evidence: backend 1322 passed / 0
failed (least-privilege excluded); frontend typecheck, lint, contract, docs, Vitest 262, build 150.2 kB; node core 351 pass / 1
pre-existing fail (`repoHygiene`); 52 mutants killed, 1 equivalent. Finding: the WSL2 wall clock steps back about 1.5 s every 30 s,
which makes two unrelated time-comparing tests fail intermittently. 0031 applied to the dev database `bpms` (0030 -> 0031) with runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved; `bpms_app` password untouched). Details:
`docs/reports/d04-report-viewer-access.md`.


## D-05 delegated user administration - VERIFIED on bpms_test (2026-12-09, WSL2, PostgreSQL 16.16, by the assistant)
Owner decisions: roles AND actions configurable; PBS_ADMIN and SUPER_ADMIN accounts never delegable; immediate, versioned, with a
reason; baseline = previous behaviour. Migration 0032 (`admin_delegation_versions`, guard trigger, permission
`admin_delegation:manage`), per-action rules in `users/rules.py`, API `/admin-delegation`, fail-closed Users page and the
"What PBS admins may do" card. Evidence: backend 1343 passed / 1 failed (known WSL2 clock step, unrelated; 3/3 alone); frontend
typecheck, lint, contract, docs, Vitest 270, core 357 / 1 pre-existing (`repoHygiene`), build 150.4 kB; mutants 24/25 and 8/9 killed
(survivors redundant checks). 0032 applied to the dev database `bpms` (0031 -> 0032) with runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved; `bpms_app` password untouched). Details: `docs/reports/d05-admin-delegation.md`.

## D-07 forecasting on the central holiday calendar - VERIFIED on bpms_test (2026-12-09, WSL2, PostgreSQL 16.16, by the assistant)
Owner decisions: one `target_is_holiday` flag; declared coverage (a date outside it refuses, never 'no holiday'); training pins
revision and coverage at extraction, forecasts use those in force at the forecast moment and record them; old models unchanged.
Migration 0033, `app/ml/holidays.py`, `/holiday-coverage`, card on the Training runs page. NEW TRAINING FAILS until coverage is
declared. Evidence: backend 1361 passed / 0 failed; frontend typecheck, lint, Vitest 278, core 361 / 1 pre-existing, build 150.5 kB;
mutants 19/20 and 6/6 killed. 0033 applied to the dev database `bpms` (0032 -> 0033) with runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved; `bpms_app` password untouched). Details: `docs/reports/d07-forecasting-holidays.md`.

## D-09 production on Ubuntu 24.04 with systemd - WRITTEN, statically verified (2026-12-09, by the assistant)
Owner decisions: Ubuntu 24.04 LTS; separate `bpms-api` / `bpms-worker` accounts; nginx with the organisation's certificate;
nightly backup timer; group read-only artifacts (`ARTIFACT_GROUP_READABLE`). Units in `deploy/systemd/`, site `deploy/nginx/bpms.conf`,
runbook in `docs/deployment.md`. Evidence: `systemd-analyze verify` clean; backend 1369 passed / 0 failed; 7 file mutants caught.
NOT installed on a real server; the nginx site passes `nginx -t` on nginx 1.24.0 (paths substituted, 2026-12-11) after the `http2` fix. Details: `docs/reports/d09-ubuntu-systemd.md`.

## Task 7 completion - TOU administration screens - VERIFIED in tests (2026-12-09, by the assistant)
Route `/admin/tou` (nav "TOU schedules", `schedules:read`; every change needs `schedules:manage` AND SUPER_ADMIN, enforced by the server).
Tabs: Schedules (versions with status; band editor for DRAFT versions with a live coverage preview; activation shows the server's
`/validate` result first and is disabled until it passes; retire; new schedule; new version starting empty or copying another
version's bands read from the server), Holiday calendar (year filter, revoked toggle, add with the U-9 retroactive-reason rule, revoke
with a reason, change log), PBS assignments (only ACTIVE versions offered; add, change, assign-missing, cancel with a required reason
sent as `?reason=`; assignment history). Files: `frontend/src/lib/tou.ts` (+ tests), `frontend/src/features/schedules/Tou*.tsx`,
`touKeys.ts`, API types/endpoints, optional `wide` dialog.
Evidence (WSL2): `tsc` (app + lib) clean; eslint clean; test:core 376/377 (the one failure, `repoHygiene` "playwright-report/ not
git-ignored", was already in HEAD and is unrelated); test:ui 37 files / 287 tests passed (9 new); 2 deliberate mutants caught;
`build` ok, initial load 150.8 kB gzip (budget 250); `check:docs` and contract check up to date; the coverage preview matched the
backend `validate_bands` on 400 random band sets; backend `tests/integration/test_schedules_api.py` 31 passed on `bpms_test`.
Not done: a manual browser walkthrough against a running API.

## Task 8 - TOU-aware reports, official/peak demand, monthly grain - VERIFIED on bpms_test (2026-12-09, by the assistant)
See `docs/reports/task8-tou-reports.md` (scope, evidence, what is not done).

## Task 9 part 1 - U-1 period backfill (migration 0034) and hour-ending refused in ML targets - tested on bpms_test (2026-12-09, by the assistant)
See `docs/reports/task9-part1-backfill.md`. Applied to the dev database `bpms` (0033 -> 0034) with owner approval on 2026-12-09; 9,851 rows backfilled; grants verified.

## Task 9 part 2 - NOT NULL periods (0035), ML/anomaly on period instants, backfilled-row fail-closed fix - tested on bpms_test (2026-12-09, by the assistant)
See `docs/reports/task9-part2-consumers.md`. 0035 applied to the dev database `bpms` (0034 -> 0035) with owner approval on 2026-12-09; grants verified.

## Task 10 (GATE) stage 10a - general profiles in the pure operational-time engine - unit-tested (2026-12-09, by the assistant)
Plan and status: `docs/reports/task10-gate-plan.md`. Services stay on the initial profile (`require_standard`) until stage 10f.

## Task 10 stage 10b - migration 0036 (database GATE relaxation) - tested on bpms_test (2026-12-09, by the assistant)
Full suite 1423 passed, 0 failed. See `docs/reports/task10-gate-plan.md`. Applied to the dev database `bpms` (0035 -> 0036) with owner approval on 2026-12-09; grants verified.

## Task 10 stage 10c - entry API and grid on any period grid - tested on bpms_test (2026-12-09, by the assistant)
No migration. Periods are named by `entry_hour` (standard grid only) or `period_start_at`; entries are found by
`(assignment_id, period_start_at)`; U-5 takeover at a profile switch (`period_superseded`, `SUPERSEDED`); the entry grid draws
24/48/96 columns with the server's labels. Backend full suite 1429 passed, 0 failed; frontend typecheck, lint, test:ui 290/290,
test:core 382/383 (known `.gitignore` failure in HEAD), build 151.1 kB gzip. Not clicked through in a browser. CSV import stays
hour-only until 10f. See `docs/reports/task10-gate-plan.md`.

## Task 10 stage 10d - reports and TOU on any period grid - tested on bpms_test (2026-12-09, by the assistant)
No migration. Reports use Asia/Dhaka clock hours of the period start; a feeder's hour is the mean of its periods, only when all
are present (GATE-2); TOU classifies those clock hours; completeness/missing count each feeder-day's own periods minus the U-5
cut (API fields renamed to `*_periods`). Backend full suite 1433 passed, 0 failed; frontend typecheck, lint, test:ui 290/290,
test:core 382/383 (known `.gitignore` failure in HEAD), build 151.1 kB gzip. Not clicked through in a browser.
See `docs/reports/task10-gate-plan.md`.

## Task 10 stage 10e - forecasting dataset and anomaly scan on any period grid - tested on bpms_test (2026-12-09, by the assistant)
No migration, no frontend change. The ML series stays hourly: a feeder's hour = mean of its periods, only when all are present
(GATE-2); slots follow each PBS's own day start and the U-5 cut. The anomaly scan runs one series per (feeder, measure, period
length) with the grid's own slot and elapsed-time arithmetic. Backend full suite 1440 passed, 0 failed.
See `docs/reports/task10-gate-plan.md`.

## Task 10 stage 10f - the gate is open - tested on bpms_test (2026-12-09, by the assistant)
No migration. Schedule administration accepts every GATE-1 profile (15/30/60-minute periods, any day start on that grid,
BEGINNING or ENDING) and `require_standard` is gone. Admin dialogs for new schedules and versions with a preview; the CSV import
accepts `period_start` (ISO instant with offset) instead of `hour`. End-to-end test with a 06:00 / 30-minute / ENDING PBS beside
a standard PBS (API setup, entry, approval, reports, dataset). Backend full suite 1447 passed, 0 failed; frontend checks green
apart from the known `.gitignore` test. Not yet clicked through in a browser. See `docs/reports/task10-gate-plan.md`.

## REP-2 Reports enhancement (R-1a to R-6) - tested on bpms_test (2026-12-12, by the assistant)
Owner decisions REP-2-Q1 to Q5 in `docs/decisions.md`; plan and per-step evidence in `docs/reports/reports-enhancement-plan.md` (sections 10 to 15). No migration.

| Step | What | Commit | Evidence |
|---|---|---|---|
| R-1a | Zone, PBS, Grid, Feeder filters on every report (server) | becf961 | integration `test_report_place_filters_api.py` (5) |
| R-1b | hour window on every report (server) | 4178ba4 | integration `test_report_hour_window_api.py` (4), unit |
| R-2 | filter card, state in the address, manuals | 0bd3191 | Vitest, node tests |
| R-3 | Feeder level, Whole period detail | a48c3ae | integration `test_report_feeder_period_api.py` (2) |
| R-4 | full Excel/PDF/CSV downloads of every report, limits, file header, audit | d6e3c6f | integration `test_report_export_kinds_api.py` (4), unit, Vitest |
| R-5 | Playwright `reports.spec.ts`; tables keyboard-scrollable | 62e8c56 | e2e 4 passed on 5 runs |
| R-6 | business rules, security, architecture, this entry | 5e189ac | `check:docs` |
| R-7 | Late entries report (REP-2-Q2: `reports:read` AND `entries:read`) | 56dc856 | integration `test_report_late_entries_api.py` (2), unit, Vitest; e2e Late entries test in `reports.spec.ts` (5 passed on 4 of 7 runs, the rest clock 401s) |

Every report integration test passed at least once; the other failures in each run were 401s from the WSL2 clock jumps (about 36 hours back and forth), so a single clean full run is still owed after `wsl --shutdown`. REP-2 is complete. Not clicked through by a person in a browser.
