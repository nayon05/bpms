# Operational Time and TOU — API Contract (Task 0 / 0A, finalized)

**FUTURE CONTRACT — nothing here is implemented in Fix21** (verified: no schedule, TOU, holiday, grace or late-entry route exists). Baseline `bpms-phase11-fix21.zip`; implemented by Tasks 5–8. All paths under `/api/v1`. Conventions unchanged: error envelope `{"error": {code, message, request_id, details?}}`, lists `{items, total, limit, offset}`, Decimals as JSON strings, instants as ISO-8601 with offset, 404 (not 403) across PBS scope. `U-n` refer to `operational-time-tou-architecture.md` §13. Existing public contracts are preserved; only additive optional fields are introduced.

## 1. Compatibility policy for existing endpoints

Existing request/response shapes are **preserved**; additions are optional fields.

| Endpoint | Change | Compatibility |
|---|---|---|
| `GET /entries`, `GET /entries/{id}`, create/patch responses | add `period_start_at`, `period_end_at`, `operational_date`, `period_number`, `schedule_version_id`, `period_label`, `is_late`, `late_reason` | additive; `entry_date`, `entry_hour` remain and keep their meaning under the gated profile |
| `POST /entries`, `PATCH /entries/{id}` | optional `late_reason`; input may use `(feeder_id, entry_date, entry_hour)` (legacy) **or** `(feeder_id, period_start_at)` — exactly one form | legacy form accepted while the gate holds; after the gate-relaxation step the legacy form is rejected 422 `LEGACY_HOUR_KEY_UNSUPPORTED` for PBS on non-default profiles |
| `PUT /entries/bulk` | per item same dual key; optional request-level `late_reason`; per-item result adds `outcome` `REJECTED` with `reason_code` `LATE_REASON_REQUIRED` / `ENTRY_NOT_AVAILABLE` / `OPERATIONAL_SCHEDULE_MISSING`; `bulk_entry_max_items` unchanged | additive |
| `GET /reports/*`, completeness, missing-data | meta adds `period_minutes` per PBS (or `mixed`), `schedule_version_ids`; new optional `group_by=tou`; hourly grain continues to emit `entry_date/entry_hour` columns while the gate holds and adds `period_start_at` | additive; `expected` counts now schedule-driven (still 24/day under the gated profile) |
| `GET /meta` | allowlist (`PUBLIC_SETTINGS`) is **not** extended; operational policy is served by the scoped endpoint below | no change |
| `GET /forecasting/*`, `/anomalies` | no contract change; ordering/joining internals move to instants | none |

Error codes added: `OPERATIONAL_SCHEDULE_MISSING` (409), `ENTRY_NOT_AVAILABLE` (422), `LATE_REASON_REQUIRED` (422), `PERIOD_NOT_ON_GRID` (422: instant is not a period start for the schedule), `LEGACY_HOUR_KEY_UNSUPPORTED` (422), `SCHEDULE_IN_USE` (409), `ASSIGNMENT_OVERLAP` (409), `ASSIGNMENT_BACKDATED` (409), `TOU_COVERAGE_INVALID` (422, `details` lists gaps/overlaps in minutes), `TOU_VERSION_NOT_ACTIVE` (409), `HOLIDAY_EXISTS` (409).

## 2. Operational time

### 2.1 Read (any authenticated user with `entries:read` or `entries:write`; scope-restricted)

`GET /operational-time/effective?pbs_id=&on=YYYY-MM-DD`
* `pbs_id` optional for scoped users (defaults to own PBS; a different PBS → 404); required for SUPER_ADMIN.
* Response:
```json
{
  "pbs_id": 7, "on": "2026-12-01", "server_time": "2026-12-01T09:04:11.482+06:00",
  "schedule": {"id": 1, "schedule_key": "STANDARD-60-BEGINNING", "version_no": 1,
    "timezone": "Asia/Dhaka", "day_start": "00:00", "period_minutes": 60,
    "period_convention": "BEGINNING", "grace_minutes": 15, "late_entry_policy": "ALLOW_REASON"},
  "operational_date": "2026-12-01",
  "periods": [{"period_number": 1, "label": "00", "start_at": "...", "end_at": "...",
               "state": "ENDED_ON_TIME_WINDOW|ENDED_LATE|NOT_ENDED", "deadline_at": "..."}]
}
```
`404` when the PBS has no schedule for the date → body code `OPERATIONAL_SCHEDULE_MISSING`. `server_time` lets the UI show the authoritative clock; the UI must not decide lateness itself (it may display it; the server decides).

