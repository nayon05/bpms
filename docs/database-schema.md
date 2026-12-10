# Database schema (Phase 2)

Authoritative source: Alembic revisions in `backend/migrations/versions`. ORM models mirror them; `test_orm_matches_database_columns` guards drift.

| Rev | Content |
|-----|---------|
| 0001 | `postgis`, `btree_gist`; `set_updated_at()`, `forbid_modification()` |
| 0002 | zones, pbs (zone_id NOT NULL), grids, feeders (grid_id NOT NULL); nullable SRID 4326 geometry, GiST indexes, validity/range CHECKs |
| 0003 | users (lower(email) unique, nullable pbs_id), roles, permissions, user_roles, role_permissions; 4 roles seeded |
| 0004 | feeder_pbs_assignments: inclusive dates, CHECK, GiST exclusion (no overlap per feeder), guard trigger |
| 0005 | hourly_power_entries (unique assignment+date+hour, composite FK keeps feeder/pbs consistent with the assignment, date-in-range trigger, value CHECKs), append-only revisions written by trigger |
| 0006 | audit_logs with append-only triggers (UPDATE/DELETE/TRUNCATE rejected) |
| 0007 | refresh_tokens (hashed, rotating, family id for reuse detection); the 18 permissions and the role-permission mapping |
| 0008 | PBS zone guard: a PBS's Zone cannot change once it has measurements |
| 0009 | entry state guard: only the documented workflow transitions are accepted |
| 0010 | ml_target_definitions (structured spec, approval gate, immutable once approved) |
| 0011 | background_jobs, worker_status, ml_training_runs, ml_model_versions, power_forecasts (intervals NULL by CHECK until 0016) |
| 0012 | anomaly_detections (advisory flags; immutable evidence, mutable review fields) |
| 0017 | model_drift_checks + DRIFT_CHECK job type |
| 0013 | background_jobs.job_type allows ANOMALY_SCAN |
| 0014 | background_jobs.job_type allows MAINTENANCE (retention job) |
| 0016 | power_forecasts: `interval_level`; `ck_forecast_interval_valid` replaces `ck_forecast_no_intervals` (bounds and level come together, 0 <= lower <= predicted <= upper, 0.5 <= level < 1) |
| 0015 | users: `must_change_password`, `failed_login_count`, `last_failed_login_at`, `locked_until` (none is a secret) |

## Rules encoded
- Assignment range is inclusive `[effective_from, effective_to]`; NULL end = open-ended; adjacent periods allowed.
- An assignment with entries cannot be deleted or shrunk to exclude them. Entries cannot be moved outside the range.
- No PBS-Grid table exists; relationship derives through feeders + assignments.

## Assumptions awaiting business confirmation
1. `entry_hour` 0-23 only; hour-beginning vs hour-ending NOT decided.
2. SUPERSEDED by DEM-1 (migration 0037, 2026-12-10): `demand_mw` is derived by the trigger `trg_entries_demand_derive` (Gen + Grid + Load Shed + Loss, NULL when a component is NULL) for rows with `demand_source = 'DERIVED'` (the default); rows that existed before 0037 are `ENTERED` and keep their typed value until a component is edited (DEM-1a). `demand_mw` and `demand_source` are never written directly. Revisions carry `demand_source` too.
3. All four MW columns must be >= 0 (relax by a new revision if negatives are valid).
4. `pbs.zone_id` is mutable and has no history.

## Extension / privilege notes
Creating `postgis` and `btree_gist` needs a privileged role (or pre-installed extensions). Triggers stop accidental modification but a table owner/superuser can bypass them. Recommended: run the app as a non-owner role and
`REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs, hourly_power_entry_revisions FROM <app_role>;`

## anomaly_detections (migration 0012, written, never applied to PostgreSQL)

