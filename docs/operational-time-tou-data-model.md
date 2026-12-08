# Operational Time and TOU — Data Model and Migration Contract (Task 0 / 0A, finalized)

**PROPOSED DESIGN — nothing below exists in Fix21.** No migration was written or run. Baseline `bpms-phase11-fix21.zip`; Alembic head verified as **0020**; next revision **0021**. "Existing" statements are marked **[Fix21]**; everything else is proposed. Approved decisions: U-2 (schedule convention authoritative for new data) and U-3 (availability/lateness, exact formulas in the architecture §3.2). U-1 is only partially investigated, so **no backfill is scheduled before Task 9**. Never edit 0001–0020. Migration style stays as today: hand-written SQL via `exec_driver_sql`, no percent signs, one statement per call, ORM mirrors the DB (`test_orm_matches_database_columns`).
Decisions referenced as U-n are in `operational-time-tou-architecture.md` §13.

## 1. New tables

> Sections 1-2 are the Task 0A proposal. Task 3 implemented a refined subset; **section 7 lists every difference** and is authoritative for migrations 0021/0022.

### 1.0 `operational_schedules` (stable identity)

`id bigint PK`, `schedule_key varchar(60) UNIQUE NOT NULL` (e.g. `STANDARD-60-BEGINNING`), `description`, `created_by`, `created_at`. Holds no policy values (they live in immutable versions). Same pattern for `tou_schedules` (§1.3).

### 1.1 `operational_schedule_versions` (immutable)

| Column | Type | Notes |
|---|---|---|
| id | bigint identity PK | |
| schedule_id | bigint NOT NULL FK `operational_schedules` RESTRICT | |
| version_no | integer NOT NULL | `UNIQUE (schedule_id, version_no)` |
| timezone | varchar(64) NOT NULL | initial-profile CHECK `= 'Asia/Dhaka'` |
| day_start_minute | smallint NOT NULL | 0..1439; initial-profile CHECK `= 0` (00:00) |
| period_minutes | smallint NOT NULL | initial-profile CHECK `= 60`; final set `IN (15,30,60)` and `1440 % period_minutes = 0` |
| period_convention | varchar(10) NOT NULL | `BEGINNING`/`ENDING`; initial-profile CHECK `= 'BEGINNING'` |
| grace_minutes | smallint NOT NULL | CHECK `>= 0` and an upper bound; the bound (proposed 240) is **[OPEN] U-10**; approved value 15 |
| late_entry_policy | varchar(20) NOT NULL | CHECK `= 'ALLOW_REASON'` (others only after approval) |
| description | text | |
| created_by | bigint FK users | |
| created_at | timestamptz default now() | |

Trigger `trg_schedule_version_immutable`: UPDATE rejected except none (no mutable columns); DELETE rejected when referenced (FK RESTRICT also). Index: unique key above.
Seed (migration 0021): schedule `STANDARD-60-BEGINNING`, version 1 with exactly the approved profile (Asia/Dhaka, 0, 60, BEGINNING, grace 15, ALLOW_REASON). No other seed rows.

### 1.2 `pbs_operational_schedule_assignments`

| Column | Type | Notes |
|---|---|---|
| id | bigint identity PK | |
| pbs_id | bigint NOT NULL FK pbs RESTRICT | |
| schedule_version_id | bigint NOT NULL FK versions RESTRICT | |
| effective_from | date NOT NULL | inclusive, schedule timezone |
| effective_to | date NULL | inclusive; NULL = open-ended |
| starts_at | timestamptz NOT NULL | first instant covered (service-computed) |
| ends_at | timestamptz NULL | exclusive end; NULL = open |
| created_by/updated_by, created_at/updated_at | | like other tables |

Constraints: `CHECK (effective_to IS NULL OR effective_to >= effective_from)`; `CHECK (ends_at IS NULL OR ends_at > starts_at)`; `EXCLUDE USING gist (pbs_id WITH =, daterange(effective_from, effective_to, '[]') WITH &&)` (as `ex_feeder_assignment_no_overlap`); second exclusion on `tstzrange(starts_at, ends_at, '[)')` per PBS. Abutment (no gap/overlap between consecutive rows) enforced by a deferred constraint trigger when a row is inserted/closed (needed after gate relaxation; trivial under the initial profile but the check still runs).
Guard trigger (mirrors the feeder assignment guard): changes that would leave existing entries of that PBS outside the covering range are rejected; DELETE rejected if entries reference the version through this PBS; "strictly future" rule is **service-level** (needs `business_today`), plus a DB trigger rejecting `effective_from <= max(entry operational_date)` for the PBS unless the row is flagged `backfill` (migration only: column `is_backfill boolean NOT NULL DEFAULT false`, writable only by a migration role/trigger bypass flag set via `set_config`).
Revisions: an append-only `…_assignment_revisions` table is **not** added in the first release; audit_logs carry old/new snapshots (assignment history for ML as-of is not needed because entries store their own schedule_version_id). Revisit if as-of reconstruction of schedule *assignments* is required (U-12, low).
Indexes: `(pbs_id, effective_from)`, GiST above.

