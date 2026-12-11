# R1 — RBAC core: BREB/PBS hierarchy, seven roles, reserved Super Admin permissions, REB grants

Status: IMPLEMENTED and TESTED on the throwaway database `bpms_test` (PostgreSQL 16.16, port 5434) by the assistant, 2026-12-10,
against the owner's written R1 approval of 2026-12-10 (sections 1-10).
**Not committed. Migration 0039 NOT applied to the development database `bpms` (still 0038, checked read-only) or production.**
R2 to R6 not started.

## 1. Permission matrix actually implemented (database seed == `ROLE_PERMISSIONS`, parity-tested)

| Permission | SUPER_ADMIN | REB_ADMIN | REB_OPERATOR | REB_REPORT_VIEWER | PBS_ADMIN | PBS_OPERATOR | PBS_REPORT_VIEWER |
|---|---|---|---|---|---|---|---|
| users:read | ✔ | ✔ | | | ✔ | | |
| users:manage | ✔ | ✔ (authority fail-closed, see §4) | | | ✔ | | |
| master_data:read | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| master_data:manage | ✔ | ✔ | | | | | |
| entries:read | ✔ | ✔ | ✔ | | ✔ | ✔ | ✔ |
| entries:write / entries:submit | ✔ | | ✔ (R1-A1, 0042) | | ✔ | ✔ | |
| entries:approve / correct / lock | ✔ | ✔ | | | ✔ | | |
| entries:unlock | ✔ R | | | | | | |
| reports:read | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| forecast:read | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| forecast:zone_read (new) | ✔ | ✔ | ✔ | ✔ (granted PBS only) | | | |
| forecast:train | ✔ | ✔ | | | | | |
| forecast:promote | ✔ R | | | | | | |
| forecast:target_manage | ✔ | ✔ | | | | | |
| forecast:target_approve | ✔ R | | | | | | |
| anomalies:review | ✔ | ✔ | ✔ | | ✔ | | |
| anomalies:configure | ✔ R | | | | | | |
| eligibility:configure | ✔ R | | | | | | |
| schedules:read / schedules:manage | ✔ R | | | | | | |
| report_access:manage | ✔ | ✔ | | | | | |
| admin_delegation:manage | ✔ R | | | | | | |
| audit:read | ✔ R | | | | | | |

R1-A1 (owner, 2026-12-11, migration 0042): REB_OPERATOR gained `entries:write` and `entries:submit`; see `docs/decisions.md`.

R = Super Admin reserved (9 permissions): `audit:read, forecast:promote, forecast:target_approve, entries:unlock, schedules:read,
schedules:manage, anomalies:configure, eligibility:configure, admin_delegation:manage`. PBS roles are unchanged from 0038.

## 2. Architecture as implemented

- **Organizations (Option A):** table `organizations`, exactly one row BREB (CHECK on the code, single-row unique index, guard
  trigger: no delete, no identity change). `pbs.organization_id` NOT NULL, set to BREB by the database on insert and immutable
  (no API field; a client value is ignored and the trigger enforces it). `users.organization_id`: BREB for REB roles, NULL
  otherwise. Organization membership grants nothing; scope comes from the role only.
- **Role/organization/PBS table + exactly one role**, enforced in the application (`users.rules.affiliation_problem`) AND at
  database COMMIT (deferred constraint triggers on `users` and `user_roles`).
- **Super Admin** = the SUPER_ADMIN role only (`Principal.is_super_admin`, `require_super_admin()`); ALL scope never implies it.
- **Reserved permissions, three layers:** `Principal.has/require` refuse a reserved permission to a non-super account;
  `load_principal` drops it (`effective_permissions`); triggers refuse mapping it to any other role and refuse marking a held
  permission reserved. Route-security unit test pins the set.
- **Scopes:** ALL (SUPER_ADMIN, REB_ADMIN, REB_OPERATOR), PBS (PBS roles), GRANTED (REB_REPORT_VIEWER), NONE (anything
  inconsistent). GRANTED fails closed: no PBS chosen on a per-PBS view → 422 "Choose a PBS you have been granted"; ungranted PBS →
  404 identical to a non-existent PBS.
