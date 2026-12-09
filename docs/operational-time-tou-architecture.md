# Operational Time and TOU — Architecture (Task 0 / Task 0A, finalized)

**Status: SPECIFICATION ONLY. Operational-time and TOU functionality is NOT implemented.** Baseline: `bpms-phase11-fix21.zip` (the same baseline as the first Task 0 report; that report was **not** a Fix20 report and no Fix20→Fix21 comparison exists).
Revision: Task 0A, 2026-11-28 (supersedes the first Task 0 text of this file; corrections are listed in §2).
Companions: `operational-time-tou-data-model.md`, `-api-contract.md`, `-test-plan.md`.

Evidence labels used below: **[V]** verified in Fix21 source by reading/grep in this task · **[E]** existing behaviour · **[A]** user-approved decision · **[R]** recommendation (not approved) · **[?]** unverified/assumption · **[OPEN]** unresolved decision.

## 1. Inspection scope and limits

* Baseline extracted from the zip; **not a git repository** (`.git` absent), so `git status` could not be run and no change history exists. [V]
* Alembic head: **0020** (`0020_assignment_revisions.py`). [V]
* Newest handoff in the tree: `PROJECT_HANDOFF_v3.md` (older than `development_status.md`, which records D4 `anomalies:review`, G2, C8). [V]
* Only reading/grep was done. No database, no pytest, no npm, no migration was run; no ML/report output was inspected on real data. Tool outputs of the first Task 0 pass were re-checked, not trusted. [V]
* No TOU, holiday, or operational-grace functionality exists in `backend/app`, `backend/scripts` or `frontend/src` (searched `tou|holiday|grace|late_entry|is_late`; the only hits are an unrelated artifact-cleanup "grace_days", a comment that holiday features are absent, and anomaly wording). [V]

## 2. Verification of the previous Task 0 findings

