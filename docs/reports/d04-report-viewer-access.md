# D-04: report viewers may read extra PBS, granted one by one

Date: 2026-12-09. Environment: WSL2 Ubuntu 24.04.5, PostgreSQL 16.16 (port 5434, `bpms_test`), Node 22.23. No secret values appear here.

## Outcome
COMPLETE. Migration 0031 is tested on `bpms_test`, and with the owner's approval it was also applied to the dev database `bpms` (0030 -> 0031) with runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved; `bpms_app` password untouched).

## Decision (register BPMS-DEC-001)
> REPORT_VIEWER defaults to own PBS; extra PBS individually assigned, auditable, immediately revocable, enforced in
> APIs/reports/exports.

Owner answers (2026-12-09):

| Question | Answer |
|---|---|
| Who grants and revokes | Super Admin only. |
| Who may receive | Only an account whose role is REPORT_VIEWER, with a home PBS, and only while all its permissions are read-only. |
| Expiry | An optional end date (inclusive, Asia/Dhaka). |
| Role, home PBS or active flag changes | Every grant is revoked automatically. Nothing comes back by itself. |

## Design
### The fail-closed invariant
Extra PBS can exist only on a principal that:
- has REPORT_VIEWER as its only role;
- has a home PBS;
- holds only the four read permissions `master_data:read`, `entries:read`, `reports:read` and `forecast:read`.

`Principal` refuses to be built otherwise. As a result, no write path can ever reach an extra PBS; the write code is unchanged.

### Scope
`Scope` keeps `pbs_id`, the HOME PBS, and adds `extra_pbs_ids` and `readable_pbs_ids`.
- **Lists and totals** cover every readable PBS. This includes the PBS, zone, grid, feeder, assignment, entry and anomaly lists; the PBS, zone and grid reports; completeness, missing data and data quality; exports; and the model and run lists.
- **Per-PBS views** (forecast, operational time, target data quality) still default to the home PBS and accept an extra PBS when it is chosen explicitly.
- **Anything else** stays a 404, so existence is not revealed.
- **User administration** stays home-only.

### Immediate effect
The JWT carries only the user id, and the principal is rebuilt from the database on every request. A grant or a revocation therefore applies on the viewer's very next request. Integration tests prove this with the same token.

### Database (migration 0031)
- `report_viewer_pbs_grants` is the grant history:
  - rows are never deleted;
  - only the revocation may be written, once, and with nothing else changed alongside it;
  - at most one active grant per viewer and PBS (`uq_rvg_active`).
- The trigger `trg_rvg_guard` checks the recipient: an active account whose only role is REPORT_VIEWER, with a home PBS, never that home PBS, and an end date not in the past.
- Automatic revocation triggers. `revoked_by` NULL means "automatic".

  | Trigger | Revokes when |
  |---|---|
  | `trg_rvg_revoke_on_user_change` | the home PBS changes or the account is deactivated |
  | `trg_rvg_revoke_on_role_removed` | REPORT_VIEWER is removed from the account |
  | `trg_rvg_revoke_on_role_widened` | the REPORT_VIEWER role is given any non-read permission (all viewers) |

- Permission `report_access:manage`, seeded to SUPER_ADMIN only.
- Runtime grants: SELECT, INSERT, UPDATE. There is no DELETE.

### API (`/api/v1/report-viewer-access`)
All routes need the permission AND the SUPER_ADMIN role.
- `GET` lists grants. Filters: `user_id`, `pbs_id`, `include_ended`.
- `POST` grants a PBS. Codes:
  - 422: `not_report_viewer`, `user_inactive`, `no_home_pbs`, `home_pbs`, `viewer_role_not_read_only`, `valid_to_in_past`;
  - 409: `already_granted`;
  - 404: unknown user or PBS.
- `POST /{id}/revoke` revokes with a reason; 409 `already_revoked`.
- Re-granting a PBS whose grant has passed its end date closes the old grant ("superseded by a new grant").
- Audit actions: `report_access.grant` and `report_access.revoke`. A user update that triggered automatic revocations records `report_access_revoked: n`.
- `/auth/me` now returns `extra_pbs_ids`.

### Frontend
- `ReportAccessCard` on the Users page, for a Super Admin only: list, grant (viewer, PBS, optional end date, reason) and revoke (reason).
- The Profile page shows "own PBS, plus read-only access to ...".
- Pure rules in `src/lib/reportAccess.ts`.

## Evidence (run by the assistant on 2026-12-09)

### Backend
- **Full suite** (`--deselect tests/integration/test_least_privilege_role.py`): **1322 passed, 0 failed**. The least-privilege module is excluded because its admin login is refused.
  - An earlier full run had one failure, in a different, unrelated test each time (see the clock finding below).
- **New tests:**
  - `tests/unit/test_report_viewer_scope.py` (14);
  - `tests/integration/test_report_viewer_access.py` (8). These cover visibility across every list, report and export, the same-token revocation, writes staying 403, the end date and re-grant, recipient rules, Super Admin only, all three automatic revocations plus the widened role, the fail-closed read rule with the trigger disabled, and the database guards.
- **Migrations:** `test_migrations.py` up/down/up passes; `alembic heads` = 0031.
- **Gates:** `db_grants --check` and `export_frontend_contract --check` are up to date.
- **mypy:** the same 9 baseline errors.
- **ruff:** the new files are clean, and no touched file has more findings than at `HEAD`.

### Mutation tests
**52 killed, 1 equivalent.**
- The equivalent mutant is the `load_principal` pre-check: `resolve_scope` applies the same rule again, so the pre-check only saves a query.
- The first round's survivors were real test gaps, and were closed:
  - the zone, grid and anomaly lists weren't exercised;
  - the trigger's column-immutability branch wasn't reached, because no test sent a column change together with a revocation.

### Frontend
- typecheck, lint, `check:contract` and `check:docs` pass.
- Vitest: 34 files, 262 tests pass.
- node core: 351 pass, 1 pre-existing failure (`repoHygiene`, S4).
- Build: 150.2 kB of 250 kB.

## Finding: the WSL2 clock steps backward
During a full run, a monitor sampling the wall clock against the monotonic clock every 50 ms logged these steps:

| Time | Step |
|---|---|
| 11:42:42 | -1.510 s |
| 11:43:12 | -1.482 s |
| 11:43:43 | -1.585 s |
| 11:44:14 | -1.643 s |

The system clock steps back about 1.5 s every 30 s: it runs fast and is repeatedly pulled back. This is the same phenomenon as the Stage 2 JWT `iat` failures.
- Tests that fix a moment and later compare it with timestamps the database writes can fail intermittently when a step falls in between. Two different tests failed in two runs: `test_drift_check` (pipeline status) and `test_target_definitions_api` (data quality, `IndexError`).
- Each passes alone, repeatedly, and the monitored full run passed 1322/1322.
- This is an environment issue (WSL2 time synchronisation), not a D-04 regression.
- Production on Ubuntu with systemd and NTP (D-09) should not see 1.5-second steps, but that has not been measured.

## Not done / owner items
- Done (owner-approved, 2026-12-09):
  - `bpms` upgraded from 0030 to 0031 as the owner role;
  - grants re-applied without `APP_DB_PASSWORD`;
  - `--verify` passes;
  - a smoke test as `bpms_app` found the table, the four triggers and the SUPER_ADMIN permission, and a viewer principal loads with no extra PBS;
  - the 9851 existing entries are untouched.
- WSL2 clock drift: fixing the host and WSL time synchronisation is the owner's call. Changing those tests to tolerate clock steps would be a separate, approved change.