### 2.2 Administration (SUPER_ADMIN only; `schedules:read` / `schedules:manage` **and** an `is_super_admin` check in the service)

| Method / path | Purpose |
|---|---|
| `GET /operational-schedules` | list schedules with their versions |
| `POST /operational-schedules` | create a schedule identity `{schedule_key, description}` |
| `POST /operational-schedules/{id}/versions` | create a new immutable version `{timezone, day_start, period_minutes, period_convention, grace_minutes, late_entry_policy}`; `version_no` auto-increments; values outside the active capability gate (only Asia/Dhaka, 00:00, 60, BEGINNING today) → 422 `PROFILE_NOT_SUPPORTED` listing the supported set; `HOUR_ENDING`, 30/15-minute periods and non-midnight start are **not available** in the first release |
| `GET /operational-schedules/{id}` | detail incl. count of assignments |
| `GET /pbs-operational-assignments` | filters `pbs_id`, `schedule_version_id`, `as_of` |
| `POST /pbs-operational-assignments` | `{pbs_id, schedule_version_id, effective_from, effective_to?}`; `effective_from` must be after today (except first assignment of a PBS with no entries) |
| `POST /pbs-operational-assignments/change` | transactional: `{pbs_id, schedule_version_id, effective_from, reason}` closes the open assignment the day before and opens the new one (mirrors network-assignments reassign); returns both rows |
| `POST /pbs-operational-assignments/assign-missing` | `{schedule_version_id, effective_from}` assigns to every PBS lacking a schedule (explicit bulk action, U-7); returns per-PBS results |
| `DELETE /pbs-operational-assignments/{id}` | only when no entries reference the PBS in the range and the row is in the future; otherwise `SCHEDULE_IN_USE` |

There is **no PATCH/PUT/DELETE of a schedule version.**

## 3. Lateness semantics in entry writes (contract summary)

Given `now` = authoritative server/database clock (never a client value), `E` = `period_end_at`, `g` = `grace_minutes` of the version resolved for that period:
* `now < E` → 422 `ENTRY_NOT_AVAILABLE` (availability test is `now >= E`).
* `E ≤ now ≤ E + g` (inclusive at both ends) → accepted, `is_late=false`, no reason.
* `now > E + g` (strictly greater) → accepted **only with a valid `late_reason`**, else 422 `LATE_REASON_REQUIRED`; stored with `is_late=true`.
* Reason validity = U-14 (approved, amended 2026-12-03): 10 to 200 meaningful characters, counted after trimming whitespace; applies to NEW input only (stored reasons up to the old 500 limit are never touched). `ALLOW_REASON` never rejects a late entry that carries a valid reason; the grace period is not a cutoff.
The response echoes `is_late`, `late_reason`, `server_received_at`.

Mapping from the implemented domain engine (`app/shared/operational_time.py`, Task 1; not yet wired to any route): outcome `NOT_AVAILABLE` → 422 `ENTRY_NOT_AVAILABLE`; `REJECTED_REASON_REQUIRED` (late, reason missing/blank) → 422 `LATE_REASON_REQUIRED`; `REJECTED_REASON_INVALID` (reason under 10 or over 200 meaningful characters) → 422 `late_reason_invalid` (a missing or blank reason stays `late_reason_required`); `NaiveDatetimeError`/`InvalidPeriodError`/`UnsupportedProfileError`/`IrregularOperationalDayError` → server-side programming/configuration errors or 422 for client-supplied keys, decided in Task 6. A later value edit that is itself late must carry a reason again; the reason is stored on the revision. Clients may not set `is_late`.