Flags from `app/ml/anomaly.py` for human review. Columns: `pbs_id` (NOT NULL, PBS attributed at the time), `feeder_id` (NULL for PBS-level series), `measure` (`ck_anomaly_measure`: received_from_grid_mw, local_generation_mw, loadshed_mw, demand_mw, loss_mw; `loss_mw` since 0038, `demand_mw` only in flags stored before 2026-12-10), `rule` (`SPIKE`/`FLAT_RUN`), `ts_start`/`ts_end` (`ts_end >= ts_start`), `observed`, `expected`, `score` (>= 0), `detector_version`, `parameters` and `detail` (JSONB), `status` (`OPEN`/`DISMISSED`/`CONFIRMED`), `reviewed_by`/`reviewed_at`/`review_note`, timestamps. Constraint `ck_anomaly_review`: OPEN has no reviewer; any other status requires reviewer and time. Unique index `uq_anomaly_idempotent` on (pbs, COALESCE(feeder, 0), measure, rule, ts_start, detector_version). Trigger `trg_anomaly_guard`: evidence columns immutable, DELETE rejected. FKs are RESTRICT.

## model_drift_checks (migration 0017, written, never applied to PostgreSQL)
Scheduled advisory drift results, one row per (`model_version_id`, `check_date`): FKs to `ml_model_versions`, `ml_target_definitions`, `pbs` (RESTRICT) and `background_jobs` (SET NULL); `window_start/end`, `checked_at`, `result_status` (CHECK: 7 values), counts, `live_metrics`/`findings` (JSONB, findings must be an array), `policy` snapshot, `detector_version`, `error` (<= 300 chars, required exactly when CHECK_FAILED). `uq_drift_check_model_date` is the idempotency key. Trigger `trg_drift_check_guard`: no deletes; only a CHECK_FAILED row can be rewritten (identity columns never). `ck_job_type` now also allows `DRIFT_CHECK`. Grants: SELECT/INSERT/UPDATE, no DELETE (`scripts/db_grants.py`, regenerated SQL). Downgrade refuses while rows exist (evidence is never dropped silently).


## Migrations 0018-0020 (2026-11-26/27)
- **0018** `loss_mw` on `hourly_power_entries` and `hourly_power_entry_revisions` (NUMERIC(12,3), CHECK >= 0; DEFAULT 0 for NEW rows only, history stays NULL); revision trigger and state guard replaced to cover it.
- **0019** permission `anomalies:review` granted to SUPER_ADMIN and PBS_ADMIN.
- **0020** `feeder_pbs_assignment_revisions` (append-only, no FK to the assignment, one SNAPSHOT row per pre-existing assignment stamped at migration time) and trigger `trg_assignments_revision`. History before the migration was never recorded and cannot be recovered.

## Migrations 0021-0022: operational schedules and entry period columns (Task 3; applied and tested on PostgreSQL 18.0 by the project owner, 2026-11-29)
Design rationale and the full proposal: `docs/operational-time-tou-data-model.md`. Nothing in the application uses these objects yet.
- **0021** adds `operational_schedules` (stable `schedule_key`, immutable by trigger), `operational_schedule_versions` (immutable: UPDATE, DELETE and TRUNCATE are refused by `forbid_modification()`; CHECK `ck_schedule_version_valid` for general validity and CHECK `ck_schedule_profile_gate` that accepts ONLY the approved initial profile: Asia/Dhaka, day start 0, 60-minute periods, BEGINNING, grace 15, ALLOW_REASON) and `pbs_operational_schedule_assignments` (inclusive dates, NULL end = open-ended, GiST exclusion `ex_pbs_schedule_assignment_no_overlap` per PBS, FKs RESTRICT). Seeds schedule `STANDARD-60-BEGINNING` version 1. **No assignment is seeded**: a PBS has no operational schedule until an administrator assigns one (open decision U-7).
- **0022** adds nine columns to `hourly_power_entries`: `period_start_at`, `period_end_at`, `operational_date`, `period_number`, `schedule_version_id` (FK RESTRICT) and `first_recorded_at` (all NULL for every existing row), `period_kind` (default `'REGULAR'`), `is_late` (default false), `late_reason`. CHECKs: identity columns all-or-none, end after start, legacy agreement (`entry_date = operational_date`, `entry_hour = period_number - 1`), the supported-profile gate (`period_start_at` equals `entry_date` + `entry_hour` hours in Asia/Dhaka, end = start + 1 hour, kind REGULAR), and the late-reason rule (non-blank, at most 500 characters, when `is_late`). A PARTIAL unique index `uq_entry_assignment_period (assignment_id, period_start_at) WHERE period_start_at IS NOT NULL`, partial indexes `ix_entries_pbs_period`, `ix_entries_feeder_period`, and a separate BEFORE UPDATE trigger `trg_entries_period_guard` (period identity, `is_late` and a set `late_reason` cannot change; a NULL identity may be filled once). **Unchanged**: `uq_entry_assignment_date_hour`, `ck_entry_hour` and every existing trigger and index. No backfill, no row is updated.
- Runtime role: SELECT only on the three new tables (`GRANTS`); re-apply the grants after migrating (`python -m scripts.db_grants --apply`, then `--verify`).
- Observable side effect: audit snapshots of entries (`audit.snapshot`) now include the nine new keys (null, false or `'REGULAR'` until the later task writes them).

