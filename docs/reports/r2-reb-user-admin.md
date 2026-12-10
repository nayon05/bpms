# R2 — REB account administration and REB_ADMIN user management

Status: IMPLEMENTED and TESTED on the throwaway database `bpms_test` (PostgreSQL 16.16, port 5434) by the assistant, 2026-12-10,
against the owner's "R2 Implementation Prompt" of 2026-12-10.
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

Fixed limits for every actor:
- **No role change on an existing account, for anyone (super admin included).** `422 role_change_not_allowed`; the whole request
  is refused, nothing applied. Restating the current role is a no-op.
- Nobody deactivates, resets the password of, or changes the PBS of their own account through the admin API; a super admin or PBS admin
  may rename itself; **a REB admin may do nothing at all to its own account** (`403 role_not_manageable`).
- The last active super admin cannot be deactivated (row-locked check).
- Moving a PBS account to another PBS: **super admin only** (existing rule, kept); a REB admin gets 403. A move revokes the account's
  sessions.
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
4. Apply; revoke refresh tokens on deactivation, password reset and PBS move; check affiliation constraints; audit; commit.

`user_roles` is never deleted and re-inserted on edit (`set_single_role` is called only on create).

## 4. Changes from earlier behaviour (owner should note)

1. **Role changes removed for everyone.** Before R2 a super admin could change any role and a PBS admin (D-05: EDIT old + CREATE new)
   could switch operator <-> viewer. Per the owner's override clause ("Existing user roles must never be changed as part of R2. This
   requirement overrides all conflicting instructions"), both are now refused. The D-05 matrix still governs CREATE/EDIT/DEACTIVATE/
   RESET_PASSWORD/UNLOCK; its EDIT now means rename only. Tests that expected role changes were rewritten to expect refusal.
2. **PBS moves remain super-admin only.** The prompt says PBS accounts "may be moved between PBS assignments by authorized actors,
   subject to existing rules"; the existing rule allows only a super admin, so REB admins were NOT given moves. **Open owner decision:**
   should a REB admin be able to move PBS accounts between PBS? (Small change in `users/rules.update_problem`; not done.)
3. The frontend no longer fetches the D-05 delegation for a REB admin (its authority is fixed).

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

## 6. Tests and results (run by the assistant on `bpms_test`, 2026-12-10)

- Full backend suite: `uv run pytest` (least-privilege module excluded, as in earlier runs): **1919 passed, 0 failed**.
- Frontend: typecheck and ESLint clean; `test:core` 393 passed; `test:ui` 331 passed (40 files); build OK; bundle 151.7 kB gzip
  (budget 250 kB); `check:contract` and `check:docs` up to date.
- `export_frontend_contract --check` and `db_grants --check`: up to date. Ruff and mypy: no new findings in changed files (the 4 I001
  and the 10 mypy errors in reports/audit are present in HEAD).

Detail:
- Unit: table-driven `test_who_may_do_what_to_whom` (8 actor roles incl. a custom one × 7 target roles × 5 actions = 280 cases) plus
  self, REB-admin, affiliation, PBS-move and role-immutability cases (`test_user_rules.py`: 327 passed).
- Integration `test_reb_user_admin.py` (27 passed): REB admin creates each of the 5 roles (BREB auto for REB roles, PBS required for
  PBS roles), client `organization_id` = 422, REB with PBS = 422, REB admin cannot create/modify super admins, REB admins or itself
  (rows and audit unchanged), role changes refused for REB admin and super admin with rows unchanged, PBS moves super-only with session
  revocation, PBS admin never sees REB accounts (404) or creates them, REB_OPERATOR/REB_REPORT_VIEWER/PBS_OPERATOR/PBS_REPORT_VIEWER no
  writes, grants kept on edit and revoked on deactivation, audit snapshots carry `organization_id`, the DB affiliation backstop gives a
  generic 422, actor revalidation (deactivated or re-roled actor refused), and two real-concurrency tests on committed rows (removed
  afterwards): an actor being changed blocks the request, which is then refused; two requests on the same account serialise.

## 7. Security notes

- Authorization is enforced in `users/rules.py` + `users/service.py`; the UI only mirrors it (role select absent on edit, PBS field
  hidden for REB accounts, REB admin offered nothing on super admins, REB admins or itself).
- No hidden-account leak: PBS admins get 404 for REB/super accounts on GET, PATCH, reset and unlock; the affiliation error message
  names no account.
- No new permission, role, migration or grant. `db_grants --check`: up to date.