| ID | Previous conclusion | Evidence from Fix21 | Status | Correction | Impact |
|---|---|---|---|---|---|
| F1 | Identity = assignment + entry_date + entry_hour | `migrations/0005_hourly_entries.py` (`entry_date date NOT NULL, entry_hour smallint NOT NULL`); `data_entry/models.py` docstring "Grain: assignment + entry_date + entry_hour" | **CONFIRMED** | none | Canonical key must be added without breaking this |
| F2 | Uniqueness uses the legacy identity | `uq_entry_assignment_date_hour UNIQUE (assignment_id, entry_date, entry_hour)`, `ck_entry_hour CHECK 0..23`, indexes `ix_entries_pbs_date_hour`, `ix_entries_feeder_date_hour` | **CONFIRMED** | none | Keep until consumers migrate |
| F3 | Future dates rejected, future hours of today may be accepted | `data_entry/service.py::_check_date` compares only `day > business_today(...)`; called for single create and `_bulk_one`; no hour comparison anywhere in the service; integration test `test_entries_api.py` only tests a date two days ahead | **CONFIRMED** | none | U-3 rule is a behaviour change (entries before period end are now rejected) |
| F4 | Convention may live on ML target definitions, not on entries | `ml_target_definitions.hour_convention` is **nullable**; `ml/target.py` defines `HOUR_BEGINNING` ([h:00,h+1:00)) and `HOUR_ENDING` ([h−1:00,h:00)); `ml/dataset.py::interval_start` shifts by 0 or 1 hour; `forecasting/service.py` resolves the convention at call time from the target **or a request override** when the target's is NULL; entries and `hourly_power_entries` carry no convention | **CONFIRMED, refined** | Convention is also resolvable per request when the target has none — so two requests can interpret the same rows differently | Strengthens U-2: ML must stop interpreting `entry_hour` for new data |
| F5 | Several consumers assume 24 slots/day | `reports/logic.py` `range(24)` (missing hours); `reports/repository.py` `count(*) * 24 AS expected_hours`, `present < 24`, `count(DISTINCT e.entry_hour)`; `ml/dataset.py` cross-joins `np.arange(24)`; `ml/anomaly.py` `flat_run_hours=24`, `24*days` padding; `ml/features.py` `MAX_HORIZON=24`, rolling windows 24/168; frontend `lib/entryGrid.ts` `HOURS = 24` and `EntryGridTable.tsx` | **CONFIRMED** | **Lag list in the first report was wrong.** Actual `LAGS_FROM_ORIGIN = (0,1,2,3,6,12,23,24,47,167)`, rolling 24/168, horizons 1..24 | Consumers need period-aware expected counts, not constants |
| F6 | Raw SQL/reporting/ML/anomaly/scoring/import/export/frontend depend on hourly structure | `entry_hour` appears in (non-test) `app/`: `core/db_errors.py`, `features/anomalies/scan.py`, `features/data_entry/{models,repository,schemas,service}.py`, `features/reports/{export,repository,schemas,service}.py`, `ml/{anomaly_scan,dataset,extract,target}.py`, `scripts/{demo_data,seed_demo}.py`; frontend `api/types.ts`, `lib/{entryGrid,entryImport,entryValidation,reports}.ts`, `features/data-entry/{ActionDialog,EntryReviewPage,ImportDialog,RevisionsDialog,SaveSummaryPanel}.tsx` | **CONFIRMED with corrections** | (a) **Scoring/actuals do not join on `entry_hour`**: `forecasting/forecast_service.py::_actuals` calls `build_dataset(...)`, so scoring inherits the dataset's convention logic. (b) **Anomaly scan stores label timestamps**, not interval instants: `ml/anomaly_scan.py::slot_timestamp(day, hour, tz)` builds an on-the-hour timestamp from the label and ignores convention (documented as "slot as typed"). The first report said anomaly rows are "already instants — good"; that is only true as label-instants | Anomaly rows and dataset need a defined bridge to `period_start_at` (Task 9) |
| F7 | Historical records need validation before backfill | `ml_target_definitions` audit result supplied by the user (§4); no entry-level convention evidence exists; no data inspected | **CONFIRMED (cannot be settled from source)** | Audit found 1 DRAFT row with NULL convention, no HOUR_ENDING row — this does **not** prove history is hour-beginning | Backfill remains an assessed, gated step (Task 9) |
| F8 | Corrections are append-only with reasons | `data_entry/workflow.py` marks CORRECT/RETURN `reason_required=True`; revisions are trigger-written; `service.py::_set_reason` does `set_config('app.change_reason', …, true)`; code comment states it **must** run before the entry is mutated because the Session autoflushes; static guard `tests/unit/test_entry_reason_order.py` checks the `transition` function | **CONFIRMED** | The guard covers `transition` only; any new write path that records a reason (late reason on create/update/bulk) needs its own ordering test | Task 6 must add equivalent guards |
| F9 | Canonical future identity `(assignment_id, period_start_at)` | Design proposal, consistent with `power_forecasts.target_ts` being an instant | **RECOMMENDATION [A as direction, details R]** | none | See §5 |
| F10 | Keep the legacy unique constraint until consumers are migrated | consistent with F2/F5/F6 | **CONFIRMED as sound** | none | See §10 |
| F11 (new) | Previous text said reports have hourly and daily grains only | `reports` has HOURLY/DAILY grains; **no monthly report exists**; "peak" in reports is `max()` of entered values per bucket (`*_peak_mw`) | **CONFIRMED / clarified** | Monthly and TOU reports are new work; the existing "peak" is not an approved peak-demand definition | New decision U-13 |
| F12 (new) | `≥ 3 chars` for the late reason (first report) | Existing reason fields: `reason: str \| None = Field(max_length=500)`; workflow requires a non-blank reason; no 3-char rule found for entry reasons (a 3-character minimum exists only for the assignment **reassign** reason in the frontend plan, a different field) | **UNSUPPORTED → REMOVED** | Use the existing rule (non-blank after trim, ≤ 500) via an injectable validator; a stricter minimum is U-14 | Task 1 |

Unsupported assumptions removed from the first report: the 3-character reason minimum; "grace 0–240 minutes" and "allowed durations {15,30,60}" as if approved (now [R] only, U-10); "classification by local calendar date" (now [OPEN] U-4).

## 3. Approved decisions [A]

