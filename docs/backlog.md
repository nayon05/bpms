# Backlog - open and finished work (BPMS)

Rewritten 2026-12-11 against the code, the test suites and the decision register. The 2026-11-07 version (and its dated status
notes) is in git history; every status below was re-checked, not copied.

- **Decisions:** `docs/decisions.md` (BPMS-DEC-002) wins over anything here. A DECLINED item is not open work.
- **This file is the single list of open work.** Update the Status column in the same change that touches an item.
- **Evidence baseline (2026-12-11, assistant, WSL2, PostgreSQL 16.16, throwaway `bpms_test`):** backend `ruff format --check`,
  `ruff check`, `mypy app` clean; full backend suite 2076 passed, 0 failed (`test_least_privilege_role.py` excluded: needs the
  `postgres` admin login); frontend typecheck, lint, `test:core` 439, `test:ui` 386, build, bundle 159.7 kB of 250 kB, contract and
  docs checks all pass; Playwright in Chromium 25 passed, 2 skipped (expiry needs a 1-minute token, headers need nginx).
- **GitHub CI has not run on any of this:** branch `feature/user-manuals` is not pushed.

Status values: **OPEN** (work to do, no decision needed) | **BLOCKED** (needs a decision, real data or an operator action; the
blocker is named) | **VERIFIED** (run on `bpms_test` or in a browser; never yet on production or real data unless stated) |
**WRITTEN** (code exists, not run against its real dependencies) | **DECLINED** (decision ID given).

## 1. Open work, in a sensible order

| # | Item | Status | What it needs / next step |
|---|------|--------|---------------------------|
| 1 | Push the branch and get GitHub CI green | OPEN | owner authorises the push; CI now also runs `ruff format --check` |
| 2 | Dev database operational setup (`bpms`) | BLOCKED (operator) | Super Admin in the app: assign operational schedules (0 today: every entry write is refused with 409 `operational_schedule_missing`), TOU assignments (0), declare holiday coverage (0: all training refused, D-07) |
| 3 | Official demand target on dev | BLOCKED (operator) | dev has only `DEMO-synthetic-demand` (APPROVED); the `OFFICIAL-demand` DRAFT recorded earlier as id 3 is **not present**: re-create with `scripts/ml_targets.py official`, then a SUPER_ADMIN approves it in the app |
| 4 | First real training, promotion and forecasts | BLOCKED (data) | after 2 and 3; needs loss values for the training window; promotion criteria #10 |
| 5 | Feeder-based forecasting (Grid, PBS, Zone, BREB = feeder sums) | IMPLEMENTED; awaits real data | revisions 1 and 2 (owner-approved 2026-12-11, GF-1..GF-15) IMPLEMENTED and verified on `bpms_test` with synthetic data only; migrations 0040 and 0041 applied to dev `bpms` 2026-12-11 (grants verified); remaining: approve the official target, declare holiday coverage, train and promote feeder models on real history (`docs/reports/gf-feeder-forecasting-plan.md` section 11) |
| 6 | Daily Zone forecast | BLOCKED (ZF-1) | no PBS daily forecast exists and hourly MW may not be added up (U-6); needs a daily PBS forecast or an owner definition |
| 7 | Role stages R3-R6 | BLOCKED (decision) | no scope recorded anywhere (only trace: "until R4" in `auth/schemas.py:37`) |
| 8 | Six larger end-to-end business flows (frontend plan F14) | OPEN | write against the demo seed (`seed_demo`, never run yet) |
| 9 | Production install on Ubuntu 24.04 (D-09) | OPEN (operator) | systemd units pass `systemd-analyze verify`; nginx site passes `nginx -t` on nginx 1.24.0 with substituted paths and serves HTTP/2 (2026-12-11); never installed on a real server |
| 10 | Workers as real processes | OPEN | `python -m workers.main` never run as a long-lived process (handlers are covered by integration tests) |
| 11 | Backup and restore | OPEN | `deploy/backup/*` never run against a database; no WAL/PITR |
| 12 | Enforce the Content-Security-Policy | OPEN | still `Content-Security-Policy-Report-Only` (`frontend/nginx/security-headers.conf`); check reports in a browser first (A6) |
| 13 | `backend/users.txt` in git history | BLOCKED (owner) | untracked and ignored now; removing it needs a history rewrite (owner approval) and rotation of anything it contained |
| 14 | Order-dependent integration test | OPEN | `test_report_viewer_access.py::test_a_reb_viewer_reads_only_granted_pbs_and_a_revocation_applies_on_the_next_request` fails in some file orders, also before the 2026-12-11 changes; passes in the full-suite order |
| 15 | SQLAlchemy 2.1 deprecation | OPEN | `auth/sessions.py:40` uses `Result.tuples()` |
| 16 | Least-privilege role tests and CLI | OPEN | `test_least_privilege_role.py` (23 passed 2026-12-08) needs `TEST_DB_ADMIN_URL`; `db_grants --apply/--verify` wrappers never run as commands |
| 17 | Manual browser checks | OPEN | A4 responsive and screen-reader walkthrough, A5 `gen:api` diff, A6 CSP |
| 18 | Tooling | OPEN | H8 dev-tooling majors (vite 5 -> 8, vitest 2 -> 5) and open Dependabot PRs (not checked: no `gh` here); H9 `pandas-stubs` instead of the mypy ignore |
| 19 | Per-PBS data-entry latency (C9), anomaly threshold tuning (D2), weekday/holiday effects in anomaly flags (D3) | BLOCKED (real data) | measure, never tune on synthetic data |
| 20 | Hourly entry redesign (HE-1): transposed form, Zone-first for REB, Grid-first for PBS users, Missing data Enter link | DONE (steps 1-5 VERIFIED; owner try-out on dev pending) | plan `docs/reports/hourly-entry-redesign-plan.md`; backend summary + filters, pure logic, the new page, the Missing data Enter link, Playwright `hourly-entry.spec.ts` (4 passed in a real browser); dev `bpms` needs operational schedules assigned before the page can be used there |

