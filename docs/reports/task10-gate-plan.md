# Task 10: the GATE, staged plan and status (started 2026-12-09)

Decisions (docs/decisions.md):
* U-5: a profile change takes effect only from the start of a future operational day. Old periods keep their grid, reports split
  at the switch, and there is no TRANSITION period.
* GATE-1: every profile value may change: day start, period length, and convention BEGINNING/ENDING. ENDING changes only the label.
* GATE-2: forecasting stays hourly. An hour = the mean of its periods, only when all of them are present.
* Technical consequence of GATE-2 (engine rule): periods are 15, 30 or 60 minutes, and the day start is a multiple of the period
  length, so every period lies inside one clock hour. `ALLOWED_PERIOD_MINUTES` can be widened later if the business needs it.

Safety rule for every stage: until the last stage, schedule administration and entry writes call
`operational_time.require_standard`. A non-standard profile therefore cannot be created or used before every consumer supports
it, and production behaviour does not change between stages.

| Stage | Scope | Status |
|---|---|---|
| 10a | Pure engine: general profiles, `operational_date_of`, `period_for_start`, ENDING labels, legacy key only on the standard grid, `require_standard` | DONE 2026-12-09 (unit tests 86/86; unit suite 1036 passed; schedule/TOU/entry integration 101 passed) |
| 10b | Database (migration 0036): `ck_schedule_profile_gate` replaced by `ck_schedule_profile_values` (GATE-1 values); `ck_entry_period_gate`/`_legacy` replaced by the trigger `trg_entries_period_validate` (the period is on the grid of its OWN schedule version; `entry_hour` = number - 1 on the 00:00/60 grid, NULL elsewhere); `entry_hour` nullable; UNIQUE `(assignment_id, period_start_at)` constraint; legacy unique dropped; state guard NULL-safe; attribution by operational date | DONE on `bpms_test` 2026-12-09 (full suite 1423 passed, 0 failed; new `test_gate_schema.py`). Applied to dev `bpms` 0035 -> 0036 with owner approval, 2026-12-09 |
| 10c | Entry API and grid: identify periods by `period_start_at` (legacy `entry_hour` accepted on the standard grid only), `/operational-time/effective` lists the PBS's periods, bulk/import, frontend grid with N periods and ENDING labels | DONE on `bpms_test` 2026-12-09 (full backend suite 1429 passed, 0 failed; frontend typecheck, lint, test:ui 290/290, test:core 382/383 (the known `.gitignore` failure, already in HEAD), build 151.1 kB). No migration. CSV import stays hour-only (see notes) |
| 10d | Reports and TOU: group by period instants, hourly/daily/monthly over any grid, split at a profile switch, TOU classification per period (`tou_logic` without the 60-minute refusal), completeness = expected periods per version | DONE on `bpms_test` 2026-12-09 (full backend suite 1433 passed, 0 failed; frontend typecheck, lint, test:ui 290/290, test:core 382/383 (known `.gitignore` failure in HEAD), build 151.1 kB). No migration. See the notes: clock hours from period instants, TOU per clock hour |
| 10e | ML and anomaly: GATE-2 hourly means (complete hours only), anomaly `PERIOD_MINUTES` from the series' grid, flat-run elapsed time per grid | DONE on `bpms_test` 2026-12-09 (full backend suite 1440 passed, 0 failed; no frontend or migration change) |
| 10f | Open the gate: remove `require_standard` from schedule administration (entry writes no longer call it since 10c); CSV import by period start; admin UI for profile values; end-to-end tests with a 06:00 / 30-minute / ENDING PBS next to a standard one | DONE on `bpms_test` 2026-12-09 (full backend suite 1447 passed, 0 failed; frontend typecheck, lint, test:ui 291/291, test:core 384/385 (the known `.gitignore` failure, already in HEAD), build 151.4 kB, contract and docs checks current). No migration. THE GATE IS OPEN |

## Stage 10f notes (the gate is open)
* Schedule administration (`schedules/rules.build_profile`) accepts every GATE-1 profile: Asia/Dhaka, 15/30/60-minute periods,
  a day start on that grid, BEGINNING or ENDING. Still refused (`profile_not_supported`): other time zones, other lengths, a day
  start off the grid, a per-schedule grace (B1: global) and any other late-entry policy. The database check
  (`ck_schedule_profile_values`, 0036) enforces the same values. `operational_time.require_standard` is deleted: no consumer is
  limited to the standard profile any more. A new profile reaches a PBS only through an assignment, from a future operational
  day (U-5), except a PBS's first assignment when it has no entries.
* Generated contract: `OPERATIONAL_PROFILE` (time zone, period lengths, conventions, the fixed schedule grace, policies).
* Admin UI (`/admin/schedules`): "New schedule" and "New schedule version" dialogs; the day-start list follows the chosen period
  length (`lib/operationalTime.dayStartOptions`) and a plain-language preview (`describeProfile`) states the number of periods,
  the first and last with their labels. The server validates again.