### 3.1 Operational profile (initial and only supported profile)

| Setting | Value |
|---|---|
| Timezone | `Asia/Dhaka` |
| Operational day start | `00:00` |
| Period duration | 60 minutes |
| Convention | `HOUR_BEGINNING` (`BEGINNING`) — a period is identified by its start |
| Grace | 15 minutes |
| Late-entry policy | `ALLOW_REASON` |
| Schedule assignment | PBS level |

Period examples: 10:00–10:59 → identity 10:00; 23:00–23:59 → identity 23:00. Intervals are stored half-open `[start, end)`; "10:59" is display wording for the interval `[10:00, 11:00)`.

### 3.2 U-3 — entry availability and lateness (APPROVED — RESOLVED; not to be reopened)

```python
entry_available_at = period_end_at
grace_deadline_at  = period_end_at + timedelta(minutes=15)
is_late            = entry_timestamp > grace_deadline_at     # strictly greater
reason_required    = is_late
```

| Entry timestamp | Behaviour |
|---|---|
| `< period_end_at` | Reject — entry not yet available |
| `== period_end_at` | Allow, no reason |
| `> period_end_at` and `< grace_deadline_at` | Allow, no reason |
| `== grace_deadline_at` | Allow, no reason |
| `> grace_deadline_at` | Allow; reason **mandatory** (accepted only with a valid reason) |

Availability test is `entry_timestamp >= period_end_at`; lateness is strictly `>` (never `>=`). The grace period is **not** a cutoff. Application workflows use the authoritative server/database clock; the pure engine takes an explicit `now`.

### 3.3 U-2 (APPROVED) and U-1 (PARTIALLY INVESTIGATED)

* **U-2:** the operational schedule's convention is authoritative for **new** operational data; ML target-definition conventions must not override it or reinterpret new records. Existing target definitions are not silently modified; ML integration is a later task (Task 9). Historical ML datasets are assessed separately.
* **U-1:** user-run audit `SELECT id,name,version,status,hour_convention FROM ml_target_definitions WHERE hour_convention IS DISTINCT FROM 'HOUR_BEGINNING'` returned one row: `2, "DEMO-synthetic-demand", 1, DRAFT, NULL`. No HOUR_ENDING row. This does **not** establish that historical entries, imports or datasets follow HOUR_BEGINNING. Status: **PARTIALLY INVESTIGATED — historical data validation still required.** No target or data was modified.

### 3.4 TOU policy [A]

Categories PEAK / OFF_PEAK / SUPER_OFF_PEAK; assignment per PBS; weekends use the normal weekday bands; holidays use a configurable special override; if no holiday override applies the **normal schedule** applies and the result is marked as a **normal-schedule fallback** (never "all holidays SUPER_OFF_PEAK"); a period crossing a TOU boundary is split into actual segments; no allocation of hourly energy across categories; mixed-hour energy stays unallocated. Clock ranges are **configurable by the Super Admin; no default ranges are invented.** Activated TOU versions are immutable.

## 4. Operational-time architecture

### 4.1 Pure engine (Task 1, IMPLEMENTED) — no SQLAlchemy/PostgreSQL/FastAPI/HTTP/frontend imports

`app/shared/operational_time.py` (name [R]). Inputs are explicit: a `ScheduleProfile` value (timezone, day start, duration, convention, grace, policy), dates/instants, and `now`.

Functions: `operational_date(instant, profile)`, `period_for_instant`, `period_start/period_end(op_date, n)`, `periods_in_day`, `label(period)` / `period_for_label`, `availability(period, now)`, `grace_deadline(period)`, `evaluate_entry(period, now, reason)` → `{available, is_late, reason_required, accepted, problem}`, and `legacy_fields(period)` → `(entry_date, entry_hour)`.
Arithmetic is on the absolute timeline from the anchor (not local wall-clock addition). The engine rejects profiles outside the active capability tier (§4.4).