## Migration 0023: TOU data model (Task 4; applied and tested on PostgreSQL 18.0 by the project owner, 2026-11-29)
Rationale: `docs/operational-time-tou-data-model.md` section 8 and the pure engine `app/shared/tou.py`. Adds five tables, alters nothing existing and **seeds nothing** (no default Peak/Off-Peak/Super-Off-Peak ranges exist; the Super Admin enters them). Nothing in the application uses them yet.
- `tou_schedules` (stable `schedule_key`, immutable key) and `tou_schedule_versions` with status `DRAFT` -> `ACTIVE` -> `RETIRED` only (trigger `trg_tou_version_guard`): identity columns and, after DRAFT, description/activation columns are frozen; only a DRAFT version can be deleted; **activation is refused unless the NORMAL bands cover the 24 hours exactly once and, when HOLIDAY bands exist, those cover them exactly once** (function `tou_version_is_covered(version, day_type)`: every minute cell 0..1439 lies in exactly one band, bands being `[start_minute, start_minute + duration_minutes)` modulo 1440 so they may cross midnight). Timezone is pinned to Asia/Dhaka (`ck_tou_version_timezone`); `ck_tou_version_activation` ties `activated_at` to the status.
- `tou_time_bands` (day type NORMAL/HOLIDAY, category PEAK/OFF_PEAK/SUPER_OFF_PEAK, `start_minute` 0..1439, `duration_minutes` 1..1440, unique per version/day type/start): insert, update and delete are allowed only while the version is DRAFT (`trg_tou_band_guard`); TRUNCATE refused.
- `tou_holiday_calendar_entries`: append-only national holiday dates (provisional, U-9): one ACTIVE row per date (partial unique index), only the revoke columns may be set, once, with a reason; DELETE and TRUNCATE refused.
- `pbs_tou_schedule_assignments`: inclusive dates, NULL end = open-ended, GiST exclusion per PBS, FKs RESTRICT; only an ACTIVE version can be assigned or re-pointed (`trg_pbs_tou_assignment_guard`).
- Runtime role: SELECT only on all five (`GRANTS`); re-apply grants after migrating. Deliberately not encoded: the holiday-date rule for midnight-crossing bands (U-4; the engine takes it as a parameter), holiday-calendar ownership (U-9), and any "no backdating" rule for assignments (a service rule, Task 5).
- **0026** (B1) adds `operational_grace_versions`: the one global, versioned grace period (5 to 60 minutes, immutable, future-effective, seeded baseline 15). See `docs/operational-time-tou-data-model.md` section 11. Runtime role: SELECT, INSERT, DELETE.
- **0027** (B5) adds `tou_holiday_calendar_revisions`: the append-only, trigger-written revision log of the national holiday calendar (see `docs/operational-time-tou-data-model.md` section 12). Runtime role: SELECT, INSERT.
- **0029** (U-8, 2026-12-09) adds `anomaly_flat_run_versions`: the one global, versioned FLAT_RUN threshold (60 to 10080 elapsed
  minutes, CHECK; immutable and future-effective by trigger `trg_flat_run_version_guard`, same rules as 0026; seeded baseline
  version 1 = 1440 minutes from 2000-01-01) and the permission `anomalies:configure` (SUPER_ADMIN only). `anomaly_detections` is
  unchanged: each flag's `parameters` JSON now carries `flat_run_minutes` and `flat_run_config_version`. Runtime grants: SELECT,
  INSERT, DELETE (cancel a not-yet-effective version). Applied and round-tripped on PostgreSQL 16.16 (bpms_test) 2026-12-09.