### 1.3 `tou_schedule_versions`

| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| tou_schedule_id / version_no | bigint FK `tou_schedules` / int | `UNIQUE (tou_schedule_id, version_no)` |
| timezone | varchar(64) | CHECK `= 'Asia/Dhaka'` |
| status | varchar(10) | `DRAFT`, `ACTIVE`, `RETIRED` |
| activated_by, activated_at | | set on activation |
| created_by, created_at | | |

Trigger `trg_tou_version_guard`: bands may be added/changed/deleted only while `DRAFT`; `DRAFT→ACTIVE` runs the validation function (coverage/overlap, §1.4) and fails with a precise message; `ACTIVE→RETIRED` allowed; every other transition and any update of an ACTIVE row's bands rejected; ACTIVE versions cannot be deleted.

`tou_schedules(id, schedule_key UNIQUE, description, created_by/at)` is the stable parent, as for operational schedules. No default band ranges are seeded: **actual PEAK/OFF_PEAK/SUPER_OFF_PEAK ranges are entered by the Super Admin; none are invented here.**

### 1.4 `tou_time_bands`

| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| tou_schedule_version_id | bigint FK RESTRICT | |
| day_type | varchar(10) | `NORMAL` / `HOLIDAY` |
| category | varchar(20) | `PEAK` / `OFF_PEAK` / `SUPER_OFF_PEAK` |
| start_minute | smallint | 0..1439 |
| duration_minutes | smallint | 1..1440; `start+duration > 1440` ⇒ crosses midnight |

Constraints: CHECKs on ranges; `UNIQUE (version, day_type, start_minute)`.
Activation validation (SQL function `tou_validate_version(id)` **generated from the same test vectors as the Python validator**; Python is the rule, SQL is a backstop): for each day type present, expand to 1440 minute cells modulo 1440; every cell covered exactly once; NORMAL present.
Expected 3–8 bands per day type; no index beyond the FK.

### 1.5 `tou_holiday_calendar_entries` (holiday dates; the override *bands* are the `HOLIDAY` day type of §1.4)

| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| holiday_date | date NOT NULL | local calendar date |
| name | varchar(200) | |
| added_by, added_at, add_reason | | |
| revoked_by, revoked_at, revoke_reason | | NULL while active |

Append-only semantics: only the revoke columns may change, once (trigger). Classification provenance is **computed, not stored**: `HOLIDAY_OVERRIDE` (date is a holiday and the version has HOLIDAY bands), `NORMAL_FALLBACK` (date is a holiday, version has no HOLIDAY bands), `NORMAL`. Calendar ownership and retroactive edits are **[OPEN] U-9**; which date governs a midnight-crossing band is **[OPEN] U-4**. Partial unique index `(holiday_date) WHERE revoked_at IS NULL`. "Holiday as of T": `added_at <= T AND (revoked_at IS NULL OR revoked_at > T)`. Single national calendar (U-9); a `calendar_id` column can be added later if per-PBS calendars are approved.

### 1.6 `pbs_tou_schedule_assignments`

Same shape and constraints as 1.2 with `tou_schedule_version_id` (requires ACTIVE version at insert; trigger), no `starts_at/ends_at` (TOU is wall-clock), no `is_backfill` unless a backfill is approved. Non-overlap GiST exclusion per PBS. "Strictly future" at service level.

## 2. Changes to `hourly_power_entries` (migration 0022, expand phase — NO backfill)

New columns, all added **nullable** and **left NULL for existing rows** until the Task 9 backfill (NOT NULL is set only after that):