**Implemented in Task 1 (2026-11-28): `backend/app/shared/operational_time.py`** (standard library only; tests `backend/tests/unit/test_operational_time.py`). Public interface:
`ScheduleProfile` / `STANDARD_PROFILE` (only the approved profile is constructible; anything else raises `UnsupportedProfileError`), `period_for_instant(instant)`, `period_for_number(operational_date, n)`, `period_from_legacy(entry_date, entry_hour)`, `periods_in_day(operational_date)`, `entry_available_at(period)`, `grace_deadline_at(period)`, `validate_reason(reason, required)`, `evaluate_entry(period, now, reason=None, *, reason_validator=validate_reason)`. Results are frozen dataclasses: `OperationalPeriod` (`timezone, operational_date, period_number, start_at, end_at, convention`; properties `identity`, `label`, `entry_date`, `entry_hour`) and `EntryEligibility` (`evaluated_at, period_end_at, entry_available_at, grace_deadline_at, timing, reason_required, reason_check, outcome`; properties `is_available, is_late, accepted`). Domain errors (not HTTP): `NaiveDatetimeError`, `UnsupportedProfileError`, `InvalidPeriodError`, `IrregularOperationalDayError` (all `ValueError` subclasses via `OperationalTimeError`).
Behaviour as implemented: instants must be timezone-aware (naive rejected, never guessed) and are converted to Asia/Dhaka; datetimes returned are aware, in Asia/Dhaka. Availability `now >= period_end_at`; `is_late = now > period_end_at + 15 min` (strict); a reason is required only when late; reason validity = existing rule (non-blank after trim, length of the supplied text <= 500, no minimum) and the 500 limit also applies to an optional reason on an on-time entry (as the existing request schema does); an optional blank reason counts as not supplied. Outcomes: `NOT_AVAILABLE`, `ACCEPTED`, `REJECTED_REASON_REQUIRED`, `REJECTED_REASON_INVALID`; a late entry with a valid reason is `ACCEPTED`. Period arithmetic runs on the absolute UTC timeline from the Dhaka midnight anchor. **Operational days that are not exactly 24 hours long are rejected** (`IrregularOperationalDayError`): Bangladesh's 2009 daylight-saving days 2009-06-19 (23 h) and 2009-12-31 (25 h) in the system tz data; this is a limitation, not a policy. HOUR_ENDING, other timezones, other day starts, other durations and other grace values are NOT supported and are rejected explicitly. The engine is not yet called by any service, API, report, ML or frontend code.

### 4.2 Time storage and compatibility mapping

Instants `timestamptz`; `operational_date` date in the schedule timezone. Compatibility fields for the initial profile: `entry_date = operational_date`, `entry_hour = period_number − 1`. **Verified consistent with Fix21 [V]:** the migration comment and `ml/dataset.py::interval_start` define HOUR_BEGINNING as `ts = day + entry_hour hours`, identical to `period_start = op_date 00:00 + (period_number−1)·60 min`. It is an instruction only for the gated profile; it is **not** valid for non-midnight starts or sub-hour periods.

### 4.3 Schedules, versions, assignments, historical reproducibility

* `operational_schedules` (stable identity) → immutable `operational_schedule_versions` → effective-dated `pbs_operational_schedule_assignments` (see data model). A change creates a new version; versions are never rewritten.
* Entries record `schedule_version_id` and the computed `period_*` at write time, so a later schedule change never reinterprets history.
* New assignments must take effect after the current business date (strictly future), except the migration/initial assignment and the first assignment of a PBS without entries; backdating onto dates holding entries is rejected.
* Missing schedule at the write instant: fail closed with `OPERATIONAL_SCHEDULE_MISSING`; reports exclude that PBS's periods from expected counts and list it explicitly. Default assignment for newly created PBS is **[OPEN] U-7**.
* Assignment attribution: a period belongs to the feeder assignment covering its **start instant** (relevant only after non-midnight starts exist).

### 4.4 Capability gating

Initial release supports only `Asia/Dhaka`, 00:00, 60 min, BEGINNING, 15-min grace (grace value itself configurable, bound [R] U-10). Future capabilities — `HOUR_ENDING`, 30/15-minute periods, non-midnight day start — are **designed but unavailable**; each is released by its own migration relaxing a database CHECK, only after every consumer in §6 supports it. Documentation and UI must not present them as available.