## 2. Everything else, by area

### A. Testing and quality gates

| ID | Item | Status | Evidence / notes |
|----|------|--------|------------------|
| A1 | `vitest-axe` accessibility tests | VERIFIED | `src/a11y.test.tsx` in `test:ui` (386 passed) |
| A2 | Playwright end-to-end | VERIFIED (partly) | 7 spec files, 25 passed in Chromium 2026-12-11; the six F14 business flows are open (section 1, #8) |
| A3 | State audit; coverage | VERIFIED / guide only | `src/lib/stateAudit.test.ts` in `test:core`; coverage runs in CI as a guide, no threshold |
| A4-A6 | Responsive, screen reader, `gen:api`, CSP in a browser | OPEN | section 1, #17 |

### B. Security and access

| ID | Item | Status | Evidence / notes |
|----|------|--------|------------------|
| B1 | Forced password change | VERIFIED | `test_password_change_and_lockout.py`; e2e `forced-password-change.spec.ts` |
| B2 | Account lockout | VERIFIED | `test_password_change_and_lockout.py` |
| B3 | MFA | DECLINED (B3) | |
| B4 | HttpOnly refresh cookie + CSRF | VERIFIED | `test_refresh_cookie.py`; e2e `auth`, `b4-cookie` in two real tabs; not deployed |
| B5 | Hash-chained audit export | DECLINED (B5) | |
| B6 | Shared rate-limit store | DECLINED (B6) | one API process |
| B7 | Session list / revoke other devices | VERIFIED | `test_sessions_api.py` |
| B8 | Forgot password by email | DECLINED (D1/E1) | |
| B9 | Multiple roles per user | DECLINED (B9) | |
| B10 | Artifact directory restricted to the worker | WRITTEN | D-09 accounts (`bpms-worker` alone writes, `bpms-api` reads via group); applies on install (#9) |
| R1, R2 | Seven roles, BREB organisation, REB account administration | VERIFIED | migration 0039; `test_reb_user_admin.py` |
| R3-R6 | Later role stages | BLOCKED | section 1, #7 |
| D-04 | Report viewer PBS grants | VERIFIED | `test_report_viewer_access.py` (see #14) |
| D-05 | PBS admin delegation matrix | VERIFIED | `docs/reports/d05-admin-delegation.md` |

### C. Forecasting and ML

| ID | Item | Status | Evidence / notes |
|----|------|--------|------------------|
| C1 | Prediction intervals | VERIFIED (synthetic) | `test_forecast_intervals.py`, `tests/unit/test_intervals.py`; off by default |
| C2 | Data-entry latency | VERIFIED (synthetic) | `tests/unit/test_latency.py`; C9 open (real data) |
| C3 | Holiday feature (D-07) | VERIFIED | `test_holiday_coverage.py`; dev has no coverage declared (#2) |
| C4 | Global multi-PBS model | DECLINED (C4) | |
| C5 | ETS/SARIMA | DECLINED (C5) | |
| C6 | Zone forecast | VERIFIED (hourly) | `test_zone_forecast_api.py`, `test_zone_forecast_logic.py`, e2e `zone-forecast.spec.ts`; daily BLOCKED (ZF-1, #6); Grid BLOCKED (#5) |
| C7-1..3 | Drift detection, scheduled checks, status monitoring | VERIFIED | `test_drift_check.py`, `test_drift*.py`; alert only (C7-4) |
| C7-4 | Automatic retraining | DECLINED (C7-4) | |
| C8 | As-of assignment reconstruction | VERIFIED | `test_dataset_extraction.py` (`test_c8_*`) |
| C9 | Per-PBS latency measurement | BLOCKED (real data) | #19 |
| C10 / DEM-1 | Loss in the official demand formula; derived read-only `demand_mw` | VERIFIED | migrations 0018, 0037, 0038; `test_loss_mw.py`, `test_demand_derived.py` |
| Targets | Official target approved on dev | BLOCKED (operator) | #3 |

### D. Anomaly flags

| ID | Item | Status | Evidence / notes |
|----|------|--------|------------------|
| D1 | Notifications | VERIFIED (in-app) | top-bar bell from live data; email/SMS DECLINED (D1/E1) |
| D2 | Threshold tuning | BLOCKED (real data) | #19 |
| D3 | Weekday/holiday effects | BLOCKED (real data) | #19 |
| D4 | `anomalies:review` permission | VERIFIED | `test_anomalies_api.py` |
| U-8 | Versioned flat-run threshold | VERIFIED | `docs/reports/u8-flat-run-threshold.md` |

### E. Data model and business rules

| ID | Item | Status | Evidence / notes |
|----|------|--------|------------------|
| E1 | Email or other alert channel | DECLINED (D1/E1) | |
| E2 | Effective-dated PBS-to-Zone history | DECLINED | PBS never moves Zone |
| E3 | Mid-day feeder reassignment | DECLINED | date-granular by design |
| E4 | Controlled division/district/upazila lookups | BLOCKED (data) | needs a verified boundary source |
| E5 | Automated period close | DECLINED | |
| Task 10 | Operational time, TOU, GATE (15/30/60-minute periods) | VERIFIED | stages 10a-10f, `test_gate_end_to_end_api.py`; not clicked through in a browser |

### F. Operations and deployment

| ID | Item | Status | Evidence / notes |
|----|------|--------|------------------|
| F1 | Least-privilege database role | VERIFIED (functions) | #16 for the CLI and opt-in module |
| F2 | Backup and restore | WRITTEN | #11 |
| F3, F4 | Docker images, compose stack | VERIFIED | `docker compose --profile stack` run 2026-12-11; e2e passed against it |
| F5-F7 | Maintenance purge, forecast retention, orphan artifact cleanup | VERIFIED | `test_maintenance.py` |
| F8 | Prometheus metrics | VERIFIED | `test_metrics_endpoint.py` |
| F9 | Windows service | DECLINED (D-09) | production is Ubuntu 24.04 with systemd |
| D-09 | systemd units and nginx site | WRITTEN | #9 |

### G. Frontend and reporting

| ID | Item | Status | Evidence / notes |
|----|------|--------|------------------|
| G1 | PDF and Excel export | VERIFIED | `test_report_export_api.py`; typed with `types-openpyxl` / `types-reportlab` |
| G2 | Dashboard overview endpoint | VERIFIED | `test_forecast_api.py::test_overview_matches_the_three_endpoints_and_respects_scope` |
| G3 | Server-side spatial filtering | VERIFIED | `test_spatial_filter.py` |
| G4 | Offline map tiles | DECLINED (#12/G4) | |
| G5 | Bangla | DECLINED (G5) | |
| Help | Role user manuals | VERIFIED | `npm run check:manuals`; e2e `help.spec.ts` |

### H. Project hygiene

| ID | Item | Status | Evidence / notes |
|----|------|--------|------------------|
| H1-H3 | `app_env` removed; docs refreshed; this backlog | DONE | rewritten 2026-12-11 |
| H4, H5 | Git repository; lockfiles committed | DONE | `package-lock.json` and `uv.lock` tracked |
| H6, H7 | mypy and ruff clean; one-off format | DONE | commits `f4322ec`, `263804f`, `7c0a0f1`, `50a6aa5`, `145f8a8`; migrations 0001-0039 frozen (format-excluded, lint-ignored) |
| H8 | Dev-tooling majors, Dependabot PRs | OPEN | #18 |
| H9 | `pandas-stubs` | OPEN | #18 |
