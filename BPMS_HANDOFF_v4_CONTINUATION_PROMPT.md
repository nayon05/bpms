# BPMS CONTEXT HANDOFF AND CONTINUATION PROMPT (v4)

Written 2026-12-04 at the end of a very long working session. Paste this whole file into a new Claude chat, then upload the project zip (see "START HERE").
It is self-contained. Every statement is tagged where it matters:
- **CONFIRMED** = seen in real output the owner pasted, or read in files.
- **VERIFIED-HERE** = run in the previous assistant's sandbox (pure logic only; see 3.4).
- **APPROVED** = a business decision the owner made.
- **WRITTEN** = code exists, never executed against its real dependencies.
- **UNKNOWN / ASSUMPTION** = not known; do not turn into fact.

---------------------------------------------------------------------
PART 1. CURRENT STATE SUMMARY
---------------------------------------------------------------------

## 1.1 What the project is
**BPMS, the Bangladesh Power Monitoring System.** A production-oriented web application for hourly electricity monitoring across Zones, PBS organisations, Grids and Feeders in Bangladesh, with PBS-level ML demand forecasting (next hour and next 24 hours), data-quality flags, reports, and (in progress) a configurable operational-time and time-of-use (TOU) model.
- Backend: Python 3.12+, FastAPI, Pydantic v2, **synchronous** SQLAlchemy 2.x with psycopg 3 (never mix async), Alembic with **hand-written SQL migrations**, PostgreSQL + PostGIS + `btree_gist`, `uv`, pytest, ruff, mypy.
- Frontend: React 18.3, TypeScript strict, Vite 5, React Router 7, TanStack Query 5, React Hook Form, Zod 4, Tailwind, Recharts, Leaflet; tests: `node:test` for pure logic (`src/lib`, `src/api`), Vitest + Testing Library for components.
- The tree is **not a git repository**. Zips are the only history. There is no real data, no production deployment.
- **LATEST full project zip: `bpms-phase11-fix21-b8-wsl2.zip`** (files at the zip root, no top-level folder: `backend/ frontend/ docs/ deploy/ CLAUDE.md README.md verify-all.sh verify-all.ps1 ...`). It contains everything below. Older zips (`...-phaseA`, `-b1`, `-b5`, `-b6`, `-b7`, `-b8`, and earlier task zips) are superseded. **The zip is the only copy of the project; the owner must upload it.**

## 1.2 The current feature stream
The owner approved a consolidated decision register (**BPMS-DEC-001**, 3 Dec 2026) plus **Amendment 1** (owner confirmations, 3 Dec 2026). The work since then reconciles code with that register. The assistant produced a gap analysis, an implementation plan (**BPMS-PLAN-002**), and then implemented tasks in this order, each as a zip: Phase A (A0 to A3), B1, B5, B6, B7, B8, then a WSL2 verification script and manual.

## 1.3 Progress at a glance (Alembic head is now **0028**)

| Task | Decision | State |
|---|---|---|
| Tasks 0A to 7 (earlier stream: operational-time engine, TOU engine, schedule/TOU data model, admin APIs, entry availability and late-entry enforcement, frontend integration) | various | Tasks 3 to 7 CONFIRMED by the owner's real run (see 1.4A) except what is listed there as unrun |
| **A0** metrics test fix | n/a | WRITTEN |
| **A1** late-entry reason 10 to 200 meaningful characters | U-14 | WRITTEN |
| **A2** first TOU assignment may start today even with entries (TOU only) | U-15 | WRITTEN |
| **A3** separation of duties unconditional + audited denial | D-03 | WRITTEN |
| D-06 `anomalies:review` | D-06 | already implemented (re-verified by reading code); no change |
| **B1** global, versioned grace period 5 to 60 min (migration 0026) | U-5, U-10 | WRITTEN |
| **B5** versioned holiday calendar with append-only revision log (migration 0027) | U-9 (part) | WRITTEN |
| **B6** holiday date per minute, recorded as approved + tested | U-4 | pure engine DONE (stand-in runner only) |
| **B7** TOU assignment history (migration 0028) | U-12 | WRITTEN |
| **B8** unscheduled-PBS visibility (no migration) | U-7 | WRITTEN |
| Ubuntu/WSL2 `verify-all.sh` and setup/testing manual | n/a | WRITTEN, harness-tested with stubs only |

"WRITTEN" means: parsed, unit/static-tested with a stand-in runner, mutation-tested, **never run by the owner against PostgreSQL, real pytest, or the React packages**.

## 1.4 Verification status (be precise)

**A. CONFIRMED by the owner's real run** (2026-12-03, Windows, Node 26.13, npm 11.20, Python 3.13.9, uv 0.13.7, PostgreSQL 18.1, `TEST_DATABASE_URL` set). Tree tested: `bpms-phase11-fix21-task7` (before Phase A):
- `uv run pytest`: **1137 passed, 1 failed, 3 skipped** (skips: Windows chmod and `time.tzset` cases). The one failure was `tests/integration/test_metrics_endpoint.py:43`: `assert "999999" not in body` matched digits inside a latency float. That is a **test defect**, fixed in A0 (written, not rerun).
- ruff check: 127 errors (88 auto-fixable); ruff format --check: 261 files would be reformatted; mypy: 9 errors in 2 files (7 are missing type stubs for `openpyxl` and `reportlab` in `app/features/reports/export.py`; 1 real: `app/features/audit/repository.py:28` Select typing). pip-audit clean. These are baseline noise under the LINT decision (advisory; not a gate).
- Frontend: typecheck, lint, **229 Vitest tests in 29 files**, build, `check:bundle` (148.7 kB gzip, budget 250), `check:contract`, `check:docs` all passed; `npm audit --omit=dev --audit-level=high`: 0 vulnerabilities. `package-lock.json` did not exist before that run (created by `npm install`; keep it).
- Never exercised: PostgreSQL 16 (compose target), Playwright, Docker compose, migrations on a copy of production data, real Ubuntu/WSL2.