* CSV import: a file uses EITHER `hour` (0-23, the 00:00 / 60-minute grid only) OR `period_start`, an ISO-8601 instant with an
  explicit offset (`2026-12-10T06:30+06:00`); a local clock time alone is refused because a day that crosses midnight has the same
  time on two calendar dates. `date` stays the operational date; the server checks the period belongs to it and to the PBS's
  schedule (`period_invalid` otherwise). Duplicates are judged by the instant (the same instant with another offset is a
  duplicate). Two templates (hourly; by period start). Rejected rows are listed by period start time.
* End to end (`tests/integration/test_gate_end_to_end_api.py`): schedule and version created and assigned through the API; the
  entry screen shows 48 periods from 06:00 labelled 06:30 ... 06:00; bulk writes by period start (an hour label and a wrong date
  are rejected); submit and approve; the PBS report's 07:00 hour is the mean of its two halves (08:00 with one half is a partial
  feeder-hour); the Zone hour adds the standard PBS once (15 + 6 = 21); the forecasting dataset starts at 06:00 with the same mean.
* Not done in Task 10 (unchanged, recorded): an assignment is still required to start after today (U-15), so moving an existing
  PBS to a new profile takes effect tomorrow at the earliest; the anomaly scan reads all period lengths but no UI shows the
  `period_minutes` flag detail separately.

## Stage 10e notes
* Forecasting dataset (`app/ml/dataset.py`): `feeder_hours` = per (PBS, feeder, clock hour) the mean of the usable period values,
  kept only when complete (all periods present, one length, together 60 minutes); then feeders are aggregated per PBS hour as
  before (SUM drops PARTIAL hours). `hour_slots` replaces `period_slots`: an operational date owns the clock hours whose start
  lies in [its start, the next date's start), both from the PBS's schedule (`extract.extract_day_starts`, read from the current
  assignments: they change only from a future day, U-5). A day start off the hour (06:30) assigns a clock hour by its first
  minute; the entry extraction then reads one more operational date so the last hour can be complete. Standard data gives the
  same frame and hash as before (all existing ML tests passed unchanged apart from fixtures gaining `period_end_at`).
* Engine: `operational_day_start_utc(day, day_start_minute, tz)` (public form of the day anchor).
* Anomaly: `detect(series, params, period_minutes)` checks the series is on its grid, compares the same slot of earlier days
  (1440 / period readings per day) and counts flat-run elapsed time by the period (flag detail gains `period_minutes` off the
  60-minute grid only). The scan reads each entry's period length and runs one series per (feeder, measure, length).
* Tests: `tests/integration/test_gate_ml_api.py` (real extraction: 06:00 day, 30-minute means, halves never fill an hour; the scan
  reads period lengths), unit tests for slots, means, a U-5 cut, an off-hour day start, 15/30-minute detection and a feeder whose
  grid changes. Mutation checks: accepting incomplete hours fails 2 tests; ignoring the PBS day start fails 1.
* Not changed: features (lags/rolling windows are hourly), models, evaluation, forecast storage, the flat-run bounds (60 to
  10080 minutes are valid on every grid).

## Stage 10d notes
* One feeder-hour layer (`reports/repository.FEEDER_HOURS_SQL`) feeds the hourly/daily/monthly entity reports AND the TOU report,
  so the rule exists once. A report hour is the Asia/Dhaka CLOCK hour of `period_start_at`; every allowed grid fits inside clock
  hours. A feeder's hour = the mean of its periods in that hour, only when every period is present (same length, count x length
  = 60 minutes); otherwise the feeder-hour is missing (`HourlyRow.partial_feeder_hours`), never partly filled. This is GATE-2
  applied to reports, so reports and forecasting see the same hourly series. On the 00:00/60 grid a feeder-hour is one entry and
  its value is taken as is (sum of one row), so every pre-existing report test passed unchanged.
* The range filter is the calendar date of the hour (Asia/Dhaka), not the operational date. With a 06:00 day start the hour
  02:00 of operational date D is reported on D+1. On the standard grid the two are the same. Attribution to a PBS/Zone stays
  the entry's PBS (the assignment in force), so nothing about AGG-1 or the Zone rule changes. Entries are no longer grouped by
  `entry_hour`; `HourlyRow.entry_hour` is now the clock hour of `hour_start_at` (new field).
* "Split at a profile switch" needs no special code: the time axis is instants, and the U-5 takeover means an instant is
  entered under one grid only.
* TOU classifies clock hours with the existing hour table (built by the engine); a 15/30-minute peak period inside a MIXED hour
  is reported as MIXED (no allocation). `tou_logic` no longer refuses non-60-minute profiles and no longer names `entry_hour`.