## 4. TOU

### 4.1 Administration (SUPER_ADMIN only, same permission pair)

| Method / path | Purpose |
|---|---|
| `GET /tou-schedules`, `GET /tou-schedules/{id}` | versions with bands |
| `POST /tou-schedules` | create a TOU schedule identity and a DRAFT version `{schedule_key, description, bands:[{day_type, category, start_minute, duration_minutes}]}`; **no default bands exist — the Super Admin supplies every range** |
| `PUT /tou-schedules/{id}/bands` | replace bands (DRAFT only) |
| `POST /tou-schedules/{id}/validate` | dry-run: returns `{valid, problems:[{day_type, kind:GAP|OVERLAP|MISSING_NORMAL, from_minute, to_minute}]}` |
| `POST /tou-schedules/{id}/activate` | validates then freezes; 422 `TOU_COVERAGE_INVALID` otherwise |
| `POST /tou-schedules/{id}/retire` | ACTIVE → RETIRED (cannot be newly assigned) |
| `GET /tou-holidays?year=` , `POST /tou-holidays` `{holiday_date, name, reason}` , `POST /tou-holidays/{id}/revoke` `{reason}` | append-only holiday calendar |
| `GET /pbs-tou-assignments`, `POST /pbs-tou-assignments`, `POST /pbs-tou-assignments/change`, `POST /pbs-tou-assignments/assign-missing` | same contract as operational assignments with `tou_schedule_version_id` |

### 4.2 Classification and reporting (`reports:read`, PBS scope enforced)

`GET /tou/classify?pbs_id=&start_at=&end_at=` — returns segments for an arbitrary window (diagnostic):
```json
{"pbs_id": 7, "tou_schedule_version_id": 3, "holiday_as_of": "2026-12-01T09:04:11+06:00",
 "segments": [{"category": "OFF_PEAK", "start_at": "...", "end_at": "...", "minutes": 30},
              {"category": "PEAK", "start_at": "...", "end_at": "...", "minutes": 30}],
 "classification": "MIXED", "allocation": "UNALLOCATED"}
```
`GET /reports/tou` — params: `entity` (`PBS|GRID|ZONE`), `grain` (`HOURLY|DAILY`, limits as existing), `date_from`, `date_to`, `status` (repeated, existing semantics), optional entity id, optional `holiday_as_of` (default now). Response rows per entity and per bucket:
```json
{"meta": {"tou_schedule_version_ids": [3], "holiday_as_of": "...", "energy": null,
          "warnings": ["MW values are reported as recorded; no energy is derived", "MIXED and UNCLASSIFIED periods are not allocated to a category"]},
 "items": [{"entity_id": 7, "bucket": "PEAK|OFF_PEAK|SUPER_OFF_PEAK|MIXED|UNCLASSIFIED",
            "period_count": 120, "expected_period_count": 180,
            "received_from_grid_mw": {"sum": "...", "avg": "...", "max": "..."}, "local_generation_mw": {...},
            "loadshed_mw": {...}, "loss_mw": {...}, "demand_mw": {...}}],
 "total": {"...": "equals the sum of all buckets"}}
```
Invariant: the buckets of one entity sum exactly to that entity's total (tested). Missing values are `null`, never `0`. No energy fields exist.
`GET /reports/tou/segments` (optional) lists the split segments of the MIXED periods for transparency.

Classification responses include per-segment `provenance` (`NORMAL`, `HOLIDAY_OVERRIDE`, `NORMAL_FALLBACK`) so a fallback is distinguishable from a direct override; the governing date for midnight-crossing holiday handling is U-4 (not final). Peak demand is **not** exposed under that name until U-13 is decided; existing `*_peak_mw` fields keep their current meaning. Monthly grain (`grain=MONTHLY`) is new and added in Task 8. Completeness counts only periods with `period_end_at <= now`. Exports use the same filters and totals as their report.