- **0033** (D-07, 2026-12-09) adds `holiday_coverage_versions` (immutable declarations of the date range the holiday calendar
  is complete for; both dates or neither; gapless `version_no`; `effective_from` stamped by the trigger; newest = in force) and
  `power_forecasts.holiday_calendar_revision` / `holiday_coverage_version` (CHECK `ck_forecast_holiday_pin`: both or neither).
  Runtime grants: SELECT, INSERT. Round-tripped on PostgreSQL 16.16 (bpms_test) 2026-12-09; applied to the dev database `bpms` (0032 -> 0033) with runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved; `bpms_app` password untouched).
- **0032** (D-05, 2026-12-09) adds `admin_delegation_versions` (immutable versions of what PBS admins may do: `grants text[]` of
  `ROLE:ACTION`, CHECK = only PBS_OPERATOR / REPORT_VIEWER x CREATE, EDIT, DEACTIVATE, RESET_PASSWORD, UNLOCK; trigger refuses
  duplicates, UPDATE, DELETE and gaps in `version_no`, and stamps `effective_from` with `clock_timestamp()`; newest = in force),
  seeds version 1 = all 10 pairs (the previous behaviour) and the permission `admin_delegation:manage` (SUPER_ADMIN only).
  Runtime grants: SELECT, INSERT. Round-tripped on PostgreSQL 16.16 (bpms_test) 2026-12-09; applied to the dev database `bpms` (0031 -> 0032) with runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved; `bpms_app` password untouched).
- **0031** (D-04, 2026-12-09) adds `report_viewer_pbs_grants` (grant history: never deleted, only the revocation is written once,
  one active grant per viewer and PBS by partial unique index `uq_rvg_active`, optional inclusive `valid_to`), guard trigger
  `trg_rvg_guard` (recipient = active account whose only role is REPORT_VIEWER, with a home PBS, never that PBS; end date not past),
  automatic-revocation triggers on `users` (home PBS change, deactivation), `user_roles` (REPORT_VIEWER removed) and
  `role_permissions` (REPORT_VIEWER given a non-read permission), and the permission `report_access:manage` (SUPER_ADMIN only).
  Runtime grants: SELECT, INSERT, UPDATE. Applied and round-tripped on PostgreSQL 16.16 (bpms_test) 2026-12-09; applied to the dev database `bpms` (0030 -> 0031) with runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved; `bpms_app` password untouched).
- **0030** (D-02, 2026-12-09) adds `entry_eligibility_policy_versions` (`statuses text[]`: non-empty subset of SUBMITTED, APPROVED,
  CORRECTED, LOCKED, no NULL, by CHECK `ck_eligibility_statuses`; unique, immutable, future-effective and chronological by trigger
  `trg_eligibility_version_guard`; baseline version 1 = APPROVED, CORRECTED, LOCKED from 2000-01-01), the column
  `ml_training_runs.dataset_policy` (JSONB, NULL = not recorded, i.e. runs before 0030) and the permission `eligibility:configure`
  (SUPER_ADMIN only). Runtime grants: SELECT, INSERT, DELETE. Applied and round-tripped on PostgreSQL 16.16 (bpms_test) 2026-12-09;
  0029 and 0030 applied to the dev database `bpms` (0028 -> 0030) and runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved).
- **0038** (ANOM-1, 2026-12-10) widens `ck_anomaly_measure` to allow `loss_mw` (constraint only, no row read or written). The downgrade
  refuses while any `loss_mw` flag exists. Applied to dev `bpms` 0037 -> 0038 with owner approval; grants verified.
