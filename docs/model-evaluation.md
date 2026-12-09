# Model evaluation (Phase 8 methodology)

**There are NO real evaluation results yet.** The pipeline has only been run on synthetic series to prove that it is
leakage-safe, chronological, deterministic and honest about missing data. Synthetic numbers say nothing about real-data
accuracy, and nothing in this repository may be described as "accurate" until a run on REAL, approved data is recorded
in section 5.

## 1. Problem and models
Forecast PBS-level demand for horizons 1..24 hours. One model per PBS, trained on stacked (origin, horizon) rows with the
horizon as a feature (direct strategy). Candidate: gradient boosting (`hist_gbr` = scikit-learn, verified in the
authoring sandbox; `xgboost` = mandated primary candidate, wired but NOT tested there). Baselines: `seasonal_day` (value at
target-24h) and `seasonal_week` (target-168h). A statistical model was not added: no evidence yet that it is needed.

## 2. Leakage controls (all tested)
* Features at origin t use only observations with timestamp <= t; rolling windows are trailing and end at t.
* Calendar features describe the target interval (known in advance). D-07: models trained since 2026-12-09 also get `target_is_holiday`
  from the central calendar revision pinned at extraction; a date outside the declared coverage refuses training (never 'no holiday').
  The report's `holidays` block says how many holiday days and holiday test points there were; the effect is not validated separately.
* `test_features_never_use_data_after_the_origin` rewrites every observation after a cutoff and proves no feature of
  any earlier origin changes; `test_leakage_guard_actually_detects_deliberate_leaks` proves that guard catches injected
  leaks (centered window, target-reading feature, future-shifted lags).
* Splits: training rows have `target_ts <= train_end`; test rows have `origin_ts >= train_end`, `target_ts <= test_end`;
  expanding window, no shuffling, refit per fold, no scalers/encoders. Verified with a spy on the fit call.
* Upstream (Phase 7): data as known at a cutoff from revisions, each entry attributed to its own historical PBS.

## 3. Metrics (all computed per horizon, per fold and per data-quality condition)
MAE, RMSE, WAPE = sum|e| / sum|y| (reported as null when sum|y| = 0), bias = mean(pred - actual) and bias % of mean actual.
MAPE is intentionally not used. `prediction_coverage` is the share of test rows with a prediction (candidate: 1.0). `interval_coverage` is the
coverage of split-conformal prediction intervals **measured forward in time** (each fold scored with half-widths calibrated on earlier folds only), or `null`
when there was no later fold to test on; the full report, including the publication verdict and its reasons, is in `intervals` (see `docs/ml-pipeline.md`).
Forecast bounds are written only if that verdict is positive and `FORECAST_INTERVALS_ENABLED` is on.
Data-quality conditions: `completeness_24` (share of usable hours in the 24 hours before the origin) >= 0.95 vs below.
Baseline comparison is on each baseline's own support (rows where its reference value exists). The "strongest baseline" is
the one the candidate beats by the least, selected on the test windows: conservative against the candidate.

## 4. Short-history safeguards
Needs min_train_days (28) + test_days (7) of history for one fold; at most the 8 most recent folds are used; fewer than 4
folds, or under a year of span, adds explicit limitations to the report. Series with < 50 % usable hours, no usable values or
too few training rows are reported as `skipped`/raise `InsufficientHistoryError` instead of producing numbers. These are
engineering defaults, not business thresholds.

## 5. Recorded real-data results
_None._ Record here: dataset hash, target definition id/version/approval, evaluation config, per-PBS report summary, date.

## 6. Promotion criteria (decision #10 open)
`AcceptanceCriteria` has no defaults on purpose: min relative WAPE improvement over the strongest baseline (overall and at
required horizons), max absolute bias %, min folds, min test rows. Phase 9 must store the criteria used and refuse promotion
unless `evaluate_acceptance_all` passes for every evaluated PBS.

## 7. Known limitations
Origin availability assumed immediate (data-entry latency would lengthen effective horizons); per-PBS models only (a global
model with a PBS feature is an option after reviewing real data); xgboost path untested in the sandbox; evaluation CPU cost
grows with PBS count x horizons x folds, so run it in the worker, never in an HTTP request.