### 4.5 Transition periods (risks, not an approved policy)

Changing day start, duration, convention or timezone makes the old and new period grids disagree (a 00:00 grid and a 19:30 grid share no boundary; a changeover can leave a gap or overlap; hour labels change meaning; ML lags and expected counts change). Under the initial profile a version change (e.g. grace only) leaves the grid identical, so no transition exists. [R] recommended future design: store assignment instants `starts_at/ends_at`, require exact abutment, represent the residual stretch as one explicit TRANSITION period with its own `period_end_at`, exclude it from ML windows. **[OPEN] U-5 — no transition policy is approved; Task 1–9 need none; the day-start/duration capability stays gated until decided.**

### 4.6 Late-entry behaviour across write paths [A formulas, R application]

Applies to writes that set/change measurement values, judged against the server clock:
create, update of DRAFT, bulk upsert (per item; request-level reason applies only to late items; late items without a valid reason are rejected per item), CSV import (via bulk). Workflow transitions are not value writes. CORRECT keeps its existing mandatory reason and permission and gets **no extra lateness gate** [R]. Late data is flagged (`is_late`) and not excluded from reports or ML by this work. Reason validity = existing rule (§2 F12). The reason must be set **before** the entry object is mutated (F8) and its ordering needs a static guard test.

## 5. Canonical period identity

Options considered: (A) reinterpret legacy fields — fails sub-hour, non-midnight and convention ambiguity; (B) `(assignment, operational_date, period_number)` — label-based, changes meaning across versions; **(C/D) `(assignment_id, period_start_at)` plus stored `period_end_at`, `operational_date`, `period_number`, `schedule_version_id`** — chosen [A direction]. `period_end_at` is stored so irregular future periods are representable and reports need no schedule join. `entry_date`/`entry_hour` remain as compatibility fields. The new unique key is introduced as a **partial unique index `WHERE period_start_at IS NOT NULL`** until legacy rows are backfilled (Task 9); duplicates against NULL-period legacy rows are still stopped by the retained legacy unique because new rows also populate `entry_date`/`entry_hour`. The legacy unique and `ck_entry_hour` are dropped only in the final gate-relaxation step.

## 6. Consumers that must become period-aware (checklist, from §2 F5/F6)

| Consumer | Fix21 dependence | Task |
|---|---|---|
| Entry service/repo/schemas/db_errors | `(entry_date, entry_hour)` keys, `_check_date` | 6 |
| Reports, completeness, missing data, export | 24-slot SQL and `range(24)`; hour columns | 8 |
| Monthly / TOU / holiday reports | do not exist | 8 |
| Frontend grid, import, review, reports | `HOURS = 24`, hour labels | 7 |
| ML extract/dataset/features/evaluation | fixed hourly axis, target convention, lags/horizons | 9 |
| Anomaly scan | label timestamps, `flat_run_hours=24` | 9 |
| Scoring/actuals | via `build_dataset` | 9 |
| Seed/demo data | `entry_hour` | 3 or 6 |
A grep-based guard test (allowlist of files that may mention `entry_hour`) tracks this migration.

## 7. TOU architecture

