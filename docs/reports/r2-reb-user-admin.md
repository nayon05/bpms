# R2 — REB account administration and REB_ADMIN user management

Status: IMPLEMENTED and TESTED on the throwaway database `bpms_test` (PostgreSQL 16.16, port 5434) by the assistant, 2026-12-10,
against the owner's "R2 Implementation Prompt" of 2026-12-10, CORRECTED the same day by the owner's decisions on role changes and
PBS transfers (super admin and PBS admin keep their role changes; only the REB admin is refused; only a super admin moves an account
between PBS).
**No migration. Migration 0039 unchanged. Dev `bpms` untouched (still 0038, checked read-only). Nothing committed or pushed.**
R3 to R6 not started.

## 1. Final authorization matrix (who may do what to which account)

Actions: CREATE, EDIT (rename), DEACTIVATE (and reactivate), RESET_PASSWORD, UNLOCK.

| Actor \ target role | SUPER_ADMIN | REB_ADMIN | REB_OPERATOR | REB_REPORT_VIEWER | PBS_ADMIN | PBS_OPERATOR | PBS_REPORT_VIEWER |
|---|---|---|---|---|---|---|---|
| SUPER_ADMIN | all | all | all | all | all | all | all |
| REB_ADMIN (fixed) | — | — | all | all | all, any PBS | all, any PBS | all, any PBS |
| PBS_ADMIN (D-05) | — (404) | — (404) | — (404) | — (404) | — | own PBS, per delegation | own PBS, per delegation |
| REB_OPERATOR, REB_REPORT_VIEWER, PBS_OPERATOR, PBS_REPORT_VIEWER | — | — | — | — | — | — | — |

Role changes (owner decisions, 2026-12-10, after review):
- **SUPER_ADMIN** keeps its authority to change roles. **PBS_ADMIN** keeps its D-05 role changes (EDIT on the current role and CREATE
  on the new one; PBS_OPERATOR <-> PBS_REPORT_VIEWER in its own PBS under the baseline).
- **REB_ADMIN never changes a role**: `403 role_change_not_allowed`, the whole request is refused and nothing applied; restating the
  current role is a no-op; its edit form shows the role read-only.
- **No role change crosses BREB and a PBS (or no organization)**: `422 role_change_not_allowed` for every actor. Not a new rule:
  the R2 prompt excluded PBS<->REB transitions, and before R2 no such change existed. Changes on one side remain possible for a super
  admin (PBS roles <-> SUPER_ADMIN, as before; REB_ADMIN/REB_OPERATOR/REB_REPORT_VIEWER among themselves).

Other fixed limits:
- Nobody deactivates, resets the password of, or changes the role or PBS of their own account through the admin API; a super admin
  or PBS admin may rename itself; **a REB admin may do nothing at all to its own account** (`403 role_not_manageable`).
- The last active super admin cannot be deactivated or demoted (all active super admins row-locked for such a change).
- **Moving an account to another PBS: SUPER_ADMIN only** (owner decision); REB admin and PBS admin get 403. A move revokes the
  account's sessions.
- Refusals by authority: `403 role_not_manageable`. Wrong role/organization/PBS combination: `422 affiliation_invalid`.

## 2. Affiliation (server-assigned)

| Role | organization_id | pbs_id |
|---|---|---|
| SUPER_ADMIN | NULL | NULL |
| REB_ADMIN, REB_OPERATOR, REB_REPORT_VIEWER | BREB (server sets it) | NULL (a PBS sent = 422 affiliation_invalid) |
| PBS_ADMIN, PBS_OPERATOR, PBS_REPORT_VIEWER | NULL | required (missing = 422 affiliation_invalid) |

`organization_id` is never accepted from a client (`extra="forbid"`: 422 on create and edit) and is returned read-only in `UserOut`.
A super admin or REB admin chooses the PBS of a new PBS account; a PBS admin always creates in its own PBS. The 0039 commit-time
triggers are the backstop: the service runs them (`SET CONSTRAINTS ... IMMEDIATE`) before COMMIT and turns a violation into a
generic `422 affiliation_invalid` that names no account (test: a monkeypatched wrong organization creates nothing).

## 3. Transaction order (create, update, reset password, unlock)

1. Lock the actor row `FOR SHARE` and the target `FOR UPDATE` in ascending id order (plus the active super admins `FOR UPDATE` only
   when deactivating), so two administrators cannot deadlock each other.
2. Re-read the actor: inactive, different role/PBS/organization, or no longer holding `users:manage` → `403 "Your account changed while
   this request was in progress; sign in again"`.
3. Load the target within the actor's scope (404 if invisible), check authority, refuse any role change, validate PBS/organization.
4. Apply (a permitted role change through `set_single_role`, as before R2); check THIS account's affiliation with
   `bpms_check_user_affiliation` (0039; the deferred triggers check again at COMMIT); revoke refresh tokens on deactivation, password
   reset and PBS move; audit (old and new roles, organization); commit.

