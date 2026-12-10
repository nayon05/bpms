# ML pipeline (state after Phase 7)

Status: scaffolding only. NO model exists, NO accuracy claim can be made, and production training is
impossible until a target definition is APPROVED.

## 1. Target definition (the gate)
`ml_target_definitions` holds versioned, structured definitions.

**Official demand target (DEM-1d, 2026-12-10):** DERIVED, `{"type":"LINEAR","terms":[local_generation_mw, received_from_grid_mw,
loadshed_mw, loss_mw, each coefficient 1]}`, feeder aggregation SUM (AGG-1). The constant is `app/ml/target.OFFICIAL_DEMAND_SPEC`; the
target form has a "Use the official demand formula" button; `python -m scripts.ml_targets official (--actor-email E | --as-creator-of ID)
[--apply]` creates `OFFICIAL-demand` as a DRAFT through the audited service (dry run by default, does nothing if a DRAFT or APPROVED one
exists). On dev `bpms` it exists as id 3 (DRAFT, created 2026-12-10 acting as user 10). **Still needed before production training**:
a SUPER_ADMIN approves it in the app (a different user from its creator only when `TARGET_APPROVAL_REQUIRE_DISTINCT_USER=true`; the default is false) (sign-off note >= 10 characters naming the business decision of 2026-11-25,
hour convention HOUR_BEGINNING); holiday coverage must be declared (D-07); loss values must exist for the hours used (pre-C10 rows have
loss NULL and are unusable, never zero).

**`demand_mw` is never a target column (DEM-1c):** it mixes operator-entered history (ENTERED) with server-derived values (DERIVED).
`app/ml/target.check_no_mixed_demand` refuses any spec that reads it (COLUMN or LINEAR term) on create/edit (422), approval (422),
the training gate (409, request and worker) and `dataset.build_series` (every training, evaluation, scoring and data-quality dataset).
`validate_spec` still accepts it so old rows can be read and shown. Existing approved `demand_mw` targets can no longer be trained:
create a new version with the official formula.

| Field | Meaning |
|-------|---------|
| `source_semantics` | MEASURED / OPERATOR_ENTERED (single `COLUMN` spec) or DERIVED (`LINEAR` spec) |
| `spec` | `{"type":"COLUMN","column":c}` or `{"type":"LINEAR","terms":[{"column":c,"coefficient":k},...]}`; columns limited to the MW component columns (never `demand_mw`, DEM-1c); never executable text |
| `feeder_aggregation` | SUM (independent contributions) / MEAN, MAX (repeated PBS totals) |
| `eligible_statuses` | entry statuses that may feed the series (D-02: optional on creation; omitted = the central eligibility policy in force, stored on the target) |
| `hour_convention` | HOUR_BEGINNING / HOUR_ENDING; **set at approval** |
| `status` | DRAFT -> APPROVED -> RETIRED |

Approval (`POST /forecasting/target-definitions/{id}/approve`, SUPER_ADMIN) requires an approver, a sign-off note
(min 10 chars, e.g. the reference of the business decision) and an explicit hour convention. A DB CHECK enforces this,
a trigger makes approved definitions immutable (changes = a new version), and drafts are the only deletable rows.
`TARGET_APPROVAL_REQUIRE_DISTINCT_USER=true` forbids self-approval (default off).
`app.ml.gate.assert_trainable(target)` is the single function Phase 8/9 training MUST call; it rejects anything that is
not APPROVED and completely specified.

Illustrative only (NOT a recommendation, NOT assumed): a derived definition would look like
`LINEAR [received_from_grid_mw x1, local_generation_mw x1, loadshed_mw x1]`. Whether that is right is exactly the
unanswered business question.

## 2. Dataset builder (`app/ml/dataset.py`, `app/ml/extract.py`)
1. **As known at cutoff.** The latest revision of each entry with `recorded_at <= as_of` (revisions are append-only,
   written by a DB trigger with `clock_timestamp()`). Status eligibility is applied AFTER choosing that revision, so an
   older eligible revision never leaks when the latest known one is ineligible (e.g. returned to DRAFT).