* Completeness/missing/data quality count PERIODS: expected = the periods of the feeder-day's own schedule version (24 when
  the PBS had no schedule assignment that day: legacy history, U-1) minus the periods superseded by a next version starting the
  next day with an earlier day start (U-5). API fields renamed: `expected_periods`/`present_periods`/`any_status_periods`;
  missing rows carry `period_minutes`, `periods_expected/present/missing`, `missing_periods` (1-based numbers),
  `missing_periods_compact` (wall-clock ranges, e.g. `06:00-08:00`) and `periods_in_other_statuses`. The frontend tables and
  CSV were updated; the hourly table/CSV gained "Partial feeder-hours (excluded)".
* Tests: `tests/integration/test_gate_reports_api.py` (sub-hour means on the clock axis, partial feeders, a Zone summing a
  30-minute and a standard PBS at the same instant, the clock-date range, TOU on a 30-minute grid, completeness with 48 periods
  and the U-5 cut). Mutation checks: treating every feeder-hour as complete fails 2 tests; removing the U-5 cut fails 1.
* Not in 10d: a report at the native period grain (15/30-minute rows); the hourly view is the only one.

## Stage 10c notes
* Naming a period: `POST /entries` and `PUT /entries/bulk` items carry the operational date (`entry_date`) and EXACTLY ONE of
  `entry_hour` (accepted only on the 00:00/60-minute grid, BEGINNING or ENDING) or `period_start_at` (with a UTC offset; must be
  the exact start of a period of that operational date on the PBS's grid). Anything else is 422 `period_invalid`; naming it
  both ways is a 422 validation error. The server derives number, end, version and `entry_hour` (NULL off the standard grid).
  Pure logic: `data_entry/periods.resolve_period`.
* Entries are found by `(assignment_id, period_start_at)` (`repository.get_by_period_locked`); the entry repository no longer
  names `entry_hour` (moved to the guard's NEVER list).
* Editing an existing draft uses its STORED period (`periods.stored_period`), so off-grid entries are editable (the 10b 409 is gone).
* U-5 at a profile switch: the PBS's next schedule assignment takes over at the start of its first operational day
  (`periods.first_period_start`). A new write to a period of the old grid that would END after that instant is refused with
  422 `period_superseded`, and `/operational-time/effective` marks such periods `SUPERSEDED`. Example: a 06:00-day schedule
  until 2026-11-02 followed by a 00:00 schedule from 2026-11-03 -> the old day's 00:00-06:00 periods on 11-03 are superseded and
  those instants are entered under 2026-11-03. Existing entries are never moved or rewritten.
* `profile_from_version` no longer calls `require_standard`; schedule administration still does, so on a real database no
  non-standard version exists until stage 10f. The integration tests (`tests/integration/test_gate_entries_api.py`: 30-minute
  06:00 grid, ENDING labels, the U-5 takeover) create such versions in SQL. Mutation check: removing the takeover check from the
  create path makes the U-5 test fail.
* Frontend: the grid has one column per period the server lists (24/48/96), headed by the server's labels; column = period
  number - 1. Items are sent as `entry_hour` on the standard grid and as `period_start_at` elsewhere (`lib/operationalTime.toWireItems`).
  The grid freezes when the server's day is not a complete day of an allowed profile (`supportsGrid`). `SUPERSEDED` periods are
  closed with their own reason. Review, history and action dialogs show an entry's time range (`entryPeriodLabel`).
* Not in 10c: the CSV import still names periods by `hour`, so on a non-standard grid each row is refused by the server with
  `period_invalid` (no silent mapping); import by period start is part of stage 10f. Reports (`HourlyRow.entry_hour`) are stage 10d.

## Stage 10b notes
* U-5 at a profile switch: where an old and a new grid overlap (for example a 06:00 day replaced by a 00:00 day), both
  operational days can name the same instants. The UNIQUE period-start key means one instant can be entered only once per feeder
  assignment, so nothing is double counted. Which version is in force at an instant (the cut at the switch) is decided by the
  entry service in stage 10c.
* Attribution stays by operational date, as before: one operational day of a feeder belongs to one PBS. The data-model proposal
  attributed by start instant instead; with a 00:00 day start the two are identical.
* The application still refuses non-standard profiles (`require_standard`). Editing an entry without a legacy hour is refused
  with 409 `operational_schedule_unsupported` until stage 10c.
* Downgrade: it refuses while non-standard versions or entries without a legacy hour exist.
* Dev database `bpms` (0035 -> 0036, owner-approved, as the `bpms` owner login):
  * The new objects are present and the old ones are gone. `entry_hour` is nullable, and no entry has it NULL.
  * 0 entries are off their version's grid, and there are 0 non-standard schedule versions.
  * The revision count (9,851) and the entry checksum are unchanged.
  * `db_grants --verify`: "least-privilege role verified".
