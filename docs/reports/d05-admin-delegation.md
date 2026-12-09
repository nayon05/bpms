# D-05: configurable delegated user administration

Status: IMPLEMENTED and VERIFIED on `bpms_test` (WSL2, PostgreSQL 16.16) by the assistant, 2026-12-09.
With the owner's approval, migration 0032 was also applied to the dev database `bpms` (0031 -> 0032) with runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved; `bpms_app` password untouched).

## Owner decisions (2026-12-09)
1. A Super Admin configures **roles AND actions**: for each account role a PBS admin may manage, which of CREATE, EDIT (name or
   role), DEACTIVATE (also reactivate), RESET_PASSWORD, UNLOCK are allowed.
2. **PBS_ADMIN and SUPER_ADMIN accounts are never delegable.** Only PBS_OPERATOR and REPORT_VIEWER can appear in the matrix.
3. Changes take effect **immediately**, as a new immutable **version** with a reason, audited.
4. Baseline = **today's behaviour** (all 10 pairs), so nothing changed until a Super Admin changes it.

## What is fixed (not configurable)
A PBS admin sees and manages only accounts of their own PBS (others: 404). Only a super admin moves an account to another PBS.
Nobody changes their own role or PBS, deactivates themselves or resets their own password through the admin API; renaming oneself
stays allowed. The last active super admin cannot be deactivated or demoted. Super admins are never limited by the matrix.

## How it works
- Table `admin_delegation_versions` (0032): `grants text[]` of `ROLE:ACTION`, CHECK limits them to the 10 delegable pairs (no NULL),
  trigger refuses duplicates, UPDATE and DELETE, requires `version_no = latest + 1` and stamps `effective_from = clock_timestamp()`
  (a client cannot backdate or schedule). Version 1 seeded = all 10 pairs. Runtime grants SELECT, INSERT.
- Rules (`app/features/users/rules.py`, pure): `may(roles, delegation, role, action)`; `manage_problem(actor, target, action)`;
  `update_problem` asks for each change its own action: a name change or empty change EDIT, an active-flag change DEACTIVATE, a role
  change EDIT on the current role AND CREATE on the new one. Reset needs RESET_PASSWORD, unlock UNLOCK, creation CREATE.
  `may` intersects the matrix with the delegable pairs, so even a forged matrix naming an admin role grants nothing.
- The users service reads the version in force on every request for a non-super actor (`_actor(db, p)`).
- API (`/api/v1/admin-delegation`): `GET /current` (users:manage; what PBS admins may do now), `GET` (history) and
  `POST /versions` (complete new matrix + reason; 201; 409 `nothing_to_change`; 422 `grants_duplicate`, admin roles, unknown action,
  short reason) need `admin_delegation:manage` AND the SUPER_ADMIN role. Audit `admin_delegation.change` with old/new, added, removed.
- Frontend: the Users page reads `/current` for a PBS admin and offers only allowed buttons; until it loads, or if it fails, nothing
  is offered (fail closed, with a message). The create form offers only roles with CREATE. Super admins get the
  "What PBS admins may do" card (matrix of checkboxes, reason, undo, history).

## Evidence (2026-12-09)
- Backend: full suite 1343 passed, 1 failed (`test_dataset_extraction::test_assignments_created_after_the_cutoff_are_ignored`, the
  known WSL2 clock step; passed 3/3 on its own; an earlier full run instead hit the lockout test, also 3/3 alone).
  Least-privilege module excluded as before. New: 14 unit tests (`test_admin_delegation_rules.py`) + 8 integration
  (`test_admin_delegation.py`); the 47 existing user-rule tests pass unchanged. Migration up/down/up in `test_migrations.py` passes.
- Backend mutation testing: 25 mutants, 24 killed; 1 survivor is the service-level `users:manage` check on `GET /current`, which the
  router already enforces (defence in depth, equivalent from outside).
- Frontend: typecheck and lint clean; Vitest 270 tests in 35 files pass; node core 357 pass / 1 pre-existing fail (`repoHygiene`,
  the open `.gitignore` decision); contract and docs checks up to date; build 150.4 kB gzip (budget 250).
  9 frontend mutants, 8 killed; the survivor is the create-form re-check, redundant because the role list already offers only
  delegated roles (the server decides anyway).
- mypy: back to the 9 pre-existing errors; ruff clean on the changed files (import order fixed in `users/service.py`, which this change touched).

## Owner items
- Done (owner-approved, 2026-12-09):
  - `bpms` upgraded from 0031 to 0032 as the owner role;
  - grants re-applied without `APP_DB_PASSWORD`;
  - `--verify` passes;
  - a smoke test as `bpms_app` found version 1 in force with all 10 pairs, the guard trigger, and the SUPER_ADMIN permission;
  - `bpms_app` holds only SELECT and INSERT on the table (UPDATE refused);
  - the 9851 entries are untouched.