| Column | Type | Meaning |
|---|---|---|
| period_start_at | timestamptz | canonical identity |
| period_end_at | timestamptz | exclusive end |
| operational_date | date | schedule-timezone operational date |
| period_number | smallint | 1-based index within the operational day |
| schedule_version_id | bigint FK RESTRICT | version used at write time |
| period_kind | varchar(12) default `'REGULAR'` | `REGULAR`/`TRANSITION` |
| is_late | boolean NOT NULL default false | |
| late_reason | text NULL | required when `is_late` |
| first_recorded_at | timestamptz | `clock_timestamp()` at first insert |

Constraints:
* `CHECK (period_end_at > period_start_at)`.
* `CHECK (NOT is_late OR (late_reason IS NOT NULL AND btrim(late_reason) <> '' AND length(late_reason) <= 500))` — the **existing** reason rule (non-blank, ≤ 500; **[Fix21]** `reason ... max_length=500`, workflow `reason_required`); a stricter minimum is **[OPEN] U-14**. `is_late` is derived by the service from the server clock: `entry_timestamp > period_end_at + grace`.
* `CHECK (period_number >= 1)`.
* **`CREATE UNIQUE INDEX uq_entry_assignment_period ON hourly_power_entries (assignment_id, period_start_at) WHERE period_start_at IS NOT NULL`** (canonical key; becomes a plain UNIQUE constraint after the Task 9 backfill). New rows also fill `entry_date/entry_hour`, so the retained legacy unique still blocks duplicates against not-yet-backfilled rows.
* **Kept (all of Tasks 3–9):** `uq_entry_assignment_date_hour`, `ck_entry_hour` **[Fix21]**; dropped only by the final, separately approved gate-relaxation migration.
* Compatibility trigger (BEFORE INSERT/UPDATE): `entry_date := operational_date`, `entry_hour := period_number - 1`; rejects an insert where the supplied legacy fields disagree. Legacy-only writers (old code during rollback) that supply only `entry_date/entry_hour` get the new columns derived **for the gated profile** (00:00/60/BEGINNING) by the same trigger using the PBS's schedule; if no schedule exists the insert fails (fail closed).
* Within-assignment trigger now tests `period_start_at` against the **feeder assignment's instant range** `[local midnight(effective_from), local midnight(effective_to + 1))`. Attribution rule: **a period belongs to the assignment covering its start instant**, even if it ends after the boundary (only possible after gate relaxation with non-midnight day starts).
* Identity-immutability trigger extended: `period_start_at, period_end_at, operational_date, period_number, schedule_version_id, assignment_id` immutable after insert; `late_reason` immutable once set (corrections go through revisions).
* New indexes: `(pbs_id, period_start_at)`, `(feeder_id, period_start_at)`, `(pbs_id, operational_date)`. Existing hour indexes stay until the gate-relaxation step.

Revisions table (`hourly_power_entry_revisions`): add `server_received_at timestamptz` (default `clock_timestamp()`) and `is_late_write boolean default false`; the revision trigger fills them from a `set_config('bpms.late_write', …)` flag set by the service **before the first mutation** (autoflush pitfall — see handoff v3 pitfall 1; guard test pattern `test_entry_reason_order.py`).

### 2.1 Backfill — Task 9 only, a *proposal* gated on completing U-1

1. Audit gate. **Result already supplied by the user:** one row, `id 2 "DEMO-synthetic-demand" v1 DRAFT, hour_convention NULL`; no HOUR_ENDING row. That covers target definitions only. Still required before any backfill: provenance of historical entries and CSV imports (who/what produced them and under which hour labelling), whether any ML dataset or forecast already interpreted `entry_hour`, duplicate/gap checks, and an operator/business statement for pre-policy data. Backfill feasibility is **not established**.
2. Insert one `pbs_operational_schedule_assignments` row per PBS: version `STANDARD-60-BEGINNING` v1, `effective_from = least(min(entry_date), min(feeder assignment effective_from))`, open-ended, `is_backfill = true`. (Tasks 3–6 need an assignment for current operation earlier; those rows are created by an explicit, audited admin action, not by silent defaults — **[OPEN] U-7** for new PBS.)
3. For each entry: `period_start_at = (entry_date::timestamp + entry_hour * interval '1 hour') AT TIME ZONE 'Asia/Dhaka'`; `period_end_at = start + interval '1 hour'`; `operational_date = entry_date`; `period_number = entry_hour + 1`; `schedule_version_id = v1`; `first_recorded_at = created_at`; `is_late=false`. `AT TIME ZONE` with a literal zone is immutable and deterministic; Asia/Dhaka has had no DST since 2009 and no entries predate that.
4. Batched (e.g. 50 000 rows); **the entry-guard triggers are not disabled**; a documented, narrowly scoped bypass flag may be needed only for the identity-immutability trigger and must be reviewed in Task 9.
5. Set NOT NULL, create the unique and indexes **after** the backfill, `CREATE INDEX` non-concurrent is acceptable on the expected volume (state the row count in the task report; if > ~20 M, use a maintenance window).
6. Verification queries (must return 0): rows with NULL new columns; rows where `entry_date <> operational_date` or `entry_hour <> period_number-1`; duplicate `(assignment_id, period_start_at)`; rows whose period falls outside the assignment range.
Downgrade of 0022: drop the new columns/indexes/triggers; legacy fields were never altered. Refuses if any row has `period_kind='TRANSITION'` or a non-gated schedule version. Reports must keep using the legacy fields until the Task 8/9 consumers are migrated, so partially filled period columns never feed totals.