* **Entities:** `tou_schedules` → immutable `tou_schedule_versions` (DRAFT → ACTIVE → RETIRED) → `tou_time_bands` (day type NORMAL/HOLIDAY; minute-of-day start + duration; midnight-crossing allowed) ; `tou_holiday_overrides`/calendar entries (append-only); `pbs_tou_schedule_assignments` (effective-dated, non-overlapping). Weekends have **no** separate day type.
* **Validation (pure, re-checked at activation):** each defined day type fully covers 1440 minutes, no overlap, NORMAL mandatory; HOLIDAY optional.
* **Holiday handling:** holiday determined from the approved holiday calendar; if the schedule version has no HOLIDAY bands, NORMAL bands apply and provenance = `NORMAL_FALLBACK`; a direct override has provenance `HOLIDAY_OVERRIDE`; otherwise `NORMAL`. Which calendar date governs a period/band that crosses midnight was **[OPEN] U-4**, **now APPROVED (2026-12-03): each minute by its own Asia/Dhaka date** (the text that follows is the original reasoning) — no rule is invented; the engine takes the holiday predicate as input and Task 2 may be written against an explicit parameter or ship with a fixture-only rule flagged as non-final.
* **Classification result:** ordered half-open segments, each `{start, end, category, tou_schedule_version_id, provenance}`; period classification ∈ {PEAK, OFF_PEAK, SUPER_OFF_PEAK, MIXED, UNCLASSIFIED}. MIXED = more than one category among segments; UNCLASSIFIED = no applicable version/assignment. Deterministic for identical inputs; adjacent segments neither overlap nor leave gaps.
* **Energy/values:** no proportional allocation and no estimation. A value is attributed to a category only when its whole period is that category; MIXED and UNCLASSIFIED values stay in their own unallocated lines. Reports distinguish measured, estimated (none exist yet), mixed/unallocated and missing; **missing is never zero.** MWh is not derived (meaning of MW is **[OPEN] U-6**).
* **Reproducibility:** classification is computed on read from immutable versions, the effective PBS assignment, and the holiday set; reports echo the version ids and a `holiday_as_of` input. Retroactive holiday additions are allowed only as audited append-only rows [R]; see U-9.

**Implemented in Task 2 (2026-11-28): `backend/app/shared/tou.py`** (stdlib + `app.shared.operational_time` only; tests `backend/tests/unit/test_tou.py`, 38 cases). Public interface: `TimeBand(day_type, category, start_minute, duration_minutes)` (a band may cross midnight), `validate_bands(bands)` (dry run returning `BandProblem(kind GAP|OVERLAP|MISSING_NORMAL, day_type, from_minute, to_minute)`), `TouScheduleVersion(version_id, bands, timezone="Asia/Dhaka")` (validated and immutable; raises `TouValidationError` with `.problems`), `classify_interval(start_at, end_at, schedule | None, *, holiday_basis, holidays=frozenset())` and `classify_period(period, schedule, *, holiday_basis, holidays)`. Results are frozen: `TouClassification(start_at, end_at, classification, segments, tou_schedule_version_id)` with properties `category` (only for a pure interval), `is_mixed`, `has_fallback`, `has_holiday_override`; `TouSegment(start_at, end_at, category, tou_schedule_version_id, provenance)`; enums `TouCategory`, `DayType`, `Provenance` (`NORMAL`, `HOLIDAY_OVERRIDE`, `NORMAL_FALLBACK`), `Classification` (`PEAK`, `OFF_PEAK`, `SUPER_OFF_PEAK`, `MIXED`, `UNCLASSIFIED`).
As implemented: weekends use the NORMAL bands (no weekday logic exists); a holiday uses the HOLIDAY bands when the schedule has them (`HOLIDAY_OVERRIDE`), otherwise the NORMAL bands with `NORMAL_FALLBACK` (never blanket off-peak); intervals are half-open and split at every band and day boundary; neighbouring segments with the same category AND the same provenance are merged (so a midnight-crossing band is one segment, while a provenance change splits it); MIXED = segments of more than one category; no schedule -> UNCLASSIFIED with no segments; **no value, MW or energy is an input or output**, so nothing can be allocated; **no default band ranges exist** (the tests use labelled fixtures only). Holidays arrive as an already-resolved set of local dates (the caller resolves the calendar "as of" an instant). **U-4 is APPROVED (BPMS-DEC-001, 2026-12-03; implemented and tested in B6)**: each minute is classified by its own Asia/Dhaka calendar date, so a period or band crossing midnight is split by date for the holiday decision and never classified from its starting date; `holiday_basis` stays a required keyword whose only (approved) member is `MINUTE_DATE`; any other value raises `UnsupportedHolidayBasisError`. Like Task 1 it rejects naive datetimes, non-Asia/Dhaka versions and calendar days that are not 24 hours long. The engine is not called by any service, API, report or frontend code; persistence, activation/immutability enforcement, PBS and holiday-calendar assignment remain Tasks 4-5.

## 8. Security and authorization