2. **Historical attribution.** Each entry carries the PBS of the assignment effective on its own date (identity is
   immutable). Reassignment never rewrites history. Expected feeders per PBS-day come from assignments known at
   `as_of`, read from the append-only `feeder_pbs_assignment_revisions` log (C8, migration 0020): the latest revision
   recorded at or before the cutoff is an assignment's state then, a DELETE revision means it did not exist, and edits made
   after the cutoff are not visible. LIMITATION: the log starts when 0020 was applied (each existing assignment got one
   SNAPSHOT revision stamped at that moment). For an earlier cutoff an assignment that predates the log is read from its
   current values and the dataset meta carries `assignment_history_exact: false`.
3. **Target value per entry** from the spec; a missing input makes the value missing (never zero) and that feeder is
   *not reporting*.
4. **PBS-hour aggregation** with the definition's aggregation. Status per slot: COMPLETE (all expected feeders),
   PARTIAL, MISSING, OVER_REPORTED. A SUM over partially reporting feeders is set unusable by default
   (`partial_policy=drop`) because it understates; MEAN/MAX stay usable but flagged.
5. **Regular hourly grid** per PBS from assignment coverage; gaps are recorded, never filled or interpolated. Slots
   with no coverage are absent.
6. **Timestamps** = start of the measured interval in the business timezone: HOUR_BEGINNING `date+h`; HOUR_ENDING
   `date+h-1h` (so entry_hour 0 belongs to 23:00 of the previous day). Asia/Dhaka has no DST; other zones with
   ambiguous local times would raise.
7. **Reproducibility.** `dataset_hash` = SHA-256 of the configuration plus the canonical dataset rows; independent of
   input row order, sensitive to any value/config change. Stored on training runs in Phase 9.

## 3. Data-quality summary (`app/ml/quality.py`, `GET /forecasting/data-quality`)
Per PBS: slots, usable hours, completeness, status counts, first/last timestamp, longest gap, zero/negative counts,
flat runs of >= 24 identical values, dates where expected-feeder coverage changed (series discontinuities), and a
history note (usable days, span, "less than one year"). These are explainable heuristics, NOT anomaly detection.
The endpoint also works on an unapproved target to let the business compare candidate definitions; such results are
labelled `experimental: true`, `official: false` and cannot be used for production training. One PBS per request,
max 400 days (synchronous read; training stays in the worker).

## 4. Features, baselines, candidate, evaluation (Phase 8) — see docs/model-evaluation.md
`app/ml/{features,baselines,models,evaluation,acceptance}.py`: leakage-safe features, seasonal baselines, pluggable
gradient-boosting candidate, rolling-origin evaluation, explicit acceptance criteria. Verified on synthetic series only.

## 5. Registry, worker, forecasts (Phase 9)
* **Tables (migration 0011):** `background_jobs`, `worker_status`, `ml_training_runs`, `ml_model_versions`, `power_forecasts`.
* **Queue:** `app/jobs/queue.py` - SKIP LOCKED claiming, leases + heartbeat, one RUNNING TRAIN (query + unique index), retry with
  exponential backoff only for retryable errors, restart recovery (requeue or fail expired leases), results from a worker that lost
  its lease are discarded. Gate refusals, insufficient history, invalid series and artifact integrity failures are never retried.
* **Training job** (`app/ml/tasks.py`): re-checks `assert_trainable`, builds the dataset as of a recorded cutoff, runs the rolling-origin
  evaluation, fits the final model, writes a checksummed artifact, registers a CANDIDATE. It never promotes.
* **Registry** (`registry_service.py`): promote needs permission, an APPROVED target, a verified artifact and explicit
  `AcceptanceCriteria` that PASS against the stored evaluation; the previous ACTIVE version is archived in the same transaction (one
  ACTIVE per target+PBS by unique index; lifecycle by trigger). Rollback restores the version that was superseded. Reject is terminal.