## 3. Other tables that carry time

| Table | Change | When |
|---|---|---|
| `anomaly_detections` | none (already instants); scan source changes in code | Task 6 |
| `power_forecasts` | none (`target_ts` is an instant) | — |
| `ml_target_definitions` | none; `hour_convention` remains recorded history (immutable once approved) | — |
| `audit_logs` | none (JSONB) | — |
| `background_jobs` | none (no new job type in this scope) | — |

## 4. Grants and seeds

* New permissions `schedules:read`, `schedules:manage` in **migration 0023** (own revision, like 0019), mapped to SUPER_ADMIN only.
* `scripts/db_grants.py`: new tables `_RW` for config tables except versions/bands (`INSERT`/`SELECT` only when ACTIVE-immutable semantic is wanted; the trigger is the authority), holiday entries `SELECT, INSERT, UPDATE(revoked_*)`; entries keep `_NO_DELETE`.
* Frontend contract regenerated (`export_frontend_contract`), `gen:docs` (screen-permissions), permission matrix tests updated.

## 5. Migration sequence

| Rev | Content | Depends on |
|---|---|---|
| 0021 | `operational_schedule_versions` (+seed v1), `pbs_operational_schedule_assignments`, guards | 0020 |
| 0022 | nullable entry columns, compat/identity triggers, partial unique, indexes, revision columns (**no backfill**) | 0021 |
| 0023 | TOU tables (parents, versions, bands, holidays, PBS TOU assignments, validators) — Task 4 | 0022 |
| 0024 | `schedules:*` permissions (name to be re-checked) — Task 5 | 0023 |
| 0025+ | Task 9 backfill (if U-1 completes), then one relaxation migration per capability step; legacy unique dropped last | Tasks 8–9 |

Each downgrade is tested up → down → up on a real PostGIS DB; "not run" is reported until one exists.

## 6. Invariants to be proved by tests (database level)

0. (Fix21) existing constraints still hold unchanged: `uq_entry_assignment_date_hour`, `ck_entry_hour`, entry-within-assignment trigger, state guard, revision trigger.
1. No two schedule assignments of one PBS overlap (date range and instant range); adjacent allowed; gaps allowed but detectable.
2. A schedule version row cannot be altered or deleted once created; an ACTIVE TOU version's bands cannot change.
3. `UNIQUE (assignment_id, period_start_at)`; legacy unique still holds.
4. Entry columns agree: `entry_date = operational_date`, `entry_hour = period_number − 1`; identity columns immutable.
5. `is_late` ⇒ a reason; reason immutable.
6. An entry's period start lies within its feeder assignment's instant range.
7. TOU version activation fails on a gap, an overlap, missing NORMAL day type; midnight-crossing coverage accepted.
8. Holiday rows are append-only; one active row per date.
9. Rejected: schedule assignment backdated onto dates with entries (trigger); TOU assignment to a non-ACTIVE version.

## 7. Task 3 implementation notes (2026-11-28) - what was actually written, and where it differs from sections 1-2

Delivered as migrations **0021** and **0022** (+ ORM mirror `app/features/operational_schedules/models.py`, new columns on `HourlyPowerEntry`, `GRANTS` entries). **Never executed**: no PostgreSQL was available; only static checks and unit tests ran (see the test plan, section 10). TOU tables, permissions and the backfill are NOT part of this task (0023 TOU, 0024 permissions, 0025+ backfill/relaxations remain as in section 5).