Grid and Zone views classify each entry by **its own PBS's** TOU assignment (a Grid can span PBS with different TOU versions); the response lists every version used.

## 5. Contract and generated artefacts

* New permissions added to the generated contract (`src/contract/generated.ts`): `SCHEDULES_READ`, `SCHEDULES_MANAGE`; `check:contract` and `check:docs` regenerate.
* New vocabularies: `PERIOD_CONVENTIONS`, `LATE_ENTRY_POLICIES`, `TOU_CATEGORIES`, `TOU_DAY_TYPES`; new limits: `GRACE_MINUTES_MAX`, allowed `PERIOD_MINUTES` for the current tier.
* OpenAPI diff (`gen:api`) is a task gate; types for Decimal fields remain strings.

## 6. Authorization matrix (summary)

| Action | Permission | Extra rule |
|---|---|---|
| Read own effective schedule | `entries:read` or `entries:write` | own PBS only (404 otherwise) |
| Any schedule / TOU / holiday / assignment write | `schedules:manage` | `is_super_admin` required in service |
| Read schedule and TOU admin lists | `schedules:read` | SUPER_ADMIN only by seed |
| TOU report / classify | `reports:read` | PBS scope from authenticated user |
| Entry writes | existing `entries:*` | schedule resolved server-side; client PBS never trusted |

Audit actions: `schedule.create`, `schedule_assignment.create|change|delete`, `tou.create|activate|retire`, `tou_assignment.*`, `holiday.add|revoke`, `entry.late_write`.

## 7. Task 5 as built (2026-11-29) - SUPERSEDES the proposals in sections 2.2 and 4.1 where they differ
**Implemented in `backend/app/features/schedules/` (router.py, router_tou.py, service.py, service_tou.py, rules.py, schemas.py, repository.py); WRITTEN, NEVER EXECUTED (no FastAPI/SQLAlchemy/PostgreSQL in the sandbox).** All under `/api/v1`. Reads need `schedules:read`; every other verb (including the activation dry run) needs `schedules:manage` AND the SUPER_ADMIN role (checked again in the service, so a custom role holding the permission gets 403). Both permissions are seeded to SUPER_ADMIN only (migration 0024). Today's date is the business date (Asia/Dhaka) computed on the server.

| Method and path | Purpose |
|---|---|
| `GET/POST /operational-schedules` | list schedules with their versions; create a schedule identity `{schedule_key, description}` |
| `POST /operational-schedules/{schedule_id}/versions` | new immutable version; every profile field is required; only the approved profile is accepted |
| `GET/POST /pbs-operational-assignments`, `POST .../change`, `POST .../assign-missing`, `DELETE .../{id}` | effective-dated PBS assignments (filters `pbs_id`, `schedule_version_id`, `as_of`) |
| `GET/POST /tou-schedules`, `GET /tou-schedules/{schedule_id}`, `POST /tou-schedules/{schedule_id}/versions` | TOU schedules; `POST /tou-schedules` creates the schedule AND its first DRAFT version (bands optional) |
| `GET /tou-schedule-versions/{version_id}`, `PUT .../bands`, `POST .../validate`, `POST .../activate`, `POST .../retire` | band editing (DRAFT only), dry run, activation, retirement |
| `GET/POST /tou-holidays`, `POST /tou-holidays/{holiday_id}/revoke` | append-only holiday calendar (`year`, `include_revoked`) |
| `GET/POST /pbs-tou-assignments`, `POST .../change`, `POST .../assign-missing`, `DELETE .../{id}` | PBS TOU assignments (ACTIVE versions only) |

