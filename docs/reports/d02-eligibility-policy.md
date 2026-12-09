# D-02: one central, versioned entry-eligibility policy

Date: 2026-12-09. Environment: WSL2 Ubuntu 24.04.5, PostgreSQL 16.16 (port 5434, `bpms_test`), Node 22.23. No secret values appear here.

## Outcome
COMPLETE. Migrations 0029 and 0030 are tested on `bpms_test`. With the owner's approval they were also applied to the dev database `bpms` (0028 -> 0030) and runtime grants re-applied and verified on 2026-12-09 by the assistant (owner-approved).

## What D-02 asked for, and what was missing
D-02 says which entry statuses count as evidence. Before this task:
- reports used a setting (`REPORT_DEFAULT_STATUSES`);
- each forecasting target had to list its own statuses;
- there was no single policy, no version, and no record of what was left out.

The owner's decisions (2026-12-09):

| Question | Decision |
|---|---|
| PENDING and REJECTED in the register | Mapped onto the existing workflow, no new states: PENDING = `SUBMITTED`, REJECTED = returned to `DRAFT`. |
| Where the policy lives | One central policy for reports and ML. |
| What is recorded | Counts of excluded entries per status. |
| DRAFT | Never eligible. |
| Per-request and per-target overrides | Kept, but always recorded. |

## What changed

### Shared logic
- **`app/shared/versioned_setting.py`**: the versioning rules shared by every global setting: version in force, future-only, ordering, and cancelling.
  - `flat_run_config.py` (U-8) now uses it. Its public API is unchanged and its tests pass unchanged.
  - The grace period (B1) is untouched.
- **`app/shared/eligibility_policy.py`**: the pure rules.
  - The workflow order.
  - The choices `SUBMITTED`, `APPROVED`, `CORRECTED`, `LOCKED`.
  - The default `APPROVED`, `CORRECTED`, `LOCKED`, the same as before.
  - Statuses are checked; DRAFT, duplicates, unknown values and an empty set are refused.
  - `exclusion_counts`, which counts excluded entries per status.

### Database (migration 0030)
- New table `entry_eligibility_policy_versions`:
  - a CHECK requires a non-empty subset of the four choices, with no NULL;
  - trigger `trg_eligibility_version_guard` makes versions immutable, unique, future-only and chronological;
  - a version may be deleted only before it takes effect, and the baseline never;
  - baseline version 1 is `APPROVED, CORRECTED, LOCKED`, effective from 2000-01-01.
- New column `ml_training_runs.dataset_policy` (JSONB). It is NULL for earlier runs, meaning "not recorded".
- New permission `eligibility:configure`, granted to SUPER_ADMIN only.
- Runtime grants on the table: SELECT, INSERT, DELETE.

### API (`/api/v1/eligibility-policy`)
- `GET` returns the overview.
- `POST /versions` schedules a change.
- `DELETE /versions/{id}` cancels a change that has not taken effect.
- All three need the permission AND the SUPER_ADMIN role.
- Changes are serialised with an advisory lock and audited as `eligibility_version.create` / `eligibility_version.cancel`.

### Reports
- With no `status=` in the request, a report counts the policy in force on the database clock.
- `meta` now carries `eligibility_policy_version` and `statuses_overridden`.
  - `statuses_overridden` is true only when the caller's set differs from the policy.
  - Sending the defaults explicitly is not an override.
- Excel and PDF exports print the version and the override.
- The `REPORT_DEFAULT_STATUSES` setting is removed. A leftover value in `.env` is ignored.

### `/meta`
- `report_default_statuses` now comes from the policy, not a setting.
- A new field, `eligibility_policy_version`, gives the version in force.

### ML
- `eligible_statuses` on a new target is optional. When it is left out, the target gets the policy in force at creation, stored on the target.
- Existing targets keep their statuses.
- Every training run stores `dataset_policy`:
  - the policy version in force at the extraction instant;
  - the policy statuses;
  - the statuses the target used;
  - `differs_from_policy`;
  - `extracted_at`;
  - `entries_considered`;
  - `excluded_by_status`, which counts each non-eligible status among the extracted entries (the latest revision as known at the cutoff).
- The same facts are written to a `training.dataset_extracted` audit row, committed before training starts so it survives a failed run, and to the `model.train_completed` audit row.

### Frontend
- `EligibilityCard` on the Reports page, shown to a Super Admin only.
- The report caption reads "Eligibility policy vN", plus a note when the statuses were overridden.
- The status filter's hint names the policy in force.
- New fields in the types; the contract was regenerated.

## Evidence (all run by the assistant on 2026-12-09)

### Backend
- **Full suite:** `uv run pytest --deselect tests/integration/test_least_privilege_role.py` gave **1300 passed, 0 failed**.
  - The least-privilege module is excluded because its `postgres` admin login is refused (owner item, see Stage 2).
- **New tests:**
  - `tests/unit/test_eligibility_policy.py` (18);
  - `tests/integration/test_eligibility_policy.py` (8: administration, roles, database guards, reports and `/meta` across a version change, target default, a real training run with exclusion counts);
  - an export header test;
  - the meta tests were updated.
- **Migrations:** `test_migrations.py` up/down/up passes. `alembic heads` = 0030.
- **mypy:** the same 9 baseline errors.
- **ruff:**
  - the new files are clean;
  - in the four existing files compared with `HEAD`, the number of findings is unchanged;
  - `meta/router.py`, `reports/export.py` and `ml/extract.py` had the same import-order findings at `HEAD`;
  - the other changed files were not compared with `HEAD`.
- **Gates:** `export_frontend_contract --check` and `db_grants --check` are up to date.

### Mutation tests
**21 killed, 1 equivalent.**
- One mutant first survived: recording the policy "now" instead of at the extraction instant. The training test now schedules version 2 and moves the database clock past it, and kills that mutant.
- The equivalent mutant is the CHECK's NULL clause: `<@` already rejects an array containing NULL.

### Frontend
- typecheck, lint, build (149.4 kB of 250 kB), `check:contract` and `check:docs` pass.
- Vitest: 33 files, 255 tests pass.
- node core: 345 pass, 1 pre-existing failure (`repoHygiene`: `.gitignore` lacks `playwright-report/`; S4, the owner's file).

## Not done / owner items
- Done (owner-approved, 2026-12-09):
  - `bpms` upgraded from 0028 to 0030 as the owner role;
  - `db_grants --apply` ran without `APP_DB_PASSWORD`, so the `bpms_app` password was not touched;
  - `--verify` passes;
  - a smoke test as `bpms_app` read both baselines and the two SUPER_ADMIN permissions, and the 9851 existing entries are untouched.
- Forecast-time inference reads the statuses of the model's own target, which is unchanged. D-02 does not change already-trained models.