* Candidate permissions `schedules:read` / `schedules:manage`. **Naming check [V]:** existing permissions use `resource:action` (`users:read|manage`, `master_data:read|manage`, `entries:*`, `forecast:*`, `anomalies:review`, `audit:read`). `schedules:*` fits the convention but is **not final** until Task 5 confirms against the permission contract. Seed to SUPER_ADMIN only in a **new** migration; never edit 0007/0019.
* Manage operations require **both** the permission and super-admin authority checked in the service (a pure rule), so a custom role granted `schedules:manage` cannot manage. Backend authorization is authoritative; the frontend only hides controls.
* Non-admin users need the effective schedule of their **own PBS** to render entry screens: a scoped read endpoint requiring existing `entries:read`/`entries:write`; scope from the authenticated user, 404 across PBS.
* No multi-role (B9) work; role model, custom roles, D4/G2 untouched.
* Audit: every schedule/TOU/holiday/assignment change and every late write is audited (existing service, secret redaction unchanged); entry revisions record server receive time and late-write marker.

## 9. Reporting and business requirements coverage (§11 of the Task 0A brief)

| Requirement | Treatment |
|---|---|
| Operational-time-aware daily/monthly | Daily exists as `DAILY` grain (by `entry_date`); **monthly does not exist** — new in Task 8 |
| TOU-aware daily/monthly, hourly TOU profile, holiday report | New in Task 8 on the classification engine |
| PBS/grid/feeder comparisons | PBS/Grid/Zone reports exist; feeder-level comparison not verified as existing — to be confirmed in Task 8 [?] |
| Peak demand | **[OPEN] U-13** — existing `*_peak_mw` is `max()` of entered values per bucket, not an approved definition; do not label it "peak demand" |
| Mixed/unallocated, estimated vs measured | MIXED/UNCLASSIFIED lines; no estimated values exist; flags carried through |
| Missing ≠ 0 | Existing behaviour (null) retained |
| Completeness only after availability | Expected periods count only periods with `period_end_at ≤ now` (U-3 availability); consistent with the entry rule |
| Exports match reports | Export reuses the report query/filters/totals (existing `export.py` shares the service path [?] — confirm in Task 8) |
| Reconciliation on mutually exclusive buckets of the same quantity | Σ(PEAK+OFF_PEAK+SUPER_OFF_PEAK) + MIXED + UNCLASSIFIED = total, per measure |
| Historical reports use the version in effect then | Stored `schedule_version_id` and assignment-effective TOU version |

## 10. Migration and rollout summary (see data model for detail)

Expand → migrate consumers → relax, with the gate CHECKs. New entry columns are nullable; new writes populate them; **backfill is Task 9**, preceded by a historical-data assessment (U-1 partially resolved). Legacy unique retained until last. Downgrades refuse when non-gated or transition data exist.

## 11. Implementation sequence (revised to the Task 0A order)

| Task | Scope | Depends on |
|---|---|---|
| 0A | This reconciliation | — |
| 1 | Pure operational-time engine (+ U-3 boundary tests, mutation tests) — **implemented 2026-11-28; verified with a stand-in runner, not real pytest/ruff/mypy** | none |
| 2 | Pure TOU classification engine — **implemented 2026-11-28; verified with a stand-in runner, not real pytest/ruff/mypy** | Task 1 types; U-4 handled as explicit input |
| 3 | Operational schedule data model + migrations 0021 (schedules/versions/assignments) and 0022 (nullable period columns on entries; no backfill) — **written 2026-11-28; NEVER executed against PostgreSQL** (static and unit checks only); refinements in data-model section 7 | 1; real PostgreSQL for completion |
| 4 | TOU data model + migration 0023 — **written 2026-11-28; NEVER executed against PostgreSQL** (static and unit checks only); notes in data-model section 8 | 2, 3 |
| 5 | Schedule/TOU admin APIs, permissions (migration 0024), audit, contract regen — **written 2026-11-29; NEVER executed** (static, pure-rule and mutation checks only); see api-contract section 7 | 3, 4; U-7, U-10 |
| 6 | Entry availability and late-entry enforcement; period population; bulk/import | 1, 3, 5 |
| 7 | Frontend operational-time and TOU integration | 5, 6 |
| 8 | Reporting, analytics, exports (period-aware, monthly, TOU) | 6, 2/4; U-6, U-13 |
| 9 | Historical compatibility, backfill assessment/migration, ML + anomaly integration | 6, 8; U-1 completion, U-2 |
| 10 | Full integration, regression, final verification; gate relaxation steps if approved | all |