Differences from sections 2.2/4.1: version creation is `POST /operational-schedules/{id}/versions` (not `.../operational-schedules` with a key); TOU versions are addressed as `/tou-schedule-versions/{version_id}` (the earlier `/tou-schedules/{id}/bands` was ambiguous); **error codes are lowercase snake_case like the existing envelope** (`unauthorized`, `not_found`), not the upper-case names proposed earlier. Codes added: `profile_not_supported` (422), `assignment_backdated` (409), `assignment_overlap` (409), `schedule_in_use` (409), `nothing_to_change` (409), `tou_coverage_invalid` (422), `tou_version_not_active` (409), `tou_version_not_draft` (409), `holiday_exists` (409), `holiday_already_revoked` (409); database conflicts (unique, overlap, immutability) surface as the generic 409 with the mapped message. `assign-missing` returns one item per PBS (`CREATED`, or `SKIPPED` with `code` and `message`); a PBS that already has any assignment is not touched.
Date rules (Task 0A section 4.3, `rules.py`): a new assignment must start AFTER today, except the FIRST assignment of a PBS that has no entries, which may start on or after the earliest date one of its feeders is assigned; a PBS that already has entries gets no exception for OPERATIONAL schedule assignments (U-15 applies to TOU assignments only, see below); a `change` ends the covering assignment the day before and opens a new open-ended one in one transaction (reason of 3+ characters, like the existing reassign); only an assignment that has not started can be deleted. Audit actions written with every change: `schedule.create`, `schedule_version.create`, `schedule_assignment.create|change|assign_missing|delete`, `tou.create|version_create|bands_replace|activate|retire`, `holiday.add|revoke`, `tou_assignment.create|change|assign_missing|delete`.
NOT included (later tasks): `GET /operational-time/effective` (Task 6/7), `/tou/classify` and `/reports/tou` (Task 8).

## 8. Task 6 as built (2026-12-02) - entry availability and late-entry enforcement. WRITTEN; integration tests NOT RUN by the assistant

**Endpoints changed (all additive; `entry_date`/`entry_hour` keep their meaning).**
* `POST /entries`, `PATCH /entries/{id}`: optional `late_reason` (10 to 200 meaningful characters when it is needed, i.e. when the write is late; ignored but still refused above 200 otherwise; the request-size guard stays 500). `PUT /entries/bulk`: optional request-level `late_reason`, applied only to the items that turn out to be late; the per-item `late_reason` inherited from the create schema is ignored in bulk. Per-item result adds `late` (this write was late).
* Responses add `period_start_at`, `period_end_at`, `operational_date`, `period_number`, `schedule_version_id`, `is_late`, `late_reason`, `first_recorded_at`; revisions add `server_received_at`, `is_late_write`. All are NULL/false for entries that pre-date Task 6.
* New `GET /operational-time/effective?pbs_id=&on=` (`entries:read`): the schedule version in force for the PBS on the date, `server_time`, and the 24 periods with `state` `NOT_ENDED | ENDED_ON_TIME_WINDOW | ENDED_LATE` and `deadline_at`. A scoped user gets their own PBS (another PBS: 404); a Super Admin must pass `pbs_id` (422 otherwise). No schedule: 404 `operational_schedule_missing`.

**Rules (approved U-3, unchanged).** `now` is the database clock (`clock_timestamp()`), read once per request. `now < period_end` -> 422 `entry_not_available` (also for future dates; replaces the old date-only check). `now > period_end + 15 min` (strictly) -> the write is late and needs a valid reason, else 422 `late_reason_required`; the deadline instant itself is on time. A late value-writing operation stores the reason on the entry (first write only: `is_late`, `late_reason`) and on the revision (`change_reason`, `is_late_write`). A late edit of a DRAFT needs a reason again; the entry keeps its first-write `is_late`. An edit that changes nothing is not a write and is not gated. Workflow transitions (SUBMIT/APPROVE/RETURN/LOCK/UNLOCK) and CORRECT get no lateness gate; CORRECT keeps its own mandatory reason. No schedule for the PBS on the operational date: 409 `operational_schedule_missing` (fail closed), for creates and for edits of DRAFT values (legacy rows included).