- **Grants (D-04 amended):** recipients only active, sole-role REB_REPORT_VIEWER of BREB without PBS, all permissions read-only;
  PBS_REPORT_VIEWER never. Managed by `report_access:manage` AND role SUPER_ADMIN or REB_ADMIN AND ALL scope (a custom role given
  the permission is refused). Revoked transactionally by trigger on any role change, organization/PBS change, deactivation, or a
  non-read permission added to REB_REPORT_VIEWER. History never deleted. Grant/revoke/expiry apply on the next request.
- **D-05:** history untouched; one version appended for the rename; old name refused in new versions.
- **Least privilege:** `bpms_app` gets SELECT only on `organizations`.

## 3. Migration 0039

Upgrade refuses, changing nothing, when: a role it creates already exists; a grant is in force; any account has zero or several
roles; a SUPER_ADMIN has a PBS or a non-super account has none; **a role other than SUPER_ADMIN holds a permission that becomes
reserved** (added in this round). Dev `bpms` checked read-only today: every precondition is 0, so 0039 should apply; not tried.

Downgrade refuses while any account holds a REB role, any user has an organization, or a delegation version newer than 0039's
exists; it never deletes users, grants or audit rows, deletes only its own appended delegation version and restores the 0031/0032
functions verbatim. Migrations 0001-0038 unchanged.

## 4. Deviations from the approval / open items (please review)

1. **REB_ADMIN user-management authority (§6) is NOT implemented.** `users:read` and `users:manage` are seeded as approved;
   REB_ADMIN can list and read users (ALL scope, including Super Admin accounts), but the user rules still let only SUPER_ADMIN and
   PBS_ADMIN manage accounts, so every create/edit/deactivate/reset/unlock by REB_ADMIN is refused (403; an edit of its own name is
   422, nothing changes). Implementing "manages PBS_ADMIN, PBS_OPERATOR, PBS_REPORT_VIEWER, REB_OPERATOR, REB_REPORT_VIEWER, never
   SUPER_ADMIN/REB_ADMIN/itself" requires the REB account administration I scoped as R2 (REB roles in the user API, server-set
   organization, PBS↔REB role changes). Your approval both approves §6 and forbids starting R2, so I stopped at fail-closed.
   Decision needed: implement §6 as part of R1, or as R2.
2. `report_access:manage` additionally requires the SUPER_ADMIN or REB_ADMIN role (and ALL scope). This is narrower than the
   permission alone; it keeps custom roles from managing grants.
3. `db_grants --verify` on `bpms_test`: 40 problems, all "missing" grants and none excess, because migration tests drop and
   recreate every table on the throwaway database. `--apply` was NOT run: it alters the cluster-wide `bpms_app` role shared with
   dev `bpms`. `--check` (committed SQL current) passes. The opt-in least-privilege test module stays excluded (its `postgres`
   admin login is refused).
4. Role display labels in the UI are the generic humaniser ("Pbs report viewer"); the grant card lists REB_REPORT_VIEWER
   accounts, but REB accounts cannot be created through the API until §6/R2.
5. `/auth/me` keeps the field name `extra_pbs_ids` (now: the granted PBS) and adds `organization_id`.

## 5. Tests (actual results)

Target verified before every destructive run: `current_database() = bpms_test`, port 5434. `bpms_test` was re-migrated
0039 → 0038 → 0039 after the matrix change; it was also repaired once earlier (purged and upgraded) after a test left it at 0037.

