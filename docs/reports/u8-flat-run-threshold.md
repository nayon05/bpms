# U-8: flat-run anomaly detection by elapsed time

Date: 2026-12-09. Environment: WSL2 Ubuntu 24.04.5, PostgreSQL 16.16 (port 5434, `bpms_test`), Node 22.23. No secret values appear here.

## Outcome
COMPLETE. U-8 is implemented for the only supported profile (60-minute periods).

Owner decisions taken for this task (2026-12-09):
- the default threshold is 24 hours;
- the threshold is managed by the Super Admin and versioned, like the grace period.

Bounds: 1 hour to 7 days.

## Gap audit that led to this task
Approved decisions with no or partial implementation (checked against the code, 2026-12-09):

| Decision | State |
|---|---|
| U-8 | Not implemented. **Done in this task.** |
| D-02 | Partial: per-target statuses, but no default, no policy version, no exclusion audit. (Done later the same day: `docs/reports/d02-eligibility-policy.md`.) |
| D-04 | Not implemented. |
| D-05 | Partial: fixed rules only. |
| D-07 | Not implemented. |
| D-09 | Not implemented. |
| GATE (B2-B4) | Not implemented. |
| TOU admin screens and TOU reports | Not implemented. |

Already done: D-06, D-08, D-10 and the demand formula (C10). `CLAUDE.md` §6 wrongly said there was no `loss_mw` column and is corrected.

## What changed
| Area | Change |
|---|---|
| Detector `app/ml/anomaly.py` | `flat_run_hours` replaced by `flat_run_minutes` (elapsed time, from the first period start to the last period end). A run needs ceil(threshold / 60) readings and never fewer than 2. A missing period still ends a run. `detail` gains `elapsed_minutes` and `threshold_minutes`; `hours` is kept. `DETECTOR_VERSION` is unchanged because the default output is identical. |
| Scan `app/ml/anomaly_scan.py`, `features/anomalies/scan.py` | Uses the version in force at the scan instant. Records `flat_run_minutes` and `flat_run_config_version` in every flag's `parameters` and in the scan audit. A run is reported when its threshold-reaching slot falls inside the report window, not its start, so thresholds longer than the 3-day lookback still fire. This only adds flags: a run that starts in the window also reaches the threshold in it. |
| Pure rules `app/shared/flat_run_config.py` | Bounds and default; the version in force; new-version rules (future-only, after every other version, a real change); cancellation rule. |
| Migration `0029_anomaly_flat_run_versions` | Table with CHECK 60-10080 and unique version and start. Guard trigger: immutable, future-only, ordered, the baseline is never deleted. Baseline version 1 = 1440 min. Permission `anomalies:configure` granted to SUPER_ADMIN. `anomaly_detections` is not changed. |
| API | `GET /anomaly-settings/flat-run`, `POST .../versions`, `DELETE .../versions/{id}`. Every route needs the permission AND the SUPER_ADMIN role. Changes are audited and serialised by advisory lock 20261209. |
| Grants | `anomaly_flat_run_versions`: SELECT, INSERT, DELETE. `deploy/postgres/app_role_grants.sql` regenerated (one line added). |
| Frontend | `lib/flatRun.ts`, which reuses grace's time and reason checks. `FlatRunCard` on the Data flags page, shown only to a Super Admin. API types and endpoints. Contract regenerated with the permission and three limits. |
| Policy pins | `anomalies:configure` added to the SUPER_ADMIN-only lists in `test_permissions.py` and `test_route_security.py` (deliberate). |

## Verification (real outputs)
| Check | Result |
|---|---|
| Backend full suite (`--deselect` least-privilege module) | **1273 passed, 0 failed** (was 1243; +30 new) |
| `test_migrations.py` (0029 up/down/up, ORM equals DB columns) | 2 passed |
| New integration file `test_flat_run_threshold.py` | 6 passed: baseline, roles (including a custom role holding the permission), schedule/cancel/audit, bounds/past/conflict/no-op/no-PBS-field, DB guard without the API, scan uses and records the version |
| mypy `app` | 9 errors, all the known baseline in `reports/export.py` and `audit/repository.py`; none new |
| ruff, touched files | 5 findings vs 8 at HEAD; the one new I001 was fixed; new files clean |
| `db_grants --check`, `export_frontend_contract` / `check:contract`, `check:docs` | up to date |
| Frontend typecheck, lint, build, `check:bundle` | pass (149.4 kB of 250 kB) |
| Vitest (`npm test` UI part) | pass, including 4 new `FlatRunCard` tests and 2 new page tests |
| `node --test` core | 340 pass, **1 fail, pre-existing**: `repoHygiene.test.ts` expects `.gitignore` to list `playwright-report/`, `test-results/` and `coverage/`. HEAD's `.gitignore` already lacks them (Stage 0, S4). Not touched: owner's file. |

## Mutation testing
**15 killed, 2 equivalent, 0 surviving.**

Killed:
- minimum readings 2 changed to 1;
- ceil changed to floor;
- `>=` changed to `>` on the run length;
- parameter lower bound;
- reporting by start instead of by threshold-reaching slot;
- future-only `<=` changed to `<`;
- `may_cancel` `>` changed to `>=`;
- maximum bound;
- ordering `<=` changed to `<`;
- the role check in `rules.py`;
- the role check in each of the three service functions (one gap found and closed by a new test);
- the scan ignoring the configured version;
- the DB CHECK bound.

Equivalent:
- **trigger `>=` changed to `>` on `effective_from`:** an equal time is refused by `uq_flat_run_effective_from` anyway;
- **`version_no = 1` dropped from the delete guard:** the baseline is already in force since 2000.

Migration mutants were run with `test_migrations` first, so the mutated trigger was really installed. The real 0029 was restored and re-applied afterwards.

## Decisions made here (technical; tell me if you want them changed)
- **Which version a scan uses:** the version in force at the scan instant, not at the run's end. A flag records exactly which threshold produced it. A change never removes or edits an existing flag.
- **What "elapsed time" means:** from the first period's start to the last period's end, so 24 h is still 24 hourly readings. A threshold that isn't a whole number of hours rounds up to whole periods; for example, 90 min needs 2 readings (120 min).
- **Where the coded exceptions live:** two small coded-error classes live in `anomalies/rules.py` instead of importing them from the schedules feature, to avoid a cross-feature dependency.
- `app/ml/quality.py` still reports `flat_runs_ge_24h` as a dataset-quality statistic. That's separate from U-8 flags and is unchanged.

## Not verified
- The least-privilege module: the `postgres` admin login is refused (open from Stage 2).
- Applying 0029 to the development database `bpms`, and re-applying runtime grants there (`alembic upgrade head`, then `python -m scripts.db_grants --apply` and `--verify`). Not done: it changes your dev database.
- A real worker process and the card in a browser.

## Remaining work
1. Owner: apply 0029 to `bpms` and re-apply grants (commands above). Fix the test admin password. Decide S4 (`.gitignore`).
2. Next unimplemented decisions, in suggested order: D-02 (dataset policy), D-07 (holidays in forecasting; needs the official holiday source, U-9), D-04 (viewer PBS scope; authorization), D-05, D-09, then GATE and the TOU screens.
