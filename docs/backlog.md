# Backlog - features not built (BPMS)

> **2026-12-09: every BLOCKED-by-decision item here is decided in `docs/decisions.md` (BUILD or DECLINED). That register wins over the statuses below.**

Created 2026-11-07 from an audit of the master brief, the project's own limitation lists and the code.
Status values: **TODO**, **WRITTEN** (code exists, never run against its real dependencies), **VERIFIED** (the user ran it and pasted output), **BLOCKED** (needs a business decision or real data), **DECLINED** (deliberately not built; reason given).
This file is the single list of open work; update the Status column in the same change that touches the item.

## Classification key (added 2026-11-26)
CV complete and verified | IMPLEMENTED BUT NOT VERIFIED | PARTIALLY IMPLEMENTED | NOT IMPLEMENTED | BLOCKED BY BUSINESS DECISION | BLOCKED BY EXTERNAL DATA OR INFRASTRUCTURE. Per-item classes are in `docs/implementation_inventory.md`; C10 is now **PARTIALLY IMPLEMENTED (backend written, unverified; frontend/reports pending)** (business approved Demand = Local Generation + Received + Load Shed + Loss on 2026-11-25; granularity and demand_mw role still to confirm).

## Build order (each step ends with: what was verified here vs only written)

| Step | Items | Why this order |
|------|-------|----------------|
| S1 | H1 H2 H3 | hygiene and docs; no behaviour risk - **written 2026-11-07** |
| S2 | F5 F6 (F7 next) | maintenance job (retention/purge): protects a long-running single server - **written 2026-11-07** |
| S3 | B1 B2 | forced password change and lockout: closes the main authentication gaps - **written 2026-11-07** |
| S4 | F1 F2 F3 F4 | least-privilege DB role, backup/restore, Docker images and full compose stack - **written 2026-11-07** |
| S4b | F7 | orphan model-artifact cleanup - **written 2026-11-07** |
| S5 | C1 C2 | prediction intervals and data-entry latency - **both written 2026-11-07** |
| S6 | A1 A2 A3 G2 | accessibility and end-to-end test scaffolding - **written 2026-11-07**; the dashboard overview endpoint (G2) was not started |
| later / decision | C3-C7 D1-D4 E1-E5 G1 G3-G5 B3-B8 | see Status column |

## A. Testing and quality gates

| ID | Item | Status | Notes |
|----|------|--------|-------|
| A1 | `vitest-axe` accessibility tests | **WRITTEN** 2026-11-07 | `src/a11y.test.tsx` (6 screens) + `src/test-a11y.ts`; colour contrast is off in jsdom and covered by A2's real-browser axe; never run |
| A2 | Playwright end-to-end flows (six in the frontend plan, F14) | **PARTLY WRITTEN** 2026-11-07 | scaffold + 4 specs in `frontend/e2e/` (auth, security, forced password change, axe); never run. The six larger business flows still need the demo seed and are not written |
| A3 | Coverage measurement; "five states per screen" audit | **audit VERIFIED here, coverage WRITTEN** 2026-11-07 | `src/lib/stateAudit.test.ts` runs in CI and found/fixed two silent-failure gaps; `npm run test:coverage` configured (guide, no threshold), never run |
| A4 | Responsive check (360/768/1280 px), screen-reader and keyboard walkthrough | TODO | manual, in a browser |
| A5 | OpenAPI-generated types (`npm run gen:api`) diffed against `src/api/types.ts` | TODO | never run |
| A6 | Browser check of the CSP and the nginx example | TODO | |

## B. Security and access

| ID | Item | Status | Notes |
|----|------|--------|-------|
| B1 | Forced password change at first sign-in (`must_change_password`) | **WRITTEN** 2026-11-07 | migration 0015; server-enforced `403 password_change_required` except `/auth/me` and `/auth/change-password` (route audit pins exactly those two); UI redirect to `/profile`. Note: `/meta` is also refused while pending (the UI does not need it there) |
| B2 | Account lockout with backoff | **WRITTEN** 2026-11-07 | `app/core/account_lockout.py` (pure, verified here), per-account columns, generic 401 while locked, admin `POST /users/{id}/unlock`, Users screen badges + Unlock |
| B3 | MFA for administrators | TODO | needs a library and a recovery process |
| B4 | `HttpOnly; SameSite=Strict` refresh cookie | DONE 2026-12-11 (tested on `bpms_test`; not deployed, not clicked through in a browser) | custom header + exact Origin CSRF check, force re-login, cross-tab lock; `docs/reports/b4-refresh-cookie.md` |
| B5 | Hash-chained or off-host audit export | TODO | only if tamper evidence is required; finding 6 |
| B6 | Shared rate-limit store | TODO | only if more than one API process runs |
| B7 | Session list / revoke-device screen | WRITTEN (unverified) | |
| B8 | Self-service "forgot password" | BLOCKED | needs an email channel (E1) |
| B9 | Multiple roles per user | TODO | one role per user today |
| B10 | Artifact planting risk (finding 7) | TODO | operational: restrict the artifact directory to the worker account |