| Command | Result |
|---|---|
| `uv run pytest -q --ignore=tests/integration/test_least_privilege_role.py` (full backend) | **1606 passed, 0 failed** |
| `uv run pytest tests/unit` | 1114 passed |
| `tests/integration/test_migrations.py` (up/down-to-base/up, ORM parity, downgrade refused with a REB account, upgrade refused while a role holds a soon-reserved permission) | 4 passed |
| `tests/integration/test_rbac_organizations.py` (hierarchy, commit-time table, one role, reserved permissions on all six non-super roles, role-name guard, REB_ADMIN 403 on every reserved route of the app, mis-seeded reserved permission ignored, seven scopes over HTTP, approved matrix in DB and at login, REB_ADMIN master data / entry review (D-03 applies) / grants, users:manage fail-closed, GRANTED 422/404, D-05) | 43 passed |
| `tests/integration/test_report_viewer_access.py` (REB viewer reads only granted PBS everywhere incl. exports, no id/code/name leaks, tampered filters, revocation and expiry on next request, recipient rules, managers, automatic revocation, DB guards) | 10 passed |
| `scripts.export_frontend_contract --check`, `scripts.db_grants --check` | up to date |
| `scripts.db_grants --verify` on bpms_test | exit 1, 40 missing grants, 0 excess (see §4.3) |
| ruff (changed files vs HEAD) | no new findings |
| mypy app | 10 errors, all pre-existing in files R1 does not touch |
| Frontend: typecheck, lint | clean |
| Frontend: `npm test` | core 390/390, Vitest 327/327 |
| Frontend: build, check:bundle, check:contract, check:docs | OK, 151.4 kB gzip, up to date |

Intermittent: one failure in an earlier partial run did not reproduce and was not identified; the holiday-coverage forecast test
failed once in an earlier full run (`InsufficientHistoryError`) and passed alone and in every later run (WSL2 clock steps).

Test changes reflecting approved behaviour (no control weakened): five custom-role tests use `helpers.force_reserved` (asserts the
database refuses, then proves the application also refuses); a custom role with `schedules:read` is refused reading; the
delegation baseline is version 2; two migration tests purge their own role-less rows before `upgrade head`, `test_loss_mw` gives
its history user one role; the PBS_REPORT_VIEWER rename across backend and frontend tests.

## 6. Files

Added: `backend/app/features/organizations/{__init__,models}.py`, `backend/migrations/versions/0039_rbac_organizations.py`,
`backend/tests/integration/test_rbac_organizations.py`, `backend/tests/unit/test_rbac_seven_roles.py`, this report.

Modified (backend app/scripts): `app/core/permissions.py`, `app/models.py`, `app/features/{admin_delegation/{repository,schemas,service},
anomalies/rules, auth/{router,schemas}, eligibility/rules, pbs/models, report_access/{models,repository,router,rules,schemas,service},
schedules/rules, users/{models,repository,rules}}.py`, `scripts/{db_grants,demo_data,seed_demo}.py`,
`deploy/postgres/app_role_grants.sql`, `docs/screen-permissions.md` (generated).

Modified (backend tests): `tests/integration/{helpers, test_admin_delegation, test_anomalies_api, test_auth_api, test_constraints,
test_demand_derived, test_eligibility_policy, test_entry_period_backfill, test_flat_run_threshold, test_grace_api,
test_holiday_coverage, test_loss_mw, test_master_data_api, test_meta_api, test_migrations, test_report_viewer_access,
test_reports_api, test_schedules_api, test_target_definitions_api, test_users_api}.py`, `tests/unit/{test_admin_delegation_rules,
test_anomaly_review_migration, test_demo_data, test_entry_workflow, test_permissions, test_report_viewer_scope, test_route_security,
test_schedule_admin_wiring, test_schedule_rules, test_user_rules}.py`.

Modified (frontend): `src/contract/generated.ts` (generated), `src/lib/{permissions,reportAccess}.ts`,
`src/features/users/ReportAccessCard.tsx`, and tests `src/a11y.test.tsx`, `src/features/{audit/AuditPage, forecasting/{ForecastDashboardPage,
ModelsPage, PipelineStatusPage, TargetsPage, TrainingRunsPage}, master-data/PbsPage, reports/ReportsPage, users/{AdminDelegationCard,
ReportAccessCard, UsersPage}}.test.tsx`, `src/lib/{adminDelegation, anomalies, audit, models, permissions, reportAccess, screenMatrix,
targets, users, workflow}.test.ts`.
