# Business rules (as implemented)

## Organization
- Every PBS belongs to exactly one Zone (`pbs.zone_id` NOT NULL). Every Feeder belongs to exactly one Grid (`feeders.grid_id` NOT NULL, immutable via API).
- Grids are NOT assigned to Zones/PBS. No PBS-Grid table exists; the relationship derives through feeders + assignments.
- **PBS Zone change (decision #6 open; conservative rule):** allowed only while the PBS has no measurements (DB trigger, migration 0008). Zone history is not stored, so a later move would silently rewrite historical Zone reports. If moves are a real need, add effective-dated Zone membership.

## Feeder-PBS assignments
- Inclusive dates `[effective_from, effective_to]`; NULL end = open-ended; adjacent periods (ends 03-31, next starts 04-01) allowed; overlap per feeder impossible (GiST exclusion).
- Assignment `feeder_id`/`pbs_id` are immutable. To change the PBS use `POST /network-assignments/reassign`.
- Reassignment (one transaction, feeder row locked): the assignment covering the new start date is shortened to end the day before; a new assignment is inserted. Rejected (409) when: same PBS, an assignment already starts on/after that date, the new period overlaps another assignment, or truncating would leave existing measurements outside the old range.
- Assignments that have measurements cannot be deleted or have their dates changed so as to exclude them. Feeders with assignment history cannot be deleted. Date granularity only: a mid-day change cannot be represented.

## Master data governance
- Reads need `master_data:read` and are scoped (see security.md); writes need `master_data:manage` (SUPER_ADMIN under the proposed matrix). Every write is audited with old/new snapshots.
- Geography is optional and nullable until verified. Points are provided as latitude+longitude (both or neither) and stored as one authoritative SRID 4326 geometry. PBS `service_area` and Grid `site_boundary` are GeoJSON Polygon/MultiPolygon, validated with ST_IsValid. A Grid `site_boundary` is a physical site outline, never an electrical coverage area. Proximity does not imply electrical connectivity.

## Scope visibility for PBS-scoped users
Own PBS; the Zone of that PBS; feeders that have (or had) an assignment to that PBS; grids containing such feeders; assignments of that PBS. Everything else returns 404.

## Hourly entries and workflow (Phase 5)
- Record grain: one entry per (assignment, entry_date, entry_hour). The client sends feeder + date + hour; the server resolves the assignment effective on that date and takes the PBS from it. A client-supplied PBS is ignored. If no assignment is visible to the caller on that date the API answers 404.
- `entry_hour` is 0-23 and is NOT interpreted (hour-beginning vs hour-ending is OPEN decision #2). The only time rule: `entry_date` may not be in the future in the business timezone (Asia/Dhaka).
- MW values: NUMERIC(12,3), non-negative (pending confirmation), no NaN/Infinity. `demand_mw` is DERIVED and read-only (DEM-1, migration 0037): Local Generation + Received from Grid + Load Shed + Loss, NULL when any is missing; a client-sent `demand_mw` is refused (422 `demand_mw_derived`). Historical rows keep their typed value, labelled `demand_source = ENTERED`; editing a component of such a row makes it DERIVED (DEM-1a). `ALLOW_DEMAND_ENTRY` no longer exists.
- Values can be edited only while DRAFT (PATCH, `version` required) or through a CORRECT action. Every value/status change writes an append-only revision (DB trigger) including the reason.

| Action | From -> To | Permission | Reason |
|--------|-----------|-----------|--------|
| SUBMIT | DRAFT -> SUBMITTED | entries:submit | no (at least one MW value required) |
| APPROVE | SUBMITTED/CORRECTED -> APPROVED | entries:approve | no |
| RETURN | SUBMITTED -> DRAFT | entries:approve | yes |
| CORRECT | APPROVED/CORRECTED -> CORRECTED (new values) | entries:correct | yes |
| LOCK | APPROVED/CORRECTED -> LOCKED | entries:lock | no |
| UNLOCK | LOCKED -> CORRECTED (status only) | entries:unlock (SUPER_ADMIN) | yes |

- Optimistic locking: every PATCH/transition carries the entry `version`; a mismatch is 409. The row is locked while checked.
- Policy defaults awaiting confirmation: approver may equal submitter (`WORKFLOW_REQUIRE_DISTINCT_APPROVER=false`); lock by PBS_ADMIN or SUPER_ADMIN; unlock SUPER_ADMIN only.
- Bulk upsert (`PUT /entries/bulk`, DRAFT only): per-item savepoints; existing non-DRAFT rows are reported as `rejected`, never overwritten; duplicate keys in one request are a 422.
- Defense in depth: migration 0009 trigger rejects illegal status pairs, identity changes, and value changes outside DRAFT/correction, even if the service has a bug.

## Reporting (Phase 6)
- Endpoints (`reports:read`, scoped): `/reports/{pbs,grids,zones}` (grain HOURLY|DAILY), `/reports/completeness?group_by=pbs|grid|zone`, `/reports/missing-data`, `/reports/data-quality`. Date range is required; hourly max 31 days, others max 366.
- **Eligible statuses (D-02, implemented 2026-12-09):** ONE central, versioned policy (`entry_eligibility_policy_versions`, migration 0030) for reports and new forecasting targets; baseline APPROVED, CORRECTED, LOCKED. DRAFT is never eligible. The register's words map onto the existing workflow without new states: PENDING = `SUBMITTED`, REJECTED = returned to `DRAFT`. A report without `status=` uses the policy in force; a per-request choice is kept but recorded (`meta.statuses_overridden`, plus `meta.eligibility_policy_version`). A target that names no statuses gets the policy in force at creation. Every training run records the policy version, the statuses used and the entries excluded per status (`ml_training_runs.dataset_policy`, audit `training.dataset_extracted`). Changes: Super Admin only, future-effective, audited. CORRECTED counts by default although it awaits re-approval.
- **Attribution (no double counting):** each entry belongs to exactly one feeder and one assignment. Grid reports group by the feeder's grid; PBS reports by the entry's PBS; Zone reports by that PBS's zone. A grid whose feeders serve PBS in different zones therefore appears once in the grid report and is split across zones in the zone report, and the zone totals add up to the grid total. History uses the assignment effective at the measurement date, never the current one.
- **Measures:** per-hour sums of received_from_grid, local_generation and loadshed over feeders (assumes independent contributions: OPEN decision #4, echoed in `meta.warnings`). `entered_demand_*` is the sum of operator-entered `demand_mw`; its definition is NOT approved and it must not be treated as official demand. Daily rows give average and peak of the hourly sums plus hours reporting; energy (MWh) is intentionally not computed because it depends on the unconfirmed hour convention.
- **Scope:** a PBS-scoped user's grid/zone totals contain only their own PBS's entries; asking for a grid/zone/PBS outside scope is 404. REPORT_VIEWER reads its own (home) PBS by default; **D-04 (implemented 2026-12-09)**: a Super Admin may grant a viewer extra PBS one by one, read-only, with a reason and an optional inclusive end date; revocation applies on the viewer's next request; changing the viewer's role, home PBS or active flag (or giving the REPORT_VIEWER role any non-read permission) revokes every grant automatically. Totals and lists then cover the home PBS plus the granted ones (each PBS still counted once); per-PBS views default to the home PBS. A viewer with no PBS is denied.
- **Completeness (Task 10, 2026-12-09):** expected periods = the periods of each feeder-day's own operational schedule version (24 on the 00:00/60-minute grid, 48 or 96 on 30/15-minute grids; 24 for days without a schedule assignment, U-1), minus the old-grid periods superseded when the next version takes over at the start of the following day (U-5); a reassignment splits the expected periods between PBS exactly at the boundary. Present = distinct period starts with an entry in an eligible status; `any_status_periods` also counts drafts/submitted. Percentage is `null` when nothing is expected. The current day and the future are excluded because not all of today's periods are due yet. Missing data lists period numbers and Asia/Dhaka wall-clock ranges.
- **Report hours (Task 10, GATE-1/GATE-2):** entity and TOU reports use Asia/Dhaka clock hours of the period start (the range is the calendar date of the hour, not the operational date). A feeder's hour is the mean of its periods, used only when every period of the hour is present; otherwise it is missing (`partial_feeder_hours`), never partly filled. Feeder hours are then summed as before (AGG-1). TOU classifies clock hours, so a sub-hour peak period inside a MIXED hour is reported as MIXED (no allocation).
- **Missing data:** one row per feeder-day with fewer than 24 eligible hours, with the exact missing hours and how many exist only in non-eligible statuses.
- **Data quality (foundation only):** per PBS completeness, entry counts by status, null counts per measure among eligible entries, and number of entries that have been revised. No outlier/anomaly detection yet.

## User administration (backend B1, frontend F13)

**Status: PROPOSED.** The rules below are implemented conservatively in `backend/app/features/users/rules.py` (pure, unit-tested) and
need the business's confirmation. They were chosen so that nobody can gain more access than they already have.

**D-05 (owner decisions 2026-12-09, implemented):** what a PBS admin may do is configurable by a Super Admin, per account role
(PBS_OPERATOR, PBS_REPORT_VIEWER) and action (create; edit name; deactivate/reactivate; reset password; unlock). Each change is
a new version with a reason, applied immediately and audited. PBS admin, REB and super admin accounts are never delegable. The starting
version allows every action on operators and viewers (the behaviour described below). The limits on PBS, oneself and the last super
admin are fixed.

**R2 (owner approval 2026-12-10, implemented on `bpms_test`, no migration): REB account administration.**

* **Role changes (owner decisions 2026-12-10).** A super admin keeps its authority to change roles, and a PBS admin keeps its D-05
  role changes (EDIT on the current role and CREATE on the new one, own PBS). **A REB admin never changes a role** (`403
  role_change_not_allowed`; the whole request is refused, nothing applied; restating the current role is a no-op), and its edit form
  shows the role read-only. **No role change moves an account between BREB and a PBS (or no organization)** (`422
  role_change_not_allowed`): the organization is server-assigned at creation and PBS<->REB transitions are not part of R2.
* A **REB admin** (`users:manage`, role REB_ADMIN) has FIXED, non-configurable authority: create, edit, deactivate/reactivate, reset
  password and unlock accounts with the roles PBS_ADMIN, PBS_OPERATOR, PBS_REPORT_VIEWER, REB_OPERATOR, REB_REPORT_VIEWER, in any PBS.
  It can never create or manage a SUPER_ADMIN or REB_ADMIN account, and can do nothing at all to its own account through the admin API
  (`403 role_not_manageable`). It cannot move an account to another PBS: only a super admin moves an account between PBS.
* **Affiliation is server-assigned.** A REB account (REB_ADMIN, REB_OPERATOR, REB_REPORT_VIEWER) belongs to BREB and has no PBS; a PBS
  account has a PBS and no organization; a super admin has neither. The client never sends an organization (`organization_id` in a
  request = 422); a PBS for a REB account, or a PBS account without one, is `422 affiliation_invalid`. The database (0039 commit-time
  triggers) enforces the same table; the service checks it before COMMIT and answers a generic 422 without account details.
* Each write locks the actor (FOR SHARE) and the target (FOR UPDATE) in id order, then re-reads the actor: an actor deactivated, given
  another role or PBS, or stripped of `users:manage` since authentication is refused ("Your account changed ..."). Deactivation,
  password reset and a PBS move revoke the account's refresh tokens. The service checks the changed account's role/organization/PBS
  (`bpms_check_user_affiliation`) before COMMIT; the deferred 0039 triggers check again at COMMIT. Audit rows (`user.*` names unchanged) carry `organization_id`.
* `GET /users` returns the read-only `organization_id`. A PBS admin never sees REB accounts (404) and cannot create them.

* A **super admin** can create and manage any account, including other super admins.
* A **PBS admin** (`users:manage`) can create and manage only **PBS operators and PBS report viewers of their own PBS**, and only the actions the D-05 delegation allows. They cannot create,
  promote, edit or reset a PBS admin or a super admin, and cannot see accounts of other PBS (404) or PBS-less accounts.
* A PBS-scoped role requires a PBS; a super admin or REB account must have none. The PBS of an existing user can be changed only by a super admin.
* **Nobody can change their own role or PBS, deactivate themselves, or reset their own password through the admin API.** Anyone with
  `users:manage` may rename themselves. Everyone changes their own password with the self-service endpoint.
* The **last active super admin cannot be deactivated or demoted** (checked under a row lock so two simultaneous changes cannot both win).
* The email address is immutable. A new account gets a **generated temporary password, shown once** to the administrator; only its hash is stored.
* **Deactivating an account, resetting its password, or changing one's own password revokes every refresh token**, so the person is signed
  out everywhere. (Access tokens are short-lived and re-checked against the database on every request, so a deactivated user is refused at once.)
* Every change is written to the append-only audit log (`user.create`, `user.update`, `user.activate`, `user.deactivate`,
  `user.reset_password`, `user.unlock`, `auth.account_locked`, `auth.change_password`, `auth.change_password_failed`) without any password or hash.
* The admin API manages **one role per user**.

* **Temporary passwords must be replaced.** An account created by an administrator, or whose password an administrator reset, has
  `must_change_password = true`. Until the person changes it, the server answers every request except `GET /auth/me` and
  `POST /auth/change-password` with `403 password_change_required`; the UI only mirrors this. Changing it clears the flag and ends every
  session. Accounts that existed before migration 0015, and the first super admin created by `scripts/create_superuser` (who chose their
  own password), start with the flag off.
* **Lockout with backoff.** After `LOCKOUT_THRESHOLD` (5) consecutive wrong passwords an account locks for `LOCKOUT_BASE_SECONDS` (60), doubling
  with each further failure up to `LOCKOUT_MAX_SECONDS` (900); failures older than `LOCKOUT_RESET_SECONDS` (3600) are forgotten and a correct
  sign-in clears the count. While locked, even the correct password is refused with the same message as any other failure (so a lock does not
  reveal that an email exists) and extra attempts do not lengthen it. An administrator can **unlock** (`POST /users/{id}/unlock`) without
  touching the password, or reset the password (which also clears the lock). Both are audited (`user.unlock`, `auth.account_locked`).

Open questions for the business: may a PBS admin manage other PBS admins? is one role per user enough? should administrators be notified when
an account locks (needs an email channel, backlog E1)?


## Official demand definition (2026-11-25)
**Official demand definition (approved by the business owner, recorded 2026-11-25; supersedes every earlier note that the formula was unconfirmed):**

    Supply = Local Generation + Received from Grid
    Demand (MW) = Local Generation + Received from Grid + Load Shed + Loss

Example: 120 + 80 + 10 + 5 = 215 MW. It applies to historical demand, PBS and Zone aggregation, forecasting datasets, training, actual-versus-forecast evaluation and accuracy monitoring, with consistent units and intervals, no double-counted losses, and missing or inconsistent components identified (never silently treated as zero).

**Superseded (C10 added `loss_mw`; DEM-1 made `demand_mw` derived; the official target spec is DEM-1d in `docs/decisions.md`). Historical note, source-data gap (verified against migrations and ORM models 2026-11-25):** the schema stores `received_from_grid_mw`, `local_generation_mw`, `loadshed_mw` and an operator-entered `demand_mw`. There is **no `loss_mw` column or any other loss source** anywhere in the schema or API. The official formula therefore **cannot be calculated from stored data today**, and no loss value is invented or assumed. A `LINEAR` target over the three existing columns would omit Loss and must not be labelled official demand. Implementing the formula needs (1) an authoritative loss source (entered, measured or derived: to be decided by the business), (2) a migration, (3) an approved target definition version, (4) a decision on whether `demand_mw` stays an independent entry or becomes derived. Not done in Step 2; existing models and targets are unchanged.


## Anomaly review permission (D4)
Reviewing an anomaly flag needs `anomalies:review`, not `entries:approve`. Default holders: SUPER_ADMIN and PBS_ADMIN (the roles that could review before). PBS_OPERATOR and REPORT_VIEWER cannot. Viewing flags still needs `reports:read`. Migration 0019 seeds the permission.

## Amendment 1 rules (BPMS-DEC-001, 2026-12-03)

- **U-14 late-entry reason:** 10 to 200 meaningful characters (after trimming); whitespace-only is invalid; applies to new input only, stored reasons are untouched.
- **U-15 first TOU assignment:** applies to TOU schedule assignments only. A PBS with no TOU assignment of any kind may get its first one effective today or later even with historical entries; it never modifies, backfills or reclassifies entries. Operational-schedule assignment eligibility is unchanged.
- **D-03 separation of duties:** unconditional (no setting, no role exemption, SUPER_ADMIN and PBS_ADMIN included). The approver must differ from the submitter; for a corrected entry also from the latest corrector. A refused approval is audited (`entry.approve_denied`) and the entry stays pending. Forecasting target approval is a separate rule (`target_approval_require_distinct_user`), unchanged.
- **U-10 / U-5 grace period (B1):** one global value, 5 to 60 minutes inclusive, default 15, changed only by a Super Admin through versioned, future-effective, audited changes. The grace that applies to a period is the version in force at the period's end; nothing already decided is recalculated. No PBS-specific or schedule-specific grace exists. Not implemented (needs owner decisions): emergency (immediate) changes, and the other U-5 configuration items (day start, duration, convention), which stay pinned until the GATE tasks.
- **U-9 holiday calendar (B5):** one national calendar, managed by SUPER_ADMIN, every change audited and numbered in an append-only revision log. A retroactive change (date today or past) needs an explicit reason. A calculation pins the calendar revision it used; the calendar as of any revision is reproducible. Open: official source and owner; forecasting still has no holiday calendar (D-07, task D2).
- **U-4 holiday date for midnight crossings (B6):** every minute is classified by its own Asia/Dhaka calendar date; a period crossing midnight is split by date for the holiday decision, a holiday overrides, and a TOU boundary splits. Never the start date of the period, never the UTC date.
- **U-12 TOU assignment history (B7):** a dedicated, append-only, trigger-written history of PBS TOU assignments records creation, ending, modification and cancellation with actor, time and reason; the assignments can be reconstructed as known at any instant after migration 0028. Cancelling an assignment requires a reason. Operational-schedule assignments are not covered (not named by U-12).
- **U-7 PBS without a schedule (B8):** a new PBS receives no operational or TOU schedule automatically. Unscheduled PBS are listed for authorised users (schedules:read), per kind and per date, with the reason (never assigned, starts later, ended, gap). An administrator assigns a schedule explicitly (audited, with history). TOU calculations must not use any other schedule for an unscheduled PBS.
