# Task 8: TOU-aware reports, official demand, peak demand, monthly grain (2026-12-09)

Decisions applied (docs/decisions.md): U-1 (legacy hours are hour-beginning), U-6 (MW instantaneous, MW only), U-13 (peak demand =
highest hourly official-formula demand), AGG-1 (feeder SUM is correct). No migration and no new permission (`reports:read`, PBS scope as
for every report).

## What changed
* Entity reports (`/reports/pbs|grids|zones`, export):
  * Hourly rows gain `official_demand_mw` (Gen + Grid + Load Shed + Loss) and `official_demand_incomplete_entries`. The value is NULL
    when any entry of the hour lacks a component; it is never computed with a zero.
  * Daily rows gain `official_demand_avg_mw`, `peak_demand_mw`, `peak_demand_hour` (ties: earliest), `demand_hours_complete` and
    `demand_hours_incomplete`.
  * New `grain=MONTHLY` (calendar months, at most 731 days): `MonthlyRow` with per-measure avg/max, official avg, peak demand with
    its date and hour.
  * The "independent contributions" warning is gone (AGG-1). The `*_peak_mw` fields keep their name for API compatibility, but
    files and screens label them "max"; only the official maximum is called "Peak demand".
* New `GET /reports/tou`:
  * Parameters: `entity` pbs|grid|zone, `grain` SUMMARY|DAILY|MONTHLY|HOUR_OF_DAY (at most 366 days), `status`, `entity_id`,
    `holiday_revision`.
  * One row per entity, period, day type (NORMAL/HOLIDAY) and bucket (PEAK, OFF_PEAK, SUPER_OFF_PEAK, MIXED, UNCLASSIFIED).
  * Each row has hours, entries, holiday fallback hours, per-measure avg/max, official avg, peak demand with date/hour, and the
    counts of complete and incomplete hours. No MW totals and no energy.
  * Each entry is classified by ITS OWN PBS's TOU assignment on that date. UNCLASSIFIED means no assignment; nothing is defaulted
    (U-7). A Grid/Zone hour can therefore fall in several buckets.
  * The holiday calendar is pinned (default: the current revision) and echoed in `meta`, with every TOU version used.
  * The (version, holiday, hour) -> bucket table is built by the real engine (`app/shared/tou.py`) in
    `app/features/reports/tou_logic.py` and joined in SQL.
  * `hour_table` refuses to run if `PERIOD_MINUTES` is not 60 (the GATE, Task 10).
* Frontend: the Reports page has a Monthly option and a "Time of use" tab. Columns follow the grain the server returned
  (`meta.grain`), so earlier rows still on screen while a new grain loads are never drawn with the wrong columns (a crash found by
  the new UI test). The contract exports `monthlyReportMaxDays`, `touReportMaxDays`, `TOU_BUCKETS` and `TOU_GRAINS`.

## Evidence (WSL2, PostgreSQL 16.16 `bpms_test`, by the assistant)
* `tests/integration/test_tou_reports_api.py`: 12 passed. 3 SQL mutants were caught (holiday ignored, official demand despite a
  missing component, unscheduled PBS given a category).
* `tests/unit/test_report_tou_logic.py`: 6 passed. Export unit tests were updated for the new labels.
* Full backend suite: 1389 passed, 0 failed. The 22 errors are `test_least_privilege_role.py` setup (its `postgres` admin login is
  refused), the same exclusion as the baseline.
* Frontend:
  * typecheck (app and lib) and eslint clean.
  * test:core 379/380: the one failure (root `.gitignore` lacks `playwright-report/`) is in HEAD and unrelated.
  * test:ui 289/289.
  * build ok, initial load 150.8 kB gzip.
  * `check:docs` and the contract check are up to date.
* ruff: no new findings except S608 on the whitelisted TOU SQL (marked `noqa` with the reason). mypy: no new errors.

## Not done
* No manual browser walkthrough against a running API.
* No Excel/PDF export of the TOU report (the CSV of the visible rows works).
* No `/tou/classify` diagnostic endpoint and no `/reports/tou/segments`.
* Completeness by availability (`period_end_at <= now`) is not wired; completeness still excludes the current day.
* DEM-1 (derived `demand_mw`) is a separate change.