## 4. Corrections after the owner's review (2026-12-10)

1. The first R2 version refused role changes for every actor. Corrected: super admin and PBS admin (D-05) role changes restored
   exactly as before R2 (same rules, same tests restored from `3e4ff42`); only the REB admin is refused (now 403, code
   `role_change_not_allowed`), plus the BREB<->PBS crossing refusal above.
2. PBS moves: SUPER_ADMIN only, confirmed by the owner; unchanged in code, now tested for REB admin and PBS admin.
3. Found while testing: the service's pre-COMMIT affiliation check used `SET CONSTRAINTS ... IMMEDIATE`, which fires EVERY pending
   deferred event of the transaction, not only the changed account's. In tests that left an unrelated role-less fixture user
   pending, a valid role change was refused. Production requests hold only their own rows, but the check now calls the 0039 function
   `bpms_check_user_affiliation(uid)` for the changed account only (no schema change; EXECUTE is PUBLIC by default; the commit-time
   triggers are unchanged).
4. The frontend no longer fetches the D-05 delegation for a REB admin (its authority is fixed).
5. Commit `db654de` ("Users role not complete") appeared on the branch during this work; it was not made by the assistant. The
   corrections are uncommitted changes on top of it.

## 5. Files changed for R2 (all uncommitted; R1 files listed in `r1-rbac-core.md`)

Backend: `app/features/users/{rules,repository,service,schemas}.py`, `scripts/export_frontend_contract.py` (new `REB_LEVEL_ROLES`).
Backend tests: new `tests/integration/test_reb_user_admin.py`; updated `tests/integration/{test_users_api,test_admin_delegation,
test_report_viewer_access,test_rbac_organizations}.py`, `tests/unit/{test_user_rules,test_admin_delegation_rules,test_rbac_seven_roles,
test_auth_hardening_wiring}.py`.
Frontend: `src/lib/users.ts`, `src/lib/screenMatrix.ts`, `src/features/users/{UserFormDialog,UsersPage,useDelegation}.tsx/.ts`,
`src/api/types.ts` (`organization_id`; `role` removed from `UserPatchBody`), generated `src/contract/generated.ts`; tests
`src/lib/{users,adminDelegation}.test.ts`, `src/features/users/UsersPage.test.tsx`.
Docs: this report, `docs/business-rules.md`, regenerated `docs/screen-permissions.md`.
Not changed: migrations (0039 included), `db_grants` / `deploy/postgres/app_role_grants.sql`, runtime privileges, dev `bpms`.

## 6. Tests and results (run by the assistant on `bpms_test`, 2026-12-10, after the corrections)

- Full backend suite (least-privilege module excluded, as in earlier runs): **1920 passed, 0 failed**.
- Frontend: typecheck and ESLint clean; `test:core` **394 passed**; `test:ui` **332 passed** (40 files); build OK; bundle 151.8 kB
  gzip (budget 250 kB); `check:contract` and `check:docs` up to date.
- `export_frontend_contract --check`, `db_grants --check`: up to date. Ruff/mypy: no new findings in changed files (the 4 I001 and
  10 mypy errors exist in HEAD).
- Unit: the authority table (8 actor roles incl. a custom one x 7 target roles x 5 actions), restored pre-R2 role-change tests for
  super and PBS admins, REB admin never changes a role (every manageable role x every other role, with rename/deactivate), BREB<->PBS
  crossing refused, PBS moves super-only.
- Integration `test_reb_user_admin.py` (28 tests): creation of each of the 5 roles by a REB admin (BREB auto, PBS required),
  `organization_id` refused, REB+PBS refused, no access to super admins, REB admins or itself (rows and audit unchanged), **REB admin
  role changes refused with rows and audit unchanged**, **super admin role changes (PBS_OPERATOR->PBS_ADMIN, REB_OPERATOR->
  REB_REPORT_VIEWER, SUPER_ADMIN->PBS_ADMIN) with audit, crossing refused**, **PBS admin D-05 role changes (operator<->viewer;
  never to/from PBS_ADMIN)**, PBS moves super-only with session revocation, PBS admin cannot see REB accounts, other roles no
  writes, grants kept on edit and revoked on deactivation, audit organization info, DB backstop (generic 422), actor revalidation,
  two real-concurrency tests on committed rows (removed afterwards).
- Restored pre-R2 expectations in `test_users_api.py` and `test_admin_delegation.py`; `test_report_viewer_access.py`: a super admin
  changing a REB viewer to REB operator revokes its grants ("automatic: role changed", the 0039 trigger).

## 7. Security notes

- Authorization is enforced in `users/rules.py` + `users/service.py`; the UI only mirrors it (role select absent on edit, PBS field
  hidden for REB accounts, REB admin offered nothing on super admins, REB admins or itself).
- No hidden-account leak: PBS admins get 404 for REB/super accounts on GET, PATCH, reset and unlock; the affiliation error message
  names no account.
- No new permission, role, migration or grant. `db_grants --check`: up to date.