**Deviations from sections 1-3 (deliberate, smaller first step).** Input by `period_start_at` (the second key form) is NOT implemented: while the capability gate holds it is identical to the legacy key, so it waits for Task 7 / the gate-relaxation step. `period_label` and a separate `server_received_at` on the entry are not added (`first_recorded_at` carries the receive instant; the label is `entry_hour`). Error codes are lowercase snake_case like the rest of the envelope. `REASON_INVALID` (under 10 or over 200 meaningful characters) surfaces as 422 `late_reason_invalid`.

**U-15 (approved, amended 2026-12-03; TOU only).** The FIRST TOU assignment of a PBS (no TOU assignment row of any kind exists for it: active, ended, expired or superseded all count) may start today or later even when the PBS has entries (`rules.check_tou_effective_from`; the existing backdating exception for a PBS without entries is kept). It changes no entry: TOU classification is computed on read, so earlier periods stay unscheduled. Any later TOU assignment follows the normal rule (strictly after today). An assignment hard-deleted before it started leaves no row, so such a PBS is first again (the deletion is audited). **Consequence for OPERATIONAL schedules (unchanged).** A PBS that already has entries cannot be given an operational schedule effective today, and legacy entries (NULL period columns) have no schedule for old dates until the Task 9 backfill, so DRAFT value edits of old rows and writes for dates before a PBS's first assignment fail closed. This is the approved behaviour, not a defect; plan the first assignment date (and the Task 9 backfill) with it in mind.

## 9. Global grace period (B1: U-5, U-10), written 2026-12-04, NOT run against PostgreSQL

One global, versioned setting. There is no PBS-specific and no schedule-specific grace: no endpoint, schema or table accepts a PBS or a schedule for it.

| Method and path | Permission | Notes |
|---|---|---|
| `GET /operational-grace` | `schedules:read` | bounds (5, 60), default 15, `server_time`, the version in force (`current`) and all versions with `state` (HISTORICAL, CURRENT, SCHEDULED) and `cancellable` |
| `POST /operational-grace/versions` | `schedules:manage` AND SUPER_ADMIN | body `{grace_minutes (whole number), effective_from (timezone required), reason (3 to 500)}`; unknown fields refused |
| `DELETE /operational-grace/versions/{id}` | same | only a version that has not taken effect yet; never the baseline |

Errors: `grace_out_of_range` 422 (not 5 to 60 inclusive), `effective_in_past` 422 (must be after the database clock), `effective_conflict` 409 (must be after every existing version, so ranges never overlap), `nothing_to_change` 409 (same value as the latest version), `grace_version_in_force` 409 (cancel of an effective or baseline version), 404 unknown id, 403 without both permission and role.

Rules: versions are immutable and ordered by `effective_from`; the baseline (version 1, 15 minutes, from 2000-01-01) always exists. **The grace that applies to a period is the version in force at that period's END**, so a later change never moves the deadline of a period that has already ended and the answer is reproducible from the version list. Changes take effect only in the future (no retroactive change, no emergency override is implemented: owner decision pending). Every create and cancel is audited (`grace_version.create`, `grace_version.cancel`). `GET /operational-time/effective` reports the grace in force now in `schedule.grace_minutes` and a per-period `deadline_at` computed with each period's own grace. The `grace_minutes` stored on a schedule version is LEGACY: the database pins it to 15 and no write consults it; the admin API refuses any other value (`profile_not_supported`).

## 10. Versioned national holiday calendar (B5: U-9), written 2026-12-04, NOT run against PostgreSQL

There is ONE national calendar (also the one forecasting must use, D-07, not yet wired). Only a SUPER_ADMIN changes it (`schedules:manage`); every change is audited and now also numbered.

| Method and path | Permission | Notes |
|---|---|---|
| `GET /tou-holidays/revisions` | `schedules:read` | the append-only change log, newest first: `revision_no`, `action` ADD/REVOKE, entry, date, who, when, reason, `retroactive` |
| `GET /tou-holidays/calendar?revision=N` | `schedules:read` | the calendar exactly as it stood after revision N (default: current); `revision`, `current_revision`, `is_current`, `holidays`. 404 beyond the latest, 422 for a negative number |
| `POST /tou-holidays`, `POST /tou-holidays/{id}/revoke` | `schedules:manage` + SUPER_ADMIN | unchanged, plus the retroactive rule below |