**B. NOT RUN by the owner (everything after task7):** Phase A, B1, B5, B6, B7, B8 code; migrations **0026, 0027, 0028**; the new integration tests; the React compile/lint/Vitest for the new components (`GraceCard`, `CoverageCard`, changed `EntryGridPage`, `ImportDialog`, `EntryReviewPage`, `SchedulesPage`); `verify-all.sh`; the manual's test cases. The owner has **not** reported any result since the task7 run.

**C. VERIFIED-HERE** (previous assistant's sandbox): frontend `node --test "src/**/*.test.ts"` = **336/336**; strict `tsc -p tsconfig.lib.json` clean; `gen-docs --check`, `export_frontend_contract --check`, `db_grants --check` up to date; backend unit suite under a **stand-in runner**: **895 passed across 67 files**, 1 failure (`tests/unit/test_c10_loss.py`, fails identically on the untouched task7 tree because of missing sandbox packages); a scratch-tsconfig scan of the React code found no undeclared names, unused identifiers or syntax errors; dozens of mutation tests (break a rule, confirm a test fails). Fresh-extraction checks of each zip repeated the pure results.

## 1.5 The exact point where we stopped
The assistant delivered `bpms-phase11-fix21-b8-wsl2.zip`, `verify-all.sh` and `wsl2-ubuntu-setup-and-testing-manual.md`, and told the owner the next steps (follow manual sections 2 to 5; run `./verify-all.sh --preflight`, then `--unit-only`, then the full run; send `verify-report.txt`). The owner then asked for this handoff. **No new feature is in progress.** The assistant had said: verify before stacking more; if continuing anyway, next plan tasks are B9 (D-04) or B10 (D-05), both authorization changes (higher risk).

## 1.6 Unresolved issues and pending decisions (owner)
1. **Emergency (immediate or past-effective) grace change** (U-5 mentions controlled emergency exceptions): not implemented because it would alter existing deadlines. Needs an owner decision and controls.
2. **Which instant selects the grace for a period**: the assistant implemented "the version in force at the period's END" (assumption, isolated in `profile_with_grace`; one-line change if the owner prefers write time). Not yet confirmed by the owner.
3. **Official holiday source and owner** (U-9) before production use: business input.
4. **Operational-schedule assignments have no history table** (U-12 names TOU only): confirm whether wanted.
5. **U-6, U-13 (and MWh in D-01)**: blocked on source-measurement evidence the owner must supply.
6. Whether "retroactive" should include **today** for holiday changes (implemented: date <= today in Asia/Dhaka counts as retroactive).
7. Long-standing business decisions still open from earlier phases are in `CLAUDE.md` section 13 and `docs/implementation-plan.md` (official `demand_mw` definition and feeder aggregation, REPORT_VIEWER scope detail, promotion thresholds, etc.). The demand definition is **not approved**: never assume `demand = received + local + loadshed`.

---------------------------------------------------------------------
PART 2. IMPORTANT CONTEXT
---------------------------------------------------------------------

## 2.1 Approved decision register BPMS-DEC-001 + Amendment 1 (APPROVED; do not reopen)
Rule: policy approval, implementation, verification and release are four separate states; report them separately.

**Operational-time baseline (the only supported profile for now):** timezone Asia/Dhaka; operational day starts 00:00; 60-minute periods; HOUR_BEGINNING; grace 15 minutes (default); late-entry policy ALLOW_REASON; schedule assignment at PBS level; intervals half-open `[start, end)`.
- **U-3 (resolved):** `entry_available_at = period_end_at`; `grace_deadline_at = period_end_at + grace`; available iff `now >= period_end_at`; late iff `now > grace_deadline_at` (strictly greater; the deadline instant is on time); a late entry is ALLOWED but needs a reason. Authoritative clock = database clock (`clock_timestamp()`), read once per request.
- **U-4 (APPROVED):** each minute is classified by ITS OWN Asia/Dhaka calendar date; midnight-crossing periods are split by date; holiday OVERRIDE; TOU boundary SPLIT; never the start date, never the UTC date.
- **U-5 (APPROVED):** operational-time configuration changes are versioned, immutable, with controlled effective dates (normally future), overlap/conflict prevented, audit reason, emergency exceptions controlled and audited, no silent historical rewrite.
- **U-6 / U-13 / D-01:** determine instantaneous vs interval-average from actual source evidence; no MWh until semantics and aggregation are confirmed; peak demand = max valid reading, conditional on source semantics. **Evidence-blocked.**
- **U-7 (APPROVED):** a new PBS gets no schedule automatically; explicit assignment action; unscheduled PBS visible to authorised users; assignment audited.
- **U-8 (APPROVED, not implemented):** flat-run anomaly detection with configurable **elapsed-time** threshold, period-aware, configuration version preserved, missing/invalid readings do not count as unchanged valid readings.
- **U-9 (APPROVED):** one central national holiday calendar, Super-Admin managed, audited and versioned; retroactive amendments need an explicit reason; reports preserve the calendar version they used; official source and owner must be established before production.
- **U-10 (APPROVED):** grace globally configurable, min 5, default 15, max 60 inclusive, versioned through U-5, no PBS-specific or schedule-specific override.
- **U-1:** historical assessment is read-only; no blanket backfill; do not assume HOUR_BEGINNING for history; preserve unknown/ambiguous.
- **U-12 (APPROVED):** dedicated TOU assignment history table with actors, timestamps, reasons; overlap prevention; historical reconstruction.
- **U-14 (amended):** late reason **10 to 200 meaningful characters** (after trimming); whitespace-only invalid; the 200 maximum applies to **new input only** (stored reasons, up to the old 500, untouched).
- **U-15 (amended; confirmed "TOU only"):** a PBS with **no TOU assignment of any kind (active, ended, expired, superseded all count)** may get its first TOU assignment effective **today or later even with historical entries**; never modifies/backfills/reclassifies history. **Operational-schedule assignment eligibility is unchanged** (must start after today, except the first assignment of a PBS without entries, from its earliest feeder date).
- **GATE (APPROVED scope, not implemented):** release HOUR_ENDING, 30- and 15-minute periods, non-midnight day starts, and period-aware constraints replacing the legacy uniqueness; today a DB capability gate pins the initial profile (`ck_schedule_profile_gate`, `ck_entry_period_gate`).
- **SCOPE sequence:** Stage 1 minimum TOU administration + assignment; Stage 2 TOU reports; Stage 3 remaining administration. Do not reorder without approval.
- **LINT:** controlled incremental cleanup: format only touched files, fix new regressions, track baseline separately, never reformat the repo to look clean.
- **D-02:** configurable eligibility; default include APPROVED, CORRECTED, LOCKED; exclude DRAFT, SUBMITTED, PENDING, REJECTED; record dataset policy version, extraction timestamp, audit excluded records.
- **D-03 (amended; confirmed "both"):** submitter and approver always different users, **unconditionally** (SUPER_ADMIN and PBS_ADMIN included); for a **corrected** entry the approver must differ from both the original submitter and the latest corrector; self-approval attempts audited; no eligible approver leaves the entry pending. **Forecasting target approval is separate and unchanged** (`target_approval_require_distinct_user`).
- **D-04:** REPORT_VIEWER defaults to own PBS; extra PBS individually assigned, auditable, immediately revocable, enforced in APIs/reports/exports. **Not implemented.**
- **D-05:** configurable delegated administration (PBS_ADMIN manages users in own PBS, cannot grant SUPER_ADMIN, last SUPER_ADMIN protected). Partly implemented (fixed rules in `users/rules.py`).
- **D-06:** dedicated permission `anomalies:review` (SUPER_ADMIN, PBS_ADMIN). **Implemented** (migration `0019_anomaly_review_permission.py`, `app/core/permissions.py`, anomalies router/service, frontend `canReviewAnomaly`, tests). Do not create a duplicate permission or migration.
- **D-07:** forecasting uses the same central holiday calendar (not yet wired).
- **D-08:** evidence-based forecast promotion gates; no invented universal thresholds; avoid MAPE near zero.
- **D-09:** production = Ubuntu LTS with systemd (WSL2 Ubuntu for development); **D-10:** public OpenStreetMap tiles, configurable `VITE_MAP_TILE_URL`, attribution, no offline maps; **D-11:** capacity baseline 80 PBS / 850 feeders now, 88 PBS in 5 years, 1,132 feeders in 3 years, 1,369 in 5 years; no hardcoded capacity limits.

Other approved/standing authorization rules: only SUPER_ADMIN manages schedules (`schedules:read`, `schedules:manage`, SUPER_ADMIN only, migration 0024); existing permissions/roles/custom roles preserved; **B9 (multiple roles per user) is EXCLUDED, never implement**; no default TOU band ranges anywhere (bands are entered by the Super Admin; test bands are labelled test data); no energy allocation across TOU categories; activated TOU versions immutable; missing never shown as zero.

## 2.2 Architecture and technical decisions (do not change without discussion)
- Sync SQLAlchemy 2 + psycopg 3, plain `def` endpoints. Authority comes from the database (JWT carries only the user id). **Cross-PBS access returns 404.** Services also check permissions; routers stay thin; scope filtering lives in repositories.
- Pure packages with no framework imports (testable anywhere): `app/ml/*`, `app/core/permissions.py`, `app/shared/{operational_time,tou,grace,holiday_calendar,assignment_history,schedule_coverage}.py`, `data_entry/{workflow,periods}.py`, `network_assignments/planning.py`, `reports/logic.py`, `users/rules.py`, `schedules/rules.py`.
- Canonical future entry identity: `UNIQUE(assignment_id, period_start_at)` plus `period_end_at`, `operational_date`, `period_number`, `schedule_version_id`; legacy `UNIQUE(assignment_id, entry_date, entry_hour)` and `ck_entry_hour` are KEPT until a separately approved final step. Initial profile mapping: `entry_date = operational_date`, `entry_hour = period_number - 1`. Missing schedule fails closed (409 `operational_schedule_missing`). TOU classification is computed on read from immutable inputs.
- **Migrations:** never edit delivered migrations 0001 to 0028; add forward migrations. Hand-written SQL via `exec_driver_sql`, **no percent signs** (use `mod()`), one statement per call; PL/pgSQL triggers must not read `OLD` where the same code runs on INSERT (branch on `TG_OP`). New permission seeds go in NEW migrations (never edit 0007).
- **Grants:** a new table needs an entry in `backend/scripts/db_grants.py` `GRANTS`; append-only tables go in `APPEND_ONLY` (and the matching set in `tests/unit/test_db_grants.py`); every row-deleting code site is classified in `ORM_DELETE_SITES`; `FOR UPDATE` needs UPDATE privilege (prefer advisory locks for immutable tables); regenerate `deploy/postgres/app_role_grants.sql` with `python -m scripts.db_grants --print-sql` and check with `--check`. After migrating, run `python -m scripts.db_grants --apply` then `--verify`.
- **Contract:** `frontend/src/contract/generated.ts` and `docs/screen-permissions.md` are GENERATED (`python -m scripts.export_frontend_contract`, `node scripts/gen-docs.ts`); their `--check` modes are CI gates. Limits exposed there now include `graceMinMinutes/MaxMinutes/DefaultMinutes` and `lateReasonMinLength/MaxLength`.
- **Static guard tests** (must be updated deliberately when adding routes/files): `tests/unit/test_route_security.py`; `tests/unit/test_schedule_admin_wiring.py` (`EXPECTED_ROUTES`, and a rule that every service function in `service*.py` classifies as read (`get_`/`list_` prefix) or manage); `tests/unit/test_operational_schedule_migrations.py` (`ALLOWED_REFERENCES` scope guard); `tests/unit/test_db_grants.py`.
- Frontend `lib/` and `api/` code: `.ts` import extensions, `import type`, no enums/namespaces/parameter properties (so Node type-stripping runs the tests). Put every rule that can be pure into `src/lib` with a `node:test` first; keep components thin; server is the authority; every data view uses `QueryState`; gaps shown as a dash, never 0; experimental/unapproved labelled; no accuracy claims; prediction intervals stay NULL; times shown in Asia/Dhaka. Component tests use `renderWithProviders({user, api, route, dataRouter})` with `fakeApi`.
- ML: one model per (target, PBS); structured target spec (never free text); `assert_trainable()` is the single gate; training never promotes; promotion needs an approved target + verified checksum + explicit acceptance criteria (no defaults); artifacts SHA-256 verified before any joblib load, outside any web root.
- Jobs: PostgreSQL-backed queue (`FOR UPDATE SKIP LOCKED`), separate worker (`python -m workers.main [--types ...]`); job types include FORECAST, TRAIN, ANOMALY_SCAN, MAINTENANCE, DRIFT_CHECK. Every new job type needs entries in every per-type table.

## 2.3 What Phase A, B1, B5, B6, B7, B8 built (do not rebuild; read the code before changing)

**A1 (U-14).** `app/shared/operational_time.py`: `LATE_REASON_MIN_LENGTH=10`, `LATE_REASON_MAX_LENGTH=200`, `validate_reason` (TOO_SHORT only when a reason is required; TOO_LONG always); `features/data_entry/periods.py`: `LateReasonInvalid` (422 `late_reason_invalid`; missing/blank stays `late_reason_required`). The request-size guard `LateReason ... max_length=500` in `data_entry/schemas.py` and the DB CHECK (500) are intentionally unchanged. Frontend: `lib/operationalTime.ts` reads min/max from the contract; entry grid hint, import dialog check.

**A2 (U-15).** `features/schedules/rules.py`: new `check_tou_effective_from` (TOU only); `check_effective_from` unchanged for operational. `service_tou.py` uses the TOU rule at create, change, assign-missing. "First" = `not existing` where `existing = repo.tou_assignments_for_pbs` returns **every** row of the PBS (no status filter), read after `_require_pbs` locks the PBS. Existing backdating exception (first assignment, PBS without entries, from earliest feeder date) kept.

**A3 (D-03).** Setting `workflow_require_distinct_approver` removed from `config.py`, `/meta`, frontend `types.ts`, `lib/policy.ts` (an old `.env` line is ignored: settings `extra="ignore"`). `data_entry/workflow.py`: `check_actor_rules(action, current, actor_id, submitted_by, last_changed_by)` unconditional, raises `SelfApprovalDenied(party)` (403 `self_approval_denied`; party `submitter` or `corrector`). `data_entry/service._audit_denied_approval`: `db.rollback()`, then `audit.record(action="entry.approve_denied")`, then `db.commit()`; ids captured before the rollback; a failing audit write never masks the denial. Frontend shows the fixed rule note (`ENTRY_APPROVAL_NOTE`). Existing integration tests that approved their own entries now use a second admin.

**B1 (U-5, U-10).** Migration **0026** `operational_grace_versions` (immutable; future-only; chronological; DELETE only before it starts and never version 1; baseline version 1 = 15 min from 2000-01-01; trigger `trg_grace_version_guard`). `app/shared/grace.py` (pure: `grace_problem`, `grace_in_force`, `new_version_problem`, `may_cancel`). Engine bounds `GRACE_MIN_MINUTES=5`, `GRACE_MAX_MINUTES=60` (`GRACE_MINUTES=15` is the default). `periods.profile_with_grace` resolves the grace **at the period's END**; `plan_write` and `describe_day` REQUIRE the `grace` versions argument. API in `features/schedules/{router_grace,service_grace}.py`: `GET /operational-grace`, `POST /operational-grace/versions`, `DELETE /operational-grace/versions/{id}` (SUPER_ADMIN, audited `grace_version.create/cancel`, advisory lock key 20261204, DB clock). The `grace_minutes` stored on schedule versions is **legacy**: DB-pinned to 15, never consulted, and the admin API (`rules.build_profile`) refuses any other value. Frontend: `lib/grace.ts` (+ tests), `features/schedules/GraceCard.tsx`; effective-schedule response carries the global grace. Runtime grants for the table: SELECT, INSERT, DELETE.

**B5 (U-9, part).** Migration **0027** `tou_holiday_calendar_revisions`: append-only log filled by trigger `trg_tou_holiday_revision` (AFTER INSERT/UPDATE of `tou_holiday_calendar_entries`; advisory lock 20261205; gapless `revision_no`; `retroactive` = date <= today in Asia/Dhaka; existing rows given revisions from their timestamps, `retroactive` false). `app/shared/holiday_calendar.py` (pure replay as of a revision). API: `GET /tou-holidays/revisions`, `GET /tou-holidays/calendar?revision=N` (404 beyond latest). A retroactive **add** needs a reason (422 `retroactive_reason_required`). Application code never inserts revisions. Reports must pin and echo `holiday_calendar_revision` (TOU reports are not built).

**B6 (U-4).** `app/shared/tou.py` already classified per minute by the minute's own Dhaka date; B6 recorded U-4 as approved (comments, error text, docs) and added `tests/unit/test_tou_midnight_holiday.py` (9 cases incl. a per-minute property test). No behaviour change. Delivered migration 0023's docstring still says U-4 is open (delivered migrations are not edited). Nothing calls the engine yet (Stage 2).

**B7 (U-12).** Migration **0028** `pbs_tou_assignment_history`: append-only, trigger `trg_tou_assignment_history` (AFTER INSERT/UPDATE/DELETE of `pbs_tou_schedule_assignments`; events SNAPSHOT/CREATED/ENDED/MODIFIED/CANCELLED; no FK so cancelled assignments keep history; advisory lock 20261206). Actor and reason come from transaction settings `bpms.assign_actor` / `bpms.assign_reason`, set by `repo.set_assignment_context(db, user_id, reason)` **before** every mutation (autoflush rule; guarded by a static test). `app/shared/assignment_history.py` (pure as-known reconstruction). API: `GET /pbs-tou-assignments/history`, `GET /pbs-tou-assignments/as-known?at=<aware time>&pbs_id=&on=`; **`DELETE /pbs-tou-assignments/{id}` now requires `?reason=` (3 to 500)**; `reason` optional on create and assign-missing. Operational-schedule assignments have no history table.

**B8 (U-7).** `app/shared/schedule_coverage.py` (statuses NEVER_ASSIGNED, STARTS_LATER, ENDED, GAP); `GET /schedule-coverage?kind=OPERATIONAL|TOU&as_of=` (read-only, `schedules:read`; counts cover every PBS, only the list is paged); frontend `lib/coverage.ts`, `features/schedules/CoverageCard.tsx` on the schedules page. A static test fails if any code outside `features/schedules/` constructs an assignment, or the PBS feature touches schedules.

**WSL2 tooling.** `verify-all.sh` (modes `--preflight`, `--unit-only`, `--smoke`, `--skip-*`, `--verbose`, `--tail N`; refuses pytest on a database whose name lacks `test`; ruff/format/mypy are advisory WARN steps; redacts passwords; writes `verify-report.txt` and `verify-output/*.log`; exit 1 on any gate FAIL or REFUSED) and `docs/wsl2-ubuntu-setup-and-testing-manual.md` (setup, run, verify, 13 test groups A to M, DB checks, backup/restore check, troubleshooting). Tested here only with stub tools.

## 2.4 Other key code locations
- Entry write path: `backend/app/features/data_entry/{service,periods,workflow,repository,schemas}.py`; `server_now(db)` reads the DB clock once per request (tests monkeypatch `app.features.data_entry.service.server_now`).
- Schedules: `backend/app/features/schedules/{rules,schemas,repository,service,service_tou,service_grace,router,router_tou,router_grace}.py`; ORM in `app/features/operational_schedules/models.py` and `app/features/tou_schedules/models.py`.
- Engines: `backend/app/shared/{operational_time,tou,grace,holiday_calendar,assignment_history,schedule_coverage}.py`.
- Frontend: `frontend/src/features/{schedules,data-entry,...}`, `src/lib/*.ts`, `src/api/{endpoints,types}.ts`, router `src/app/router/index.tsx` (`IMPLEMENTED` map). TOU administration screens are **not built**.
- Docs: `CLAUDE.md` (rules and per-task paragraphs), `docs/development_status.md` (per-task status), `docs/operational-time-tou-{architecture,data-model,api-contract,test-plan}.md` (sections: api-contract 9 to 12 for B1/B5/B7/B8; data-model 11 to 13; test-plan 15 to 20), `docs/business-rules.md`, `docs/database-schema.md`, `docs/security.md`, `docs/deployment.md`, `docs/frontend_implementation_plan.md` and an **identical** root copy `frontend_implementation_plan.md` (must stay identical), `PROJECT_HANDOFF_v3.md` (older).
- Files delivered to the owner outside the zip (not in the project): `BPMS-DEC-001_Amendment_1.md`, `BPMS_Implementation_Plan_Decision_Baseline.md` (BPMS-PLAN-002, with per-task status notes), `BPMS_gap_analysis.xlsx` (decision-to-code gap analysis, with the pre-Phase-A statuses plus later notes), `verify-all.sh`, `wsl2-ubuntu-setup-and-testing-manual.md`. The original decision register text itself is **not** in the zip; section 2.1 above is its content.

## 2.5 Settings and environment facts
- Backend settings are in `backend/app/config.py` (typed, env-based, `extra="ignore"`); examples in `.env.example`; required: `DATABASE_URL`, `SECRET_KEY` (>= 32 chars). `APP_ENV` is **not** an application setting (it is read only by `scripts/seed_demo.py`, which requires `APP_ENV=development`).
- Integration tests are **silently skipped** unless `TEST_DATABASE_URL` is set (same shell). The suite finishes by downgrading to base, so it must be a throwaway database.
- Owner's machine so far: Windows with PostgreSQL 18.1. Next: Ubuntu 24.04 on WSL2 with PostgreSQL 16 + PostGIS (planned, not yet done).

## 2.6 Working conventions the owner expects
- **Per-task cycle:** INSPECT, ANALYZE and PLAN, IMPLEMENT, TEST, MUTATION-TEST, REVIEW, DOCUMENT, then REPORT and **STOP**. Do not start the next task until the owner says "Continue next" (that exact phrase, or a new prompt). Earlier "Continue" messages were treated as permission for the next planned task.
- **Report format:** outcome (COMPLETE / PARTIAL / BLOCKED); what was delivered; checks that ran with real numbers; checks NOT run and why; mutation evidence; decisions made and risks; owner verification commands; next dependency. Distinguish CONFIRMED vs written-only honestly.
- **Deliverables:** a full project zip per task (files at the zip root, no `__pycache__`/`.pyc`/`node_modules`), named `bpms-phase11-fix21-<task>.zip`, verified by extracting it fresh and re-running the pure checks; list changed files against the previous zip. Present files with `present_files`; end the reply with text.
- Keep domain logic pure and unit-testable; mutation-test every new rule (assert the mutation pattern occurs exactly once; restore; record equivalent mutants).
- **Never** claim a test, build, migration or deployment passed unless it was run and the result seen. No commits, resets, force-pushes or destructive database actions. Do not weaken security checks, assertions, lint, typing or CI gates. Do not invent business rules (mark BLOCKED and ask). Never drop or recreate a database to make tests pass.
- The owner writes short messages ("Continue", "Continue next"); an explicit "Approved" plus a document request means produce the document, not necessarily implement.

---------------------------------------------------------------------
PART 3. WORK HISTORY AND LESSONS
---------------------------------------------------------------------

## 3.1 What was done in this conversation, in order
1. Read the decision register and the previous handoff; produced a **read-only gap analysis** (26 decisions) with file/line evidence for five discrepancies: U-15, U-14, U-10, D-03 conflicted with code; D-06 was already implemented. Delivered `BPMS_gap_analysis.xlsx`.
2. Compared two extra archives (task5-fix3, task6) against task7: consistent with the handoff; Task 6 to 7 changed only frontend.
3. Read the owner's real verification output (section 1.4A); diagnosed the metrics test as a test defect; wrote **Amendment 1** and a plan (**BPMS-PLAN-002**).
4. Owner confirmed: U-15 TOU only; D-03 both submitter and corrector; U-14 200 maximum, new input only.
5. Implemented Phase A (A0 to A3), then B1, B5, B6, B7, B8, each with unit + static + mutation tests, docs and a zip.
6. Wrote `verify-all.sh` and the WSL2 manual; harness-tested with stubs.

## 3.2 Deliberate deviations and judgement calls (documented in docs; revisit only with the owner)
- A1: kept the 500-character schema guard and enforced 200 in the engine on trimmed text (a schema limit of 200 would count padding).
- A2: kept the old "first assignment without entries may backdate to the earliest feeder date" exception.
- A3: audit of a denied approval uses rollback, record, commit in the same session (not a second engine) because the test fixtures bind one session to one outer transaction; "latest corrector" = `entry.updated_by` (an unlock by a super admin also counts).
- B1: separate global table instead of reusing schedule versions (schedule versions carried a per-schedule, per-PBS grace; the register forbids overrides); legacy column left pinned, not dropped; grace taken at period END; advisory lock instead of `FOR UPDATE` (no UPDATE privilege needed); future-only changes, no emergency path.
- B5: revisions written by a trigger (not application code) and the retroactive reason enforced in the service, not the DB, so direct SQL stays possible but visible (`retroactive` true, reason NULL).
- B7: history written by trigger; DELETE now needs a reason (breaking API change for any future TOU screen).
- No frontend screens for TOU administration, holiday calendar or assignment history (Stage 1 not built).

## 3.3 Mistakes and lessons (do not repeat)
- **Autoflush:** any statement run after an ORM change flushes it first; `set_config(...)` that a trigger reads must run BEFORE the first mutation. A rollback expires every ORM object: capture ids first.
- **Late checks happen before the insert:** a duplicate at a late time returns 422 `late_reason_required`, not 409.
- Integration tests: `expect_db_error(conn, sql, params)` returns PostgreSQL's raw text (constraint names); the `client` fixture serves its own app, so override dependencies on `client.app`; `seed.user()` / `seed.grid()` defaults collide if called twice; tests must not use fixed calendar dates that expire (B5 moved a holiday test to 2099); tests using the real clock must not cross UTC midnight; `created_at DEFAULT now()` is constant inside a test transaction.
- **Static guard tests slice source text**: slice from the start index of the function (`svc.index("def x(", start)`), not from the first occurrence of a later marker; check a guard test can fail (mutate and see it fail). Assertions such as `"foo" in src` are satisfied by a mutated `if False:` variant; assert the full statement.
- **Stale bytecode** contaminates mutation runs: use `PYTHONDONTWRITEBYTECODE=1` and delete `__pycache__`.
- A typecheck/lint that reports zero errors may be vacuous: inject a deliberate error first and confirm it is reported.
- Do not use `.scalar_one()` on audit queries that can return several rows; `audit_logs.entity_id` is a varchar (bind strings).
- Moving a shared engine bound (grace 15 to 5..60) silently loosened the admin API for schedule versions; a test caught it. When relaxing an engine rule, re-check every caller that relied on it.
- Frontend: JSX text does not interpret `\uXXXX` escapes; RHF returns `undefined` for disabled inputs; `Badge` tones are `neutral|good|warn|bad|info`; `Number(" 30 ")` already trims (an equivalent mutant).
- Shell: `/bin/sh` has no brace expansion or `PIPESTATUS`: use `bash -c`. Windows copies can bring CRLF line endings into shell scripts.
- Python 3.13/pandas 4 differences were already handled earlier (`day_of_week`).

## 3.4 Sandbox facts of the PREVIOUS Claude environment (PROBE YOUR OWN FIRST)
It had Python 3.12, Node 22 (22.23), global `tsc` 6.0.3, `uv`, `zip`, but **no pytest, ruff, mypy, PostgreSQL, SQLAlchemy, psycopg, pydantic, FastAPI, numpy/pandas, React packages, or network**. Throwaway tools (not in the project; recreate if your environment is equally limited, otherwise use real tools):
- `/tmp/standin.py`: a ~60-line runner that stubs `pytest.raises`, `mark.parametrize/skipif`, `tmp_path` and calls every `test_*` function in the given files.
- `/tmp/mut.py FILE OLD NEW TESTS...`: replace one string (asserted to occur exactly once), run the tests, print KILLED/SURVIVED, restore. A frontend twin ran `node --test`.
- A scratch `tsconfig` (strict, `jsx: react-jsx`, `noUnusedLocals`, `typeRoots` -> `@types/node` at `/opt/npm-tools/node_modules/@types`): keep only `TS2304/TS2552/TS6133/TS6192/TS6196/TS1xxx`; everything else comes from uninstalled packages. Strict pure-core typecheck: `tsc -p tsconfig.lib.json --noEmit --typeRoots /opt/npm-tools/node_modules/@types`.

---------------------------------------------------------------------
PART 4. REMAINING TASKS (prioritised)
---------------------------------------------------------------------

## P0: Verification (needs the owner's machine; the owner pastes output)
Fix whatever fails FIRST, in this order: migrations (0025 to 0028 never run) -> integration tests -> API code -> lint/type -> frontend.
1. Ubuntu/WSL2 per the manual: `./verify-all.sh --preflight`, `--unit-only`, then the full run with `TEST_DATABASE_URL` (a database named `...test...`). Also bring-up checks: `uv run alembic upgrade head` (expect `0028 (head)`), `alembic downgrade 0025` then `upgrade head`, `python -m scripts.db_grants --apply` and `--verify`, `scripts.create_superuser`, `scripts.seed_demo` (its SQL has never run), API + worker + `npm run dev`.
2. The three tests skipped on Windows (chmod, `time.tzset`) now run on Linux for the first time.
3. Specific suspects: triggers in migrations 0026/0027/0028 (first run); `tests/integration/test_grace_api.py`, the B5/B7/B8 additions to `tests/integration/test_schedules_api.py`, adapted D-03/U-14 tests in `test_entries_api.py` and `test_entry_operational_time.py`; React compile/lint/Vitest for `GraceCard`, `CoverageCard`, `EntryGridPage`, `ImportDialog`, `EntryReviewPage`, `SchedulesPage`.
4. Still untried: PostgreSQL 16 (Ubuntu will exercise it), migrations on a copy of production data, `docker compose`, Playwright, XGBoost path, `restore-check.sh` (needs a superuser role for postgis; see manual section L).
5. Lint baseline policy: decide on per-file ignores for tests / S608 / B905, adding `types-openpyxl` and `types-reportlab` to the dev group, and the `audit/repository.py:28` typing error (task-relevant fixes only).

## P1: Owner decisions needed
Emergency grace change (yes/no and controls); grace-selection instant (period end vs write time) confirmation; "today counts as retroactive" confirmation; operational-assignment history table; official holiday source/owner (U-9); evidence for U-6/U-13; the long-standing open business decisions in `CLAUDE.md` section 13.

## P2: Implementation (only when the owner says so; plan BPMS-PLAN-002)
- **B9** D-04 individually assigned extra PBS scope for REPORT_VIEWER (new table, API, UI, scope enforcement everywhere, audit, immediate revocation). **B10** D-05 configurable delegated administration. Both are authorization changes: highest risk.
- **B2 to B4** GATE: HOUR_ENDING, 30/15-minute periods, non-midnight day start; one capability per task, each with its own migration, after every consumer (reports, ML, anomaly scan, frontend) supports it; needs the grace/versioning from B1 (done). Replace legacy uniqueness last.
- **Stage 1 completion:** TOU administration screens (bands editor, validate/activate/retire, holidays, TOU assignments with reason on cancel, assignment history viewer), then **Stage 2 TOU reports** (must pin `holiday_calendar_revision`, schedule version, and as-known assignments; unscheduled PBS must not get an arbitrary schedule), then Stage 3.
- **C1** period-aware reports and constraints (Task 8; golden comparison against the legacy SQL; completeness counts only periods whose availability has passed). **C2** U-1/U-6/U-13 evidence assessment (blocked on owner input). **C3** D-01 metrics.
- **D1** D-02 dataset policy version, extraction timestamp, exclusion audit. **D2** D-07 forecasting on the shared holiday calendar. **D3** U-8 elapsed-time flat-run detection (currently `flat_run_hours=24` readings in `app/ml/anomaly.py`). **D4** D-08 promotion-gate audit.
- **Task 9** historical backfill and ML/anomaly integration (only after the provenance assessment; update the demo seed to assign a schedule, since demo entries cannot be edited without one). **E1 to E3** systemd units for API and worker (D-09), map tile caching/identification notes (D-10), capacity validation at 80/850 to 88/1,369 (D-11). **Task 10** full integration, Playwright flows, gate relaxation if approved, legacy unique dropped last.
- Later: `uv.lock`, `vitest-axe` accessibility tests, frontend CI job additions, off-host audit export / hash chain, httpOnly refresh cookie, forced password change at first sign-in, MFA, `power_forecasts` retention/partitioning, prediction intervals (must stay NULL until a method is implemented and evaluated), global multi-PBS model.

---------------------------------------------------------------------
PART 5. INSTRUCTIONS FOR CLAUDE (new chat)
---------------------------------------------------------------------
- Continue from the exact state above. Do **not** restart the project, redo completed work, or rebuild anything listed in 2.3.
- Do not make assumptions about missing information. Treat UNKNOWN as unknown. In every report separate CONFIRMED facts, APPROVED decisions, RECOMMENDATIONS and ASSUMPTIONS.
- Preserve the decisions in Part 2 unless there is a compelling reason; then say so explicitly and ask. Never reopen an APPROVED or RESOLVED decision.
- Ask questions only when essential information is genuinely missing (for example the open decisions in 1.6 when a task needs them). Do not ask the owner to repeat decisions already recorded here.
- Verify existing code by reading it before modifying it. Never trust this handoff over what you observe in the files; if they differ, say so.
- If the owner pastes verification output, **fix those failures first**. Never claim a test, build, migration or deployment succeeded unless you ran it and saw the result.
- Work in small verified increments and explain important decisions. Prefer practical execution over repeated planning or summarising.
- Follow the per-task cycle and report format in 2.6 and **stop after each task**; deliver a zip each time.
- Maintain consistency with the architecture (2.2): sync SQLAlchemy, DB-authoritative scope with 404 across PBS, generated contract, pure testable domain modules, forward-only hand-written migrations, grants and guard tests updated deliberately, honesty rules in the UI.

---------------------------------------------------------------------
PART 6. MISSING CONTEXT (explicit)
---------------------------------------------------------------------
- The owner must upload `bpms-phase11-fix21-b8-wsl2.zip` (the only copy of the project).
- UNKNOWN: whether migrations 0026, 0027, 0028 apply and downgrade cleanly; whether any Phase A/B1/B5/B7/B8 integration test passes; whether the new React code compiles, lints and passes Vitest; how the code behaves on PostgreSQL 16 and on Linux; whether the WSL2 manual's commands work exactly as written.
- The original text of BPMS-DEC-001 is not in the project; section 2.1 is a faithful summary of its decisions and Amendment 1, not the verbatim document.
- No Task 8 prompt, no TOU report requirements beyond the register, and no real production data or deployment exist.
- The owner has not yet answered the open decisions in 1.6.

---------------------------------------------------------------------
PART 7. START HERE: NEXT ACTION
---------------------------------------------------------------------
1. Ask the owner to upload `bpms-phase11-fix21-b8-wsl2.zip` and, if they have run them, `verify-report.txt` and any `verify-output/` logs, plus the output of `uv run alembic current`. If the zip is already attached, continue.
2. Probe your own environment (node, python, uv, pytest, psql, ruff, mypy, tsc, npm/PyPI reachability) and say plainly which verification steps can run there.
3. Extract the zip to a scratch directory. Read `CLAUDE.md` (the Phase A, B1, B5, B6, B7, B8 and WSL2 paragraphs at the end), `docs/development_status.md` (last sections), `docs/operational-time-tou-api-contract.md` (sections 9 to 12), `docs/operational-time-tou-data-model.md` (sections 11 to 13) and `docs/wsl2-ubuntu-setup-and-testing-manual.md`. Do not edit anything yet.
4. Re-verify the pure baseline read-only and report real numbers. Expected with a stand-in runner and Node: `node --test "src/**/*.test.ts"` = 336 pass; strict `tsc -p tsconfig.lib.json` clean; `node scripts/gen-docs.ts --check`, `python -m scripts.export_frontend_contract --check` and `python -m scripts.db_grants --check` up to date; Alembic head file `0028_tou_assignment_history.py`; the two `frontend_implementation_plan.md` copies identical; backend unit tests with a stand-in runner about 895 passed across 67 files with one known failure (`tests/unit/test_c10_loss.py`, a sandbox limit). With real tools, run the full suites instead.
5. Then:
   (a) **If the owner has pasted verification output**, diagnose and fix those failures first (order: migrations, integration tests, API code, lint/type, frontend). Deliver a fixed zip named `bpms-phase11-fix21-b8-wsl2-fix1.zip` (or the next number) and stop.
   (b) **If not**, ask the owner ONE question: should you wait for their Ubuntu/WSL2 results (recommended: five tasks and three migrations are stacked on unverified code), or proceed with B9 (extra PBS scope, D-04) or B10 (delegated administration, D-05) knowing the stack is unverified? Do not start either without the answer.