Deliberate refinements made while implementing (each lowers untested-SQL risk; none contradicts an approved decision):
| Section 1-2 proposal | Task 3 result | Why |
|---|---|---|
| `starts_at`/`ends_at` instants and a second exclusion on assignments | **Not created** | Derived data that can drift; under the gated profile dates fully determine the instants. Add with the day-start/duration relaxation (U-5) |
| `is_backfill` flag and a trigger rejecting backdated assignments | **Not created** | The exact "strictly future" exceptions (first rollout assignment effective today, U-7) are undecided; the rule stays a Task 5 service rule |
| Abutment (no-gap) constraint trigger | **Not created** | Trivial under the gate; needed with transition periods |
| grace CHECK `0..240` | `ck_schedule_version_valid` requires `grace_minutes >= 0`; `ck_schedule_profile_gate` pins grace to **15** | The pure engine accepts only 15 (U-10 open); the database must not accept a version the engine rejects. The upper bound is decided with U-10 |
| Convention allowed `BEGINNING`/`ENDING` | valid-shape CHECK allows both; the **gate** allows only `BEGINNING` | ENDING is a later capability |
| Compat trigger deriving `entry_date`/`entry_hour` | **CHECK constraints** instead (`ck_entry_period_legacy`, `ck_entry_period_gate`) | A CHECK cannot be bypassed and needs no PL/pgSQL; the service sets all fields (Task 6) |
| Identity-immutability folded into the existing trigger | A **separate** trigger `trg_entries_period_guard` | The existing triggers (0005/0009/0018) are not replaced |
| Revision-table columns `server_received_at`, `is_late_write` | **Deferred to Task 6** | They need the revision trigger changed together with the late-write service path |
| Parent `tou_*` tables | Not in this task | Task 4 |

Gate relaxation procedure (a later, approved task): replace `ck_schedule_profile_gate`, replace `ck_entry_period_gate`, add the instant columns and abutment rule when a day start or duration may change, then drop the legacy unique last.
Rollback: 0022 downgrade drops the added triggers, indexes, constraints and columns (the legacy fields were never altered and agree with them); 0021 downgrade drops the three tables (run after 0022). Not tested.
Needed before this can be called verified: `alembic upgrade head`, `downgrade 0020`, `upgrade head` on a throwaway PostGIS database; `pytest tests/integration/test_operational_schedule_schema.py tests/integration/test_migrations.py`; `python -m scripts.db_grants --verify`; and a trial of 0022 on a COPY of production data (large-table index build time; the `ADD COLUMN ... DEFAULT` forms are metadata-only on PostgreSQL 11+).

