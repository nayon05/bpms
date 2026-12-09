# Implementation inventory (Phase 0) - snapshot bpms-phase11-fix17

> **2026-12-09: every BLOCKED-by-decision item here is decided in `docs/decisions.md` (BUILD or DECLINED). That register wins over the statuses below.**

Written 2026-11-26. Classes: **CV** complete and verified (user pasted output) | **INV** implemented, not verified | **PART** partially implemented | **NI** not implemented | **BBD** blocked by business decision | **BEI** blocked by external data/infrastructure.

## Evidence base
- User-run, 2026-11-26 (verify-all.ps1, Windows, PostgreSQL 18.1): backend pytest 804 passed / 1 skipped; pip-audit clean; frontend typecheck, lint, 210 Vitest, build, bundle 145 kB gzip, contract/docs checks, npm audit pass. ruff check (110), ruff format (205 files), mypy (20 errors) FAILED; mypy-fixes.patch delivered, not yet re-run by the user.
- Re-run in this authoring environment (no network, no PostgreSQL, no Docker, no browser, no pytest, no @types/node): `node --test "src/**/*.test.ts"` 305/305 pass; `export_frontend_contract --check` and `gen-docs --check` up to date. Strict `tsc` could not run (TS2688, no @types/node). Backend unit tests NOT RUN here.
- Not a git repository; no `uv.lock`; no `package-lock.json` in the zip (user's machine has one).

## Inventory
| Area | Item | Class | Note |
|---|---|---|---|
| Backend | Migrations 0001-0017, API (auth, master data, entries, reports, forecasting, users, audit, anomalies, meta) | CV | integration suite ran on real PostgreSQL |
| Backend | Drift checks (C7-2/3), intervals (C1), latency (C2), lockout/forced change (B1/B2), maintenance (F5-F7) | CV (by the 804-test run) | not exercised on real data |
| Quality | ruff, ruff format, mypy | PART | failing; patch for mypy unrun |
| Frontend | All screens, 210 Vitest | CV | |
| Frontend | A1 vitest-axe, A3 coverage | INV | a11y test file exists; coverage never run |
| E2E | Playwright: 4 specs (auth, security, forced change, axe) | INV | never executed; six business flows NI |
| Infra | seed_demo, worker as own process, XGBoost path | IMPLEMENTED, NEVER RUN | |
| Infra | Dockerfiles, compose `stack` profile, nginx/CSP, backup/restore, least-privilege role | IMPLEMENTED, NEVER RUN | |
| Infra | CI workflow | IMPLEMENTED, NEVER RUN | |
| C10 | Official demand formula incl. Loss | **NI** | no `loss_mw` anywhere; formula approved by business 2026-11-25; feeder-hour granularity and derived-vs-entered `demand_mw` still to be confirmed |
| G2 | Dashboard overview endpoint | NI | |
| D4 | Dedicated anomaly-review permission | NI | reuses `entries:approve` |
| B7 | Session list/revoke UI | NI | |
| B9 | Multiple roles per user | NI | one role per user |
| C8 | Versioned assignment edits | NI | |
| E2 | PBS-to-Zone history | BBD | decision 6 (default: frozen after measurements) |
| E4 | Geography lookups | BEI | needs verified boundary source |
| E5 | Period close | BBD | needs business process (LOCKED status exists per entry) |
| G1 | PDF/Excel export | NI | CSV only |
| G3 | ST_DWithin filtering | NI | |
| F8 | Metrics export | NI | |
| C7-4 | Auto retraining | BBD | explicitly not authorized |
| C9 | Per-PBS latency | BEI | needs real data |
| D1/E1 | Notifications / email channel | NI / BEI | no SMTP infrastructure or recipient policy |
| D2 | Anomaly threshold config | NI (config UI) | tuning on real data BEI |
| C3 | Holiday calendar | BEI | interface + fixtures possible |
| F9 | Windows service | BBD | target OS undecided (user runs Windows) |
| G4 | Offline tiles | BBD | decision 12 |
| C4/C5/C6/G5 | Global model, ETS/SARIMA, Grid/Zone forecast, Bangla | BBD | not to be built without scope |