Rules: every add or revoke writes one revision, by a database trigger (so no path can change the calendar without one); numbers are gapless and increasing. **A change to a date that is today or already past in Asia/Dhaka is retroactive and needs an explicit non-blank reason** (`retroactive_reason_required` 422 on add; a revoke already requires a reason). `retroactive` is recorded on the revision and in the audit row. A report that classifies periods must pin and echo the calendar revision it used (`holiday_calendar_revision`), so a later amendment never rewrites an earlier result; the TOU reports (Stage 2) are not built yet. Holidays that existed before migration 0027 received revisions from their own timestamps (`retroactive` false: the original context is unknown). Still open for the business: the official holiday source and who owns it (U-9), before production use.

## 11. PBS TOU assignment history (B7: U-12), written 2026-12-04, NOT run against PostgreSQL

Every change of a PBS TOU assignment is recorded in the append-only table `pbs_tou_assignment_history` by a DATABASE TRIGGER (no path can change an assignment without a row). Events: `SNAPSHOT` (rows that existed when migration 0028 ran; earlier history was never recorded), `CREATED`, `ENDED` (an open-ended assignment got an end date, e.g. by `/change`), `MODIFIED`, `CANCELLED` (a not-yet-started assignment was removed). Each row has the values after the change, `previous_effective_to`, `changed_by`, `recorded_at` (database clock) and `reason`.

| Method and path | Permission | Notes |
|---|---|---|
| `GET /pbs-tou-assignments/history?pbs_id=&assignment_id=` | `schedules:read` | newest first |
| `GET /pbs-tou-assignments/as-known?at=<time with timezone>&pbs_id=&on=<date>` | `schedules:read` | the assignments exactly as the history knew them at `at` (cancelled ones excluded); `on` keeps those covering that business date. 422 without a timezone |
| `POST /pbs-tou-assignments`, `/assign-missing` | `schedules:manage` + SUPER_ADMIN | gain an OPTIONAL `reason` (3 to 500), kept in the history |
| `POST /pbs-tou-assignments/change` | same | `reason` was already required |
| `DELETE /pbs-tou-assignments/{id}?reason=...` | same | **the reason is now REQUIRED** (query parameter, 3 to 500; 422 without). Only an assignment that has not started can be cancelled |

The actor and reason reach the trigger through the transaction settings `bpms.assign_actor` and `bpms.assign_reason`, set by the service before it touches the row (a delete cannot otherwise know who deleted: `OLD.updated_by` is the previous editor). A report that needs the schedule applicable on a date as known at a moment uses `app/shared/assignment_history.py`. Not covered: operational-schedule assignments have no equivalent history table yet (U-12 names TOU assignments only).

## 12. PBS without a schedule (B8: U-7), written 2026-12-04, NOT run against PostgreSQL

`GET /schedule-coverage?kind=OPERATIONAL|TOU&as_of=<date>&limit=&offset=` (`schedules:read`, read-only). Returns `pbs_total`, `covered_total`, `unscheduled_total` (always over every PBS) and a page of the PBS that have no schedule of that kind on `as_of` (default today): `status` NEVER_ASSIGNED (no assignment of that kind at all), STARTS_LATER (every assignment starts after the date), ENDED (every assignment ended before it), GAP (assignments before and after, none covering it), with `next_start` and `last_end` where they exist. Ranges are inclusive and a missing end is open-ended. **Nothing here assigns a schedule**, and no other code does: a PBS gets one only through the explicit actions (create, change, assign-missing; SUPER_ADMIN, audited, with history). A calculation that finds no schedule must treat the PBS as unscheduled and must not substitute another. Reports that would fail on a missing schedule are Stage 2.