* **Forecasts:** per (PBS, model, origin, horizon), idempotent insert, `target_ts = origin + horizon`. Interval bounds are NULL unless intervals are enabled and the model passed the publication rule (see "Prediction intervals"); `ck_forecast_interval_valid` keeps any stored interval well-formed.
  `data_quality_status`: OK, DEGRADED_COMPLETENESS (<95 % of the last 24 h), STALE_INPUT (origin older than FORECAST_MAX_INPUT_AGE_HOURS).
  Fewer than 84 usable hours in the last 168 produces NO forecast and a failed (non-retried) job.
* **Scheduler:** hourly, one job per ACTIVE model per UTC hour (idempotency key).
* Phase 9 has no HTTP endpoints: Phase 10 adds the routers on top of these permission-checked services.

## 6. Not done yet (by design)
A global (multi-PBS) model option, an optional statistical model. (Data-entry latency and the D-07 holiday feature exist: new models get `target_is_holiday` from the central calendar, only for dates inside the declared coverage; see `docs/reports/d07-forecasting-holidays.md`.) (Forecast/model/training-run APIs, anomaly flags and optional prediction intervals exist.)

## 7. Anomaly flags (foundation, 2026-11-03)

`app/ml/anomaly.py` (pure pandas/numpy) flags values in ONE hourly measure series for human review. It does not need the demand definition and never alters, excludes or corrects data.

* `SPIKE`: robust z-score of a value against the same hour on the preceding `baseline_days` (default 7) days, using only earlier slots (no look-ahead; a test proves later data cannot change an earlier flag). `scale = max(1.4826 * MAD, rel_floor * |median|, abs_floor)`; default threshold 6; at least `min_points` (default 4) usable baseline values. The same-hour baseline matters: a plain rolling median/MAD over the daily cycle was tried first and missed a drop to zero.
* `FLAT_RUN` (U-8): a value unchanged for at least the configured ELAPSED time (first period start to last period end; default
  24 h = 24 hourly readings; at least two readings); one flag per run. The threshold is a global, versioned Super Admin setting
  (`anomaly_flat_run_versions`, `/api/v1/anomaly-settings/flat-run`); a scan uses the version in force at the scan instant and
  records `flat_run_minutes` and `flat_run_config_version` in each flag's `parameters` and in the scan audit. A run is reported
  when the slot that reaches the threshold is inside the report window, so thresholds longer than the lookback still work.
* Missing hours (absent rows or NaN) are never filled and never count as evidence; a gap breaks a flat run.
* Scanned measures (ANOM-1, 2026-12-10): `received_from_grid_mw`, `local_generation_mw`, `loadshed_mw`, `loss_mw`
  (`anomaly_scan.SCAN_MEASURES`). `demand_mw` is not scanned any more (its derived value repeats the four components); its older flags
  remain. For `loadshed_mw` and `loss_mw` (`ZERO_RUN_EXEMPT_MEASURES`) a run of exactly 0 is not a FLAT_RUN (`detect(...,
  skip_zero_runs=True)`); a near-zero or any non-zero run is still flagged, SPIKE is unchanged. `DETECTOR_VERSION` was not changed: no
  stored flag is re-detected and other measures behave as before; earlier zero-run load-shed flags stay as recorded evidence.
* Persistence: table `anomaly_detections` (migration 0012). Unique per (pbs, feeder, measure, rule, start, detector version) so re-runs cannot duplicate; evidence columns immutable, only review fields (`status` OPEN/DISMISSED/CONFIRMED, reviewer, note) can change; rows are never deleted. `pbs_id` is the PBS attributed at that time.
* Limits: thresholds are untuned defaults, never evaluated on real data; weekday/weekend and holiday effects are not modelled (the 7-day baseline mixes them, which widens the MAD); a flag is not a finding that the value is wrong.
* Built since: the worker job (`ANOMALY_SCAN`), the API (`/anomalies`) and the UI ("Data flags"). Not built: notifications, threshold tuning on real data, a dedicated review permission, weekday/holiday modelling.