## C. Forecasting and ML

| ID | Item | Status | Notes |
|----|------|--------|-------|
| C1 | Prediction intervals with measured coverage | **WRITTEN** 2026-11-07 | `app/ml/intervals.py` (pure, EXECUTED here on synthetic data: 38 tests, ~35 mutations), forward-in-time coverage, publication rule (>= 3 test folds ...), migration 0016, off by default; live coverage in the accuracy view; never run on real data or PostgreSQL |
| C2 | Data-entry latency in the forecast origin | **WRITTEN** 2026-11-07 | configured value `FORECAST_DATA_LATENCY_HOURS` (default 0 = unchanged); as-of features, purged training labels, origin = newest hour + L, model remembers its L; 42 tests executed here incl. perturbation leakage checks; never run on real data |
| C3 | Holiday features | BLOCKED | needs a reliable calendar source (open decision 9) |
| C4 | Global multi-PBS model | BLOCKED | decide after reviewing real data |
| C5 | Optional statistical model (ETS/SARIMA) | BLOCKED | only if evaluation on real data justifies it |
| C6 | Grid-level and Zone-level forecasting | PARTIAL | Zone forecast (hourly sum of PBS forecasts, C6-R, ZF-1..ZF-4) IMPLEMENTED 2026-12-11: `GET /forecasting/zones[/{id}]`, screen `/forecasting/zones`; daily Zone forecast BLOCKED by ZF-1 (no PBS daily forecast; U-6). Grid-level forecasting not started. |
| C7 | Automatic retraining schedule and drift monitoring | **SPLIT 2026-11-25: C7-1 written, C7-2 and C7-3 written but unverified, C7-4 BLOCKED** (details below) | superseded detail: drift **detection** done: `app/ml/drift.py` (pure, 41 tests executed here, 19 mutations), advisory findings in the accuracy view and panel, configurable `DRIFT_*`; never run on real data/PostgreSQL. **Not built:** a scheduled check that raises a pipeline-status alert (needs a job type + table), and automatic retraining (needs the approved target and business thresholds) |
| C7-1 | Model drift detection (advisory) | **WRITTEN** 2026-11-07 | see C7 note above |
| C7-2 | Scheduled drift checks | **WRITTEN, UNVERIFIED** 2026-11-25 | `DRIFT_CHECK` job, migration 0017 `model_drift_checks`, scheduler, handler; pure parts executed, SQL/worker never run on PostgreSQL |
| C7-3 | Pipeline-status drift monitoring | **WRITTEN, UNVERIFIED** 2026-11-25 | `drift` section + alerts in `/forecasting/status`; Pipeline status card; component tests never run |
| C7-4 | Automatic retraining | **BLOCKED** | needs approved target definition and business acceptance criteria; not authorized |
| C10 | Loss source for the official demand formula | **BLOCKED (business + schema)** 2026-11-25 | no `loss_mw` exists; see docs/business-rules.md |
| C8 | Versioned assignment edits for exact as-of reconstruction | WRITTEN (unverified) | |
| C9 | Measure data-entry latency per PBS from submission timestamps (instead of one configured value) | TODO | needs real data; entries already carry submitted_at |

## D. Anomaly flags

| ID | Item | Status |
|----|------|--------|
| D1 | Notifications | BLOCKED (needs E1) |
| D2 | Threshold tuning on real data | BLOCKED (needs real data) |
| D3 | Weekday/weekend and holiday effects | BLOCKED (needs real data; C3) |
| D4 | Dedicated review permission instead of `entries:approve` | TODO (decision 15 in the handoff) |

## E. Data model and business rules

| ID | Item | Status |
|----|------|--------|
| E1 | Email or other alert channel | TODO (no infrastructure exists) |
| E2 | Effective-dated PBS-to-Zone history | BLOCKED (decision 6) |
| E3 | Mid-day feeder reassignment | DECLINED for now (date-granular by design; documented limitation) |
| E4 | Controlled lookups for division/district/upazila | BLOCKED (needs a verified boundary source) |
| E5 | Automated period close | BLOCKED (needs the business process) |

## F. Operations and deployment