## 8. Task 4 implementation notes (2026-11-28) - migration 0023, WRITTEN, NEVER EXECUTED
Delivered: `migrations/versions/0023_tou_schedules.py`, ORM `app/features/tou_schedules/models.py` (classes `TouSchedule`, `TouScheduleVersionRow`, `TouTimeBandRow`, `TouHolidayEntry`, `PbsTouAssignment`; the "Row" names avoid confusion with the pure engine's value objects), SELECT-only `GRANTS`. Differences from sections 1.3-1.6:
| Proposal | Task 4 result | Why |
|---|---|---|
| Activation validation as a trigger | Implemented (`trg_tou_version_guard` + `tou_version_is_covered`) | As proposed; the SQL rule is the exact minute-cell rule the pure engine and its tests use |
| `tou_holiday_calendar_entries.add_reason` mandatory | Nullable; `revoke_reason` mandatory when revoked | Requirement for an add reason is not approved (U-9 open); the revoke reason follows the existing reason convention |
| Holiday `calendar_id` | Not created | Single national calendar is provisional (U-9) |
| `pbs_tou_schedule_assignments` backdating rule | Not in the database | Service rule (Task 5); only the ACTIVE-version rule is a trigger |
| Version `DRAFT` editing | Version description editable while DRAFT; bands editable while DRAFT; DRAFT deletable (bands first: FK RESTRICT) | Needed so the admin API can prepare a schedule before activation |
| Classification provenance stored | Not stored | Computed by the engine from immutable inputs |
Activation contract for the Task 5 service: one UPDATE setting `status = 'ACTIVE'`, `activated_at` (and `activated_by`); the database rejects it with a `check_violation` if coverage fails. Retirement: `status = 'RETIRED'` only from ACTIVE. Rollback: the downgrade drops the five tables and six functions (nothing else was touched). Needed before this is verified: `alembic upgrade head`, `downgrade 0022`, `upgrade head` and `tests/integration/test_tou_schema.py` on a throwaway PostGIS database.

## 9. Task 5 notes (2026-11-29): migration 0024 and the runtime-role grants
Migration `0024_schedule_permissions.py` adds the permissions `schedules:read` and `schedules:manage` and grants them to SUPER_ADMIN only (nothing else changed). The runtime role now gets exactly what the admin services write (`scripts/db_grants.py`, regenerated `deploy/postgres/app_role_grants.sql`; **re-apply with `python -m scripts.db_grants --apply`**): `operational_schedules` and `tou_schedules` SELECT+INSERT; `operational_schedule_versions` SELECT+INSERT (append-only, never UPDATE/DELETE); `tou_schedule_versions` SELECT+INSERT+UPDATE (activate/retire; no DELETE); `tou_time_bands` SELECT+INSERT+DELETE (a DRAFT's bands are replaced; the guard trigger refuses any other state); `tou_holiday_calendar_entries` SELECT+INSERT+UPDATE (revoke once); both assignment tables SELECT+INSERT+UPDATE+DELETE. The services take no row lock on the two schedule parents (the role has no UPDATE there): a version-number race is stopped by `uq_operational_schedule_version` / `uq_tou_schedule_version` and reported as a conflict.

## 10. Task 6 - migration 0025 (2026-12-02) - WRITTEN; NOT EXECUTED by the assistant

`hourly_power_entry_revisions` gains `server_received_at timestamptz` (DEFAULT `clock_timestamp()` for new rows; existing revisions stay NULL = unknown, never the migration time) and `is_late_write boolean NOT NULL DEFAULT false`. `trg_entry_revision` is replaced: identical to 0018 except that it writes `is_late_write` from the transaction-local setting `bpms.late_write = 'on'`. The service sets that flag and `app.change_reason` together through `_set_write_context` BEFORE the first mutation on every value-writing operation (also on-time ones, so a bulk request cannot leak one item's reason into the next). Downgrade restores the 0018 function and refuses while any revision holds a receive time or a late write. No grant change (the trigger already inserts into the table). The entry columns of 0022 are now written for every NEW entry (`period_kind = REGULAR`); `ck_entry_period_gate` still pins them to the legacy hour, so a service bug cannot store an inconsistent period. Legacy rows remain NULL until the Task 9 backfill; an edit of a legacy row never fills them in.

## 11. operational_grace_versions (migration 0026, B1), NOT run against PostgreSQL

`id`, `version_no` (unique), `grace_minutes smallint CHECK 5..60`, `effective_from timestamptz` (unique), `reason`, `created_by`, `created_at`. No PBS or schedule column. Trigger `trg_grace_version_guard`: UPDATE refused; INSERT of version 2 or later must take effect after `clock_timestamp()` and after every existing version; DELETE only before the version takes effect and never version 1. Seeded: version 1, 15 minutes, effective 2000-01-01. No entry column was added: the version used for a period is derivable from `period_end_at`. Runtime grants: SELECT, INSERT, DELETE (changes are serialised with an advisory lock, so no UPDATE privilege is needed). Downgrade drops the table and the function.

## 12. tou_holiday_calendar_revisions (migration 0027, B5), NOT run against PostgreSQL

`revision_no` (unique, gapless), `action` ADD/REVOKE, `holiday_entry_id` (RESTRICT), `holiday_date`, `changed_by`, `changed_at` (database clock), `reason`, `retroactive`; unique (entry, action). Append-only (row and TRUNCATE triggers). Written by trigger `trg_tou_holiday_revision` AFTER INSERT/UPDATE of `tou_holiday_calendar_entries` under an advisory lock; `retroactive` = the date is today or past in Asia/Dhaka. Existing entries were given revisions from their timestamps before the trigger was created; no entry row is modified. Runtime grants: SELECT, INSERT.

## 13. pbs_tou_assignment_history (migration 0028, B7), NOT run against PostgreSQL

`assignment_id` (no foreign key: a cancelled assignment keeps its history), `revision_no` (unique per assignment, assigned under an advisory lock), `event` (SNAPSHOT, CREATED, ENDED, MODIFIED, CANCELLED), the assignment values after the change, `previous_effective_to`, `recorded_at` (database clock), `changed_by`, `reason`. Written by trigger `trg_tou_assignment_history` AFTER INSERT/UPDATE/DELETE of `pbs_tou_schedule_assignments`; an UPDATE that changes no PBS, version or date (an `updated_at` touch) writes nothing. Append-only (row and TRUNCATE triggers). Existing assignments received a SNAPSHOT row stamped with the migration time; no assignment row was modified. Runtime grants: SELECT, INSERT.
