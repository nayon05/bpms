# D-07: forecasting uses the central holiday calendar

Status: IMPLEMENTED and VERIFIED on `bpms_test` (WSL2, PostgreSQL 16.16) by the assistant, 2026-12-09.
With the owner's approval, migration 0033 was also applied to the dev database `bpms` (0032 -> 0033) with runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved; `bpms_app` password untouched).

## Owner decisions (2026-12-09)
1. One feature: `target_is_holiday` for the Asia/Dhaka date of the target interval.
2. **Declared coverage:** a Super Admin declares (versioned, audited) the date range for which the calendar is complete. A date
   outside it is UNKNOWN: training and holiday-aware forecasts that need it fail with a clear reason; it is never treated as
   "no holiday".
3. Training pins the calendar revision and coverage in force at the dataset extraction instant; each forecast uses the newest
   ones at the forecast moment and records them.
4. Models trained before D-07 keep working unchanged; only newly trained models get the feature.

## Behaviour change to know about
**Every new training run now fails** with `HolidayCoverageError` (not retried) until a Super Admin declares coverage that
includes the run's history, e.g. "Training needs the holiday calendar for 2026-09-30 to 2026-12-08 (70 uncovered day(s)), but
the declared coverage is nothing...". Coverage is declared on the Training runs page ("Holiday calendar for forecasting") or via
`POST /api/v1/holiday-coverage/versions`. The holidays themselves are still entered through the TOU holiday API
(`/tou-holidays`); the TOU administration screens are not built yet. The official holiday source (U-9) is still to be named.
A run with too little history still fails with the history error first (coverage could not fix it).

## How it works
- Pure: `app/ml/holidays.py` (`HolidayContext`, `holiday_flags` = 1 / 0 / NaN outside coverage, `require_covered`);
  `build_features(..., holidays=)` adds the column only when given (otherwise exactly the pre-D-07 features);
  `fit_final_model` / `predict_with` / `fit_predict` take an explicit column list; `evaluate_series` and `train_candidate`
  check coverage before the first fit; `forecast_from_series` checks the forecast rows.
  `checked_feature_columns` accepts only the two known feature sets (a missing list = pre-D-07 base set).
- The flag reads only the target timestamp and the pinned calendar, never series values (perturbation test).
- Both estimators (`hist_gbr`, `xgboost`) accept NaN silently, which is why the explicit coverage checks exist.
- DB: migration 0033: `holiday_coverage_versions` (immutable, gapless, `effective_from` stamped by the database, both dates or
  neither); `power_forecasts.holiday_calendar_revision` / `holiday_coverage_version` (both or neither). Runtime grants SELECT, INSERT.
- `app/features/holiday_coverage/` (`context_at(db, at, tz)`: revision written at or before `at`, coverage effective at or
  before `at`); API `GET /holiday-coverage` (`schedules:read`), `POST /holiday-coverage/versions` (`schedules:manage` AND the
  SUPER_ADMIN role; 409 `nothing_to_change`; audited `holiday_coverage.change`).
- Worker: training stores `feature_spec.holidays` and puts it in the `model.train_completed` audit; the evaluation report has a
  `holidays` block (revision, coverage, holiday days in history, holiday test points) and an honest limitation note. Forecasts of
  holiday-aware models record the pin on every row and in the job result; `/forecasts` responses return it.
- Frontend: `HolidayCoverageCard` on the Training runs page (warning while nothing is declared; Super Admin form; history).

## Evidence (2026-12-09)
- Backend: full suite 1361 passed, 0 failed (least-privilege module excluded as before). New: 11 unit (`test_ml_holidays.py`),
  6 integration (`test_holiday_coverage.py`); the end-to-end worker test now checks the pins at training and at forecast time
  (a holiday added after training is used by the next forecast). Migration up/down/up passes.
- Mutation testing: 20 backend mutants, 19 killed; the survivor is the final-fit coverage check in `train_candidate`, made
  redundant by the identical check in evaluation, which always runs first. Frontend 6 mutants, all killed (after adding page tests).
- Frontend: typecheck and lint clean; Vitest 278; node core 361 pass / 1 pre-existing (`repoHygiene`); build 150.5 kB gzip.
- mypy: the 9 pre-existing errors only.

## Limits (honest)
- With 3 to 12 months of history a model sees only a few holidays; the evaluation reports how many and does not validate the
  holiday effect separately.
- The holiday-aware model has NOT been compared with the old feature set on real data; promotion still goes through the
  existing gate (against the seasonal baseline).

## Owner items
- Done (owner-approved, 2026-12-09):
  - `bpms` upgraded from 0032 to 0033 as the owner role;
  - grants re-applied without `APP_DB_PASSWORD`;
  - `--verify` passes;
  - a smoke test as `bpms_app` found calendar revision 0, no holidays and no coverage declared (so training on `bpms` fails until coverage is declared), the guard trigger, both forecast pin columns, and SELECT and INSERT only;
  - the 9851 entries are untouched; there are 0 models.
- Name the official holiday source and owner (U-9), enter the holidays, then declare coverage.