Task 1 and Task 2 have no database dependency and can be verified with the stand-in runner (real pytest preferred).

## 12. Risks

Backfill mislabelling (U-1 open); report SQL regressions (golden comparisons); consumer drift after gate relaxation (grep guard); lateness ordering bug (autoflush) in new write paths; behaviour change for operators (no entry before period end); unverified PostgreSQL behaviour (all SQL) — real-DB runs are completion gates for Tasks 3, 4, 6, 8, 9.

## 13. Open decisions register

| ID | Question | Evidence | Status | Blocks | Recommendation | If deferred |
|---|---|---|---|---|---|---|

**U-1, U-5, U-6, U-7, U-9, U-10, U-12, U-13 and U-14 are DECIDED in `docs/decisions.md` (2026-12-09); the OPEN markers below are history.**

| U-1 | Do historical entries/imports/datasets follow HOUR_BEGINNING? | audit: 1 DRAFT target, NULL convention, no ENDING row; no entry-level evidence | **PARTIALLY INVESTIGATED** | Task 9 backfill only | Validate entry/import provenance and dataset use before backfill | Legacy rows keep NULL period columns; reports keep using legacy fields |
| U-2 | Which convention governs new data? | user decision | **APPROVED** | — | Schedule convention authoritative | — |
| U-3 | Availability and lateness semantics | user decision | **APPROVED — RESOLVED** | — | Section 3.2 | — |
| U-4 | Holiday date for periods/bands crossing midnight | each minute by its own Asia/Dhaka date (approved 2026-12-03) | RESOLVED (B6) | Task 2 final rule; not Task 1 | Decide governing date (minute's calendar date vs operational date) | Task 2 takes it as an explicit parameter; no production use |
| U-5 | Transition policy for day-start/duration/convention/timezone change | none | OPEN | Gate relaxation only | TRANSITION period (§4.5) | Capability stays gated |
| U-6 | Are MW values period averages or instantaneous? | none | OPEN | Any MWh/energy output | Keep MW-only | No energy fields |
| U-7 | Default schedule for newly created PBS | none | OPEN | Task 5 UX | Explicit assignment + bulk helper | New PBS blocked from entry until assigned |
| U-8 | Anomaly flat-run threshold for non-hourly periods | elapsed-time threshold, versioned (migration 0029, 2026-12-09); `PERIOD_MINUTES=60` until the GATE | APPROVED, IMPLEMENTED for 60-minute periods | Task 9 / gate relaxation | Duration-based threshold | Unchanged for 60-min |
| U-9 | Holiday calendar ownership, retroactive edits | none | OPEN | Task 4/5 | National calendar, append-only, audited | No holiday overrides usable |
| U-10 | Grace bounds, allowed durations | none | OPEN (defaults [R]) | Task 5 validation | 0–240 min; {15,30,60} when unlocked | Only the approved 15 min/60 min accepted |
| U-11 | Pre-entry of in-progress period | covered by U-3 | **RESOLVED by U-3** (rejected before period end) | — | — | — |
| U-12 | Need for assignment as-of history table | entries store version | OPEN, low | none | No in first release | Audit snapshots only |
| U-13 | Approved peak-demand definition and source | existing `*_peak_mw` = max of entered values | OPEN | Peak reporting in Task 8 | Obtain definition | Peak not reported under that name |
| U-14 | Late-reason minimum length/format | existing rule: non-blank, ≤ 500 | OPEN (existing rule used) | none | Keep existing rule | Existing rule applies |

**Blocking assessment for Task 1:** none of the open items blocks Task 1 (pure engine uses only approved values, an injectable reason validator, and explicit `now`). U-1 blocks only backfill (Task 9); U-4 blocks only the final holiday rule in Task 2; U-7/U-10 touch Task 5.