## 8. History versus the requested window (changed 2026-11-03)
A training request names a window (default `training_default_window_days`, 365). Hours before the first usable value, or after the last, are "no history", not "missing data", and do not count against the `min_usable_fraction` (50%) rule; only gaps between the first and last observed hour do. The reported `span_days` is the observed history span. Short history is still reported honestly through the fold plan, the evaluation limitations and the `InsufficientHistoryError` for too little data, not through the window length.


## 9. Anomaly scan job (written 2026-11-04)
`app/features/anomalies/scan.py` (worker) + `app/ml/anomaly_scan.py` (pure). Reads entries as currently stored, statuses SUBMITTED/APPROVED/CORRECTED/LOCKED (DRAFT is a value still being typed). One series per (feeder, measure): feeders are never summed because whether feeder values are independent contributions or repeated totals is still an open business question. The time axis is the entry's `period_start_at` (Task 9). Task 10: one series per (feeder, measure, period length), so a feeder whose grid changed is scanned per grid; SPIKE compares the same slot of earlier days on that grid and FLAT_RUN counts elapsed time with the series' own period length (U-8). Each flag carries the PBS the entry was attributed to at that slot. A flat run that begins at the first slot of the data window is left-censored and skipped (its true start is unknown and would move every scan). A FLAT_RUN is stored as first detected (evidence is immutable). Inserts are idempotent. Reports the last N business days, reading 7 more days as baseline. Not built: UI, notifications, threshold tuning on real data.