| ID | Item | Status | Notes |
|----|------|--------|-------|
| F1 | Least-privilege database role (script, not just prose) | **WRITTEN** 2026-11-07 | `scripts/db_grants.py` (matrix, generator, `--apply/--verify/--check`), `deploy/postgres/app_role_grants.sql`; 20 unit tests verified here; live behaviour test is opt-in and never run |
| F2 | Backup and restore procedure | **WRITTEN** 2026-11-07 | `deploy/backup/{backup,restore-check}.{ps1,sh}` + docs; bash refusal paths exercised here, nothing run against a database; no WAL/PITR |
| F3 | Dockerfiles for API, worker, frontend | **WRITTEN** 2026-11-07 | never built (no Docker here); nginx config + CSP in report-only mode |
| F4 | Full compose stack (db + api + worker + frontend) | **WRITTEN** 2026-11-07 | opt-in `--profile stack`; parsed with js-yaml here, never run |
| F5 | Maintenance job: purge expired refresh tokens, old finished jobs, stale worker rows | **WRITTEN** 2026-11-07 | migration 0014, `MAINTENANCE` job, `app/jobs/retention.py` (pure, verified here), `app/features/maintenance/purge.py`; 11 integration tests written, never run |
| F6 | Retention for `power_forecasts` | **WRITTEN** 2026-11-07 | `FORECAST_RETENTION_DAYS` (0 = keep, the default; floor 30); batched deletes; partitioning is still an option if volumes demand it |
| F7 | Orphan model-artifact cleanup | **WRITTEN** 2026-11-07 | `app/ml/artifact_cleanup.py` (planning + filesystem helpers executed here on real temp dirs: 33 tests, mutation-checked), wired into MAINTENANCE; report-only unless `ORPHAN_ARTIFACT_DAYS` >= 7; 5 integration tests written, never run |
| F8 | Metrics export (Prometheus/OpenTelemetry) | WRITTEN (unverified; Prometheus only) | |
| F9 | Supervised Windows service setup (tested) | BLOCKED (target OS undecided) | NSSM example only |

## G. Frontend and reporting extras

| ID | Item | Status |
|----|------|--------|
| G1 | PDF and Excel export | TODO (CSV only) |
| G2 | Dashboard overview endpoint (B5 in the frontend plan) | TODO |
| G3 | Server-side spatial filtering (`ST_DWithin`) | WRITTEN (API only, unverified) |
| G4 | Offline map tiles | BLOCKED (decision 12) |
| G5 | Bangla localisation | BLOCKED (not in the brief; confirm demand) |

## H. Project hygiene

| ID | Item | Status | Notes |
|----|------|--------|-------|
| H1 | `app_env` removed from Settings | **WRITTEN** 2026-11-07 | guard test in `tests/unit/test_no_app_env_setting.py` |
| H2 | Stale docs refreshed (ml-pipeline anomaly section, frontend plan currency note, security findings 3/4/8) | **WRITTEN** 2026-11-07 | |
| H3 | This backlog | **WRITTEN** 2026-11-07 | |
| H4 | `git init`, baseline commit, commit policy | TODO (user) | |
| H5 | Commit `package-lock.json` and `uv.lock` | TODO (user) | CI refuses to run without the npm lockfile |
| H6 | mypy: 18 SQLAlchemy `Select` annotation errors | TODO | needs the installed SQLAlchemy version |
| H7 | ruff: 90 findings; format 174 files | TODO (user runs `--fix`/`format`) | |
| H8 | Dev-tooling majors (vitest 5, vite 8), `minimatch` fix | TODO | |
| H9 | `pandas-stubs` instead of the mypy ignore | TODO | |


## Status update 2026-11-26
- C10: backend + frontend written; backend verified by the user's pytest (821 passed incl. migration 0018). Official target row and anomaly-scan loss still open.
- G2: WRITTEN (endpoint, 1 integration test, dashboard switched to it); not yet run on PostgreSQL / Vitest.
- D4: WRITTEN (migration 0019, router, service, frontend, 2 integration tests); not yet run on PostgreSQL / Vitest.

## Phase 5 status 2026-11-27 (WRITTEN, unverified)
B7, C8, G1, G3 (API only), F8 written. B9 not approved. See docs/development_status.md.

## DEM-1 status 2026-12-10
DEM-1 (derived, read-only `demand_mw`): IMPLEMENTED and VERIFIED on `bpms_test` (migration 0037; full backend suite 1467 passed; frontend checks green except the known `.gitignore` test). Applied to dev `bpms` 0036 -> 0037 with owner approval; grants verified. Report: `docs/reports/dem1-derived-demand.md`.

## DEM-1 follow-up status 2026-12-10 (targets and anomaly scan)
DONE and VERIFIED on `bpms_test`: DEM-1c (no target may read `demand_mw`: create/edit/approve 422, training 409, dataset build refused),
DEM-1d (official target spec, `scripts/ml_targets.py`, form preset; DEMO seed target uses it), ANOM-1 (migration 0038, `loss_mw` scanned,
`demand_mw` not, zero runs of load shed/loss not FLAT_RUN). Dev `bpms`: 0037 -> 0038 applied with owner approval, grants verified;
`OFFICIAL-demand` id 3 created as DRAFT and DEMO id 2 edited to the official formula (both audited, `cli:ml_targets`, acting as user 10;
no measurement touched). OPEN: SUPER_ADMIN approval of `OFFICIAL-demand` (a different user from its creator only when `TARGET_APPROVAL_REQUIRE_DISTINCT_USER=true`; the default is false), holiday coverage (D-07),
loss values for the training window. C10 line above: "Official target row and anomaly-scan loss" are now done except the approval.
