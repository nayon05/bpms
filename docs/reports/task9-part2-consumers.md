# Task 9, part 2: every entry has a period; ML and anomaly scanning read it (2026-12-09)

Builds on part 1 (`task9-part1-backfill.md`, migration 0034). Decisions: U-1, U-2, U-7, U-8 (docs/decisions.md).

## Migration 0035 `entry_period_not_null` (Alembic head 0035)
* Legacy-only writers (the demo seed, SQL fixtures, old code during a rollback) still insert without a period. For them the
  BEFORE INSERT trigger now derives the period exactly as 0034 did and sets `period_backfilled` = "derived from
  entry_date/entry_hour, not resolved through the PBS's schedule".
* A row that brings its own period still may not claim the flag. A writer that omits `first_recorded_at` gets `created_at`.
* The six columns `period_start_at`, `period_end_at`, `operational_date`, `period_number`, `schedule_version_id` and
  `first_recorded_at` are now NOT NULL, and the ORM types match.
* No schedule is assigned to any PBS (U-7).
* The downgrade makes the columns nullable again and restores the 0034 trigger. Derived rows keep their flag, so 0034's
  downgrade still undoes them exactly.

## Fix found while doing this: editing a backfilled row must still fail closed (U-7)
* Since 0034, a backfilled row carries the STANDARD v1 version id. `data_entry.service._profile_for_entry` trusted any stored
  version, so editing an old row of a PBS **without** a schedule no longer answered 409 `operational_schedule_missing`.
* The existing test `test_entry_operational_time.py` caught this.
* Fixed: a row with `period_backfilled` is gated by the PBS's own schedule in force on its date, as before 0034.
* The dev database has run 0034 since part 1. This code fix restores the behaviour there; no data change is needed.

## Consumers moved to the period
* **ML dataset** (`app/ml/extract.py`, `app/ml/dataset.py`):
  * The extract selects `operational_date` and `period_start_at`.
  * `build_series` places each value by the entry's own `period_start_at`.
  * Expected slots come from the operational-time engine (`period_slots`, using `periods_in_day`).
  * The target's hour convention no longer moves values; anything but HOUR_BEGINNING raises a SpecError (U-1/U-2).
  * `interval_start` and `hour_shift` were removed.
  * Output columns are unchanged (`entry_date`/`entry_hour` = operational date / period number - 1), so features, quality,
    training and the dataset hash are unaffected.
* **Forecast scoring** (`features/forecasting/scoring.py`) uses `build_dataset`, so it follows.
* **Anomaly scan** (`app/ml/anomaly_scan.py`, `features/anomalies/scan.py`):
  * `EntryRow` carries `period_start_at`; the scan reads and orders by it and filters by operational date.
  * A flag's `ts_start` is the period's start instant.
  * The report window starts at the engine's local day start.
* **Grep guard** `tests/unit/test_entry_hour_guard.py`:
  * It fixes the allowlist of app files that may still name `entry_hour`: the legacy key and its write path, the reports, the
    dataset's output column names, the vocabulary and the engine's legacy converter.
  * The moved consumers may never use it again.
  * The allowlist may only shrink; a stale entry fails the test.
* **Reports** still group by the legacy label. That is identical to the period under the only profile, and it moves with the gate
  (Task 10).

## Evidence (WSL2, PostgreSQL 16.16, `bpms_test`, by the assistant)
* Full backend suite: 1396 passed, 0 failed. The 22 errors are `test_least_privilege_role.py` (its `postgres` admin login is
  refused), the baseline exclusion.
* Golden unit tests:
  * The engine's slots equal the old hour-beginning computation for 48 hours.
  * A value is placed by its stored period, not its label.
  * HOUR_ENDING is refused.
* The anomaly unit tests were rewritten on period instants: all pass, with the same flags.
* The integration tests for dataset extraction, scoring, drift, training, forecasts and anomaly scans pass unchanged.
* Unit and integration tests whose expectation changed on purpose: legacy rows now get a derived period; a partial period is now
  refused by NOT NULL; a row with its own period cannot claim the flag.
* ruff: no new findings; mypy: no new errors.
* The test database `bpms_test` was stepped down to 0034 and up again to re-run the corrected 0035 (throwaway database).

## Applied to the dev database (2026-12-09, owner-approved, by the assistant as the `bpms` owner login)
`bpms` 0034 -> 0035:
* The six columns are NOT NULL, and all 9,851 entries have periods (all marked backfilled).
* The revision count is unchanged at 9,851.
* The checksum over the id, `updated_at`, status and received MW of every entry is identical.
* The operational schedule assignments are still the 2 that existed.
* `scripts.db_grants --verify`: "least-privilege role verified". The `bpms_app` password was not touched.

## Not done
* Remaining in Task 9: nothing structural. The legacy key, the hour CHECK and report grouping go with the gate relaxation
  (Task 10).