## Prediction intervals
**Status: implemented and executed on synthetic data here; never run against real data or PostgreSQL. OFF by default.**
Method (`backend/app/ml/intervals.py`, pure): split-conformal on **absolute residuals, one half-width per horizon**. For each horizon the out-of-fold errors of the
rolling-origin evaluation give the `ceil((n+1)(1-alpha))`-th smallest error as the half-width `q`; the interval is `[max(0, prediction - q), prediction + q]`
(power cannot be negative, and clipping at zero cannot reduce coverage). Nominal level 80%.
**Evidence is measured forward in time, not assumed:** each evaluation fold is scored with half-widths calibrated only on strictly **earlier** folds, which is how
production uses them. The report (stored in the model's evaluation as `intervals`, with `interval_coverage` mirroring the overall figure) holds the coverage with a Wilson 95%
interval, per horizon and per fold, the mean width and the reasons for any refusal. Time-series errors are autocorrelated and larger at peak hours, so the textbook
guarantee does not strictly apply; the measured number is what counts. Per-fold coverage swings widely (68% to 92% on synthetic data), which is why a single test week is never enough.
**Publication rule** (engineering gate, not a business acceptance threshold; constants at the top of `intervals.py`): at least **3 later folds** to test on; at least 200 held-out points
overall and 50 for each product horizon (1 h, 24 h); measured coverage at least nominal minus 5 points overall and for each product horizon; at least 100 calibration errors per product
horizon. Over-coverage is reported but does not block. A model that fails the rule gets no bounds and the model page lists why.
**Switch:** `FORECAST_INTERVALS_ENABLED=false` by default. Even when `true`, a forecast gets bounds only if its model's own evaluation passed the rule; otherwise `lower_mw`, `upper_mw`
and `interval_level` stay NULL and the API/UI say "not available". The half-widths are fixed when the model is trained; retraining recalibrates them.
**Live monitoring:** the accuracy view reports, per model and horizon, how many scored forecasts carried bounds and what share of actuals fell inside them (`n_interval`,
`interval_coverage`), so drift away from the training-time coverage is visible. Small samples are labelled.
Limits: one constant width per horizon (no hour-of-day dependence); short history gives few folds; the figures describe the data behind the approved target definition only.

## Data-entry latency
**Status: implemented and executed on synthetic data; never run on real data. Default 0 = the historical behaviour, unchanged.**
Operators enter hours late. `FORECAST_DATA_LATENCY_HOURS` (0 to 48) is how many hours behind the newest entered value is at the forecast moment. It is a
**business fact to measure** (compare when entries were submitted with the hours they describe), not a tuning knob: set it from evidence, never to improve a score.
With latency `L` (code: `app/ml/features.py`):
* the forecast moment is the newest entered hour plus `L`; every lag, rolling and completeness feature is computed **as of that moment minus `L`**;
* the seasonal reference "same hour yesterday" (the value at target - 24) is unknown, so NaN, whenever it would be later than the cutoff, that is for `horizon + L > 24`; the weekly reference is always known;
* the **effective lead time is `horizon + L`**: a "next hour" forecast really looks `1 + L` hours past the last entered hour; calendar features still describe the target;
* evaluation purges the newest `L` hours of training labels at every fold (they would not have been entered yet at the first forecast moment) and the seasonal-day baseline is compared only on the rows where it exists;
* the latency a model was **trained with is stored in its `feature_spec` and reused when forecasting**, so training and inference cannot disagree; a model without the key is treated as `L = 0`;
* staleness is judged from the forecast moment, so data that are exactly `L` hours late are normal, not "stale" and not "missing".
Leakage is guarded by a perturbation test: for every latency tested, rewriting every value after the information cutoff leaves every feature at the forecast moment unchanged, and a
companion test proves the check is not vacuous (changing the newest known value does move the features). Limits: one fixed latency for all PBS (real delays vary by PBS and by day); it is
not re-estimated automatically; a model trained at one latency must be retrained when the real latency changes. Measuring it per PBS from submission timestamps is a possible later step (backlog C9).

## Model drift monitoring
**Status: implemented and executed on synthetic data; never run against real data or PostgreSQL.** The accuracy view (`GET /forecasting/pbs/{id}/accuracy`) now also returns
`drift`: advisory findings that compare a live window with what the model's **own training-time evaluation** led us to expect (`backend/app/ml/drift.py`, pure).
* **Error:** the evaluation stores one WAPE per test week. A live window is flagged (`WAPE_ABOVE_TRAINING_RANGE`) only when its WAPE exceeds the **worst training week** by more than
  `DRIFT_WAPE_MARGIN` (25%). Comparing with a pooled average would flag ordinary week-to-week variation, which is large.
* **Bias:** flagged (`BIAS_SHIFT`) when the live bias differs from the training bias by more than `DRIFT_BIAS_SHIFT_POINTS` percentage points.
* **Interval coverage:** flagged (`INTERVAL_COVERAGE_LOW`) when live coverage of published bounds is below the nominal level by more than `DRIFT_COVERAGE_TOLERANCE`, once at least
  `DRIFT_MIN_INTERVAL_POINTS` bounded forecasts were scored.
* **Honesty:** with fewer than `DRIFT_MIN_MATCHED` scored forecasts (default 168, about a week of one horizon) nothing is judged and the response says why (`INSUFFICIENT_LIVE_DATA`); with fewer
  than `DRIFT_MIN_TRAINING_FOLDS` training weeks there is no normal range (`NO_TRAINING_RANGE`); a model without a stored evaluation is reported as such. Undefined metrics are skipped.
Findings never change a model's status, never block a forecast and never trigger retraining; they are a prompt for a person to look. The thresholds are monitoring defaults, not business
acceptance criteria. A single window can be unusual for ordinary reasons (a holiday, an outage, a short window), so read a finding together with the chart and the data-quality view.
Not built: a scheduled check that raises an alert on the pipeline status page, and automatic retraining (backlog C7).


## Scheduled drift checks (Step 2 of C7, written 2026-11-25)
Step 1 (above) computes drift on demand in the accuracy view. Step 2 runs the **same detector** on a schedule and stores the result.

* **Job:** `DRIFT_CHECK` (retry budget 3). The scheduler enqueues one per UTC day (`idempotency_key drift_check:YYYYMMDD`, payload `check_date`) in any worker serving that type; `DRIFT_CHECK_INTERVAL_HOURS` (default 24, 24-168) spaces checks. It is light, so run it with the anomaly/maintenance worker, not the FORECAST worker.
* **Scope:** every model with at least one forecast whose target hour is in the window (ACTIVE or not), plus every ACTIVE model. Window = `DRIFT_CHECK_WINDOW_DAYS` (default 14, 7-90) business days ending on `check_date`. These are operational monitoring defaults, not business thresholds; the detector's own `DRIFT_*` policy is unchanged and each model is compared only with its **own** stored training evaluation.
* **No second algorithm:** `app/features/forecasting/scoring.py` (`score_pbs_window`, extracted from `get_accuracy`) matches forecasts to actuals for both the API and the job; `app/ml/drift.py` judges; `app/ml/drift_check.py` (pure) classifies and summarises.
* **Table `model_drift_checks` (migration 0017):** one row per (model, `check_date`). `result_status`: DRIFT_DETECTED, NO_DRIFT, INSUFFICIENT_LIVE_DATA, NO_SCORED_FORECASTS, NO_TRAINING_BASELINE, NO_TRAINING_RANGE, CHECK_FAILED. Only DRIFT_DETECTED and NO_DRIFT mean the model was actually compared with training; a model with nothing to assess is never stored as "no drift". Stores window, counts, live metrics, findings, a policy snapshot, `detector_version` and a bounded sanitized error.
* **Idempotency:** `UNIQUE (model_version_id, check_date)` plus `ON CONFLICT ... DO UPDATE ... WHERE result_status = 'CHECK_FAILED'`; a trigger makes an assessed row final and forbids deletes. Duplicate jobs, retries, lease recovery and a second worker therefore cannot add or change an assessed result. `check_date` comes from the job payload, so a retry after midnight keeps the same key.
* **Failure:** each model is evaluated inside a savepoint; a failure writes a CHECK_FAILED row for that model only. Results are committed first; if any failure was retryable the job then raises so it retries (a retry only fills gaps and replaces failure placeholders). Non-retryable errors (for example a target without an hour convention) are recorded but do not retry.
* **Pipeline status:** `GET /forecasting/status` gains `drift` (state NEVER_RUN / OK / STALE / FAILED for the **check**, independent of findings; latest per-model results, warnings first, at most 50). Alerts: `STALE_DRIFT_CHECKS` and `DRIFT_CHECK_FAILED` (warning: "unmonitored"), `DRIFT_ADVISORY` (info; a finding never makes the pipeline unhealthy). Stale = no success within 2 x interval. Same `forecast:train` permission as before; no new permission.
* **Advisory only:** the job inserts into `model_drift_checks` and nothing else. It never changes a model's status, promotes, demotes, blocks forecasts, trains or edits data (pinned by `tests/unit/test_drift_job.py` and an integration test). **Automatic retraining (C7-4) is NOT built or authorized**; it needs an approved target and business acceptance criteria.
* **Verification state:** pure rules, wiring and the frontend view model were executed here; the SQL, migration, trigger, worker loop and component tests were not (no PostgreSQL / npm registry). See docs/implementation-plan.md.

## Eligibility recording (D-02, 2026-12-09)
Every training run stores `ml_training_runs.dataset_policy`: the central eligibility policy version in force at the extraction
instant (`as_of`, which is also `data_cutoff`), the policy statuses, the statuses the target used, `differs_from_policy`,
`entries_considered` and `excluded_by_status` (non-eligible statuses among the extracted entries, latest revision as known at the
cutoff). The same facts go to the `training.dataset_extracted` audit row (committed before training, so a failed run keeps it) and to
`model.train_completed`. Existing targets and trained models are unchanged.


## Task 10 (GATE-2): the hourly series on any period grid (2026-12-09)
`app/ml/dataset.py` keeps forecasting hourly. A feeder's value for an Asia/Dhaka clock hour is the mean of its periods in that hour,
used only when every period is present (`feeder_hours`); otherwise the feeder did not report the hour. The expected slots of an
operational date are the clock hours whose start lies between the start of that date and the start of the next, each from the
PBS's own schedule (`hour_slots`, `extract_day_starts`; no schedule = 00:00, U-1), so a U-5 switch to an earlier day start ends
the old day at the new start and every hour belongs to one operational date. On the 00:00/60 grid the series is unchanged.
`meta.non_standard_day_start` records when a non-midnight day start was involved. Features, models and evaluation are unchanged.
