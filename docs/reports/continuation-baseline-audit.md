# Continuation baseline audit (Stage 0)

Date: 2026-12-08 (Asia/Dhaka). Auditor: Claude Code. Scope: read-only inspection of `~/bpms` and the real WSL2/PostgreSQL environment.
No application code, frontend, schema, migration, grant, environment file or credential was changed. This report is the only file created.
No secret values are reproduced here.

## Outcome
COMPLETE (audit). The baseline is **not yet clean**: 2 deterministic test failures, 2 order-dependent failures, 1 intermittent failure, and 3 security findings (S1-S3) that need the owner's decision.

## 1. Environment (confirmed)

| Item | Observed |
|---|---|
| OS | Ubuntu 24.04.5 LTS under WSL2 (kernel 6.18 WSL2) |
| PostgreSQL | One cluster: **16 main, port 5434, online**, listening on 127.0.0.1 only. Server reports PostgreSQL 16.16 |
| Python / uv | 3.12.3 / uv 0.13.10; `backend/.venv` present |
| Node / npm | v22.23.5 / 10.9.9; `frontend/node_modules` present |
| Alembic | 28 revision files 0001-0028; `alembic heads` = `0028 (head)` |
| Baseline ZIP | `bpms-phase11-fix21-b8-wsl2.zip` found in the Windows Downloads folder (sha256 prefix `eaee7858637906ae`) |

## 2. Databases and roles (confirmed, read-only catalog queries)

| Database | Owner | Extensions | alembic_version | public tables | bpms_app table grants |
|---|---|---|---|---|---|
| `bpms` (development) | `bpms` | postgis 3.4.2, btree_gist 1.7 | **0028** | 36 (35 owned by `bpms`, 1 by `postgres` = PostGIS `spatial_ref_sys`) | SELECT 34, INSERT 31, UPDATE 19, DELETE 15 |
| `bpms_test` (integration) | `bpms` | postgis 3.4.2, btree_gist 1.7 | **0028** | 36 (same split) | **none** (expected: `test_migrations` drops and recreates the tables after the least-privilege module runs, so its grants do not survive a full run) |

Development data present: 2 zones, 3 PBS, 9 users (not reseeded; not modified).

| Role | SUPERUSER | CREATEROLE | CREATEDB | LOGIN | INHERIT | BYPASSRLS | REPLICATION |
|---|---|---|---|---|---|---|---|
| `postgres` | yes | yes | yes | yes | yes | yes | yes |
| `bpms` (schema owner) | no | **yes** | no | yes | yes | no | no |
| `bpms_app` (runtime) | **no** | no | no | yes | **no** | no | no |

- `bpms` is a member of `bpms_app` WITH ADMIN OPTION (PostgreSQL 16 grants this automatically to the CREATEROLE role that created it).
- `bpms_app` has CONNECT on both databases and USAGE (not CREATE) on schema `public`. No per-role/per-database settings exist.
- `bpms_app` attributes match exactly what `scripts/db_grants.role_statement()` sets. Nothing shows that the failed attempts changed any attribute.
- **No table has row-level security enabled** in either database. The project relies on repository-level scope plus table grants, not RLS. (The continuation prompt's mention of RLS doesn't match the code.)

## 3. Connection targets (values never displayed)

| Setting | Source | Target |
|---|---|---|
| `DATABASE_URL` (runtime) | `backend/.env` (mode 600) | user `bpms_app`, localhost:5434, db `bpms` (**correct; not the superuser**) |
| `TEST_DATABASE_URL` | `~/.bpms-env` (sourced by `~/.bashrc`) | user `bpms`, localhost:5434, db `bpms_test` (**correct**) |
| `TEST_DB_ADMIN_URL` | `~/.bpms-test-env` (mode 600, edited 16:23, **not** sourced by `.bashrc`) | user **`postgres` (superuser)**, localhost:5434, db `bpms_test` |
| `TEST_APP_ROLE_PASSWORD` | `~/.bpms-test-env` | **equal** to the password in `backend/.env` (compared in-process, not printed) |
| `APP_DB_PASSWORD` | `~/.bpms-env` | equal to the `backend/.env` password |
| `DB_PASSWORD` | `~/.bashrc` line 124 (plain export) | differs from the runtime password (presumably the `bpms` owner password) |

- A live read-only login as `bpms_app` to `bpms` with the `.env` credentials **succeeds** (current_user `bpms_app`, not superuser). Development API credentials are valid now.
- `backend/.env` defines `ARTIFACT_DIR` twice (harmless; the last one wins).

## 4. Least-privilege blocker (prompt section 8): current state

Evidence from `/var/log/postgresql/postgresql-16-main.log` (read with the password redacted):

| Time | Connection | Result |
|---|---|---|
| 14:35:56 | `bpms@bpms` | `permission denied to create role` (an earlier `--apply` as `bpms`, before the role existed) |
| 16:16:20, 16:19:27 | `bpms@bpms_test` | `permission denied to alter role`: *Only roles with the SUPERUSER attribute may change the SUPERUSER attribute* (the reported 20-test fixture failure) |
| 16:31:03 | `postgres@bpms_test` | 2x password authentication failed (wrong postgres password, then corrected) |
| 16:32:39 | `bpms_app@bpms_test` | 15 `permission denied` + 2 `must be owner` = **the 17 parametrized denials ran as intended** |
| 16:34:57 | `bpms_app@bpms_test` | the same 17 denials again, during the full `verify-all.sh` run |

**Root cause (confirmed):** `role_statement()` always issues `ALTER ROLE bpms_app ... NOSUPERUSER ...`. On PostgreSQL 16 only a superuser may name the SUPERUSER attribute in ALTER ROLE, even to set it to false. `TEST_DB_ADMIN_URL` pointed at `bpms` (CREATEROLE, not superuser). The owner has since pointed it at `postgres`.

**Status:** the latest full run (16:34) reports `4 failed, 1251 passed, 0 skipped`, compared with `1231 passed, 20 skipped` before. Together with the log this strongly indicates that **all 20 least-privilege tests executed and passed**. The `-q` log does not name them, so a named, targeted run is still owed (Stage 1). It changes cluster-wide role state, so it was not run in Stage 0.

Design gaps found (to address in Stage 1):
1. The module connects to the database named in **`TEST_DB_ADMIN_URL`**, not `TEST_DATABASE_URL`, although its docstring says the opposite. Nothing checks that the two name the same database, or that the name contains `test`. Today both are `bpms_test`, but a mis-set admin URL would apply grants to (and REVOKE ALL on) whatever database it names.
2. `rotate=True` sets the **cluster-wide** `bpms_app` password to `TEST_APP_ROLE_PASSWORD`. It is safe today only because that value equals the development `.env` password. A different value would silently break the development API.
3. `ALTER ROLE ... PASSWORD %L` via `EXECUTE format()` puts the plaintext password into the statement text. When the statement fails, PostgreSQL writes it into the error CONTEXT, which reaches **the client exception and the server log** (see S1).

## 5. Known integration failures: reproduction status

Targeted re-run against `bpms_test` only (target asserted first; tests run in rolled-back transactions):
`uv run pytest -q tests/integration/test_metrics_endpoint.py::...no_secrets test_operational_schedule_schema.py::test_assignment_dates_and_references_are_checked test_spatial_filter.py::test_pbs_within_radius_nearest_first_and_unlocated_pbs_never_match test_tou_schema.py::test_a_draft_can_be_edited_and_deleted_after_its_bands_are_removed test_grace_api.py`
-> **2 failed, 10 passed**.

| # | Test | Earlier report | Full run 16:34 | Isolated now | Finding |
|---|---|---|---|---|---|
| 1 | metrics `..._no_secrets` | FAIL | FAIL | **PASS** | Order-dependent. The process-wide metrics registry keeps route series from earlier tests. The label `route="/api/v1/auth/change-password"` contains the word "password". The assertion is overly broad, and no credential appears. pytest's message also printed a snippet for the token clause. That looks like pytest's explanation of a passing `not in`, but Stage 2 must confirm the token is truly absent. |
| 2 | operational schedule FK | FAIL | FAIL | **FAIL** | Deterministic. The FK `pbs_operational_schedule_assignments_pbs_id_fkey` **is** `ON DELETE RESTRICT` (`confdeltype='r'` in both DBs, matching migration 0021). The test asserts the word `RESTRICT` in the error text. The comment quotes the newer PostgreSQL wording ("violates RESTRICT setting of foreign key"); PostgreSQL 16 says only "violates foreign key constraint". The schema is correct and the test's expectation depends on the PostgreSQL version. |
| 3 | spatial filter 401 | FAIL | pass | **PASS** | Intermittent, not reproduced in 2 runs. Needs a token/clock/fixture investigation in Stage 2. |
| 4 | TOU draft delete FK | FAIL | FAIL | **FAIL** | Same cause as #2: `tou_time_bands_tou_schedule_version_id_fkey` is `confdeltype='r'` (migration 0023). |
| 5 | `test_grace_api.py::test_a_future_version_is_scheduled_audited_and_can_be_cancelled_before_it_starts` | (not reported) | **FAIL** (`KeyError: 'version_no'`) | **PASS** (whole module) | **New, order-dependent failure** not in the owner's list. In the full suite the create after a cancel returned an error body. It replaced #3 among the 4 failures of the latest run. |

## 6. Latest verification report (`verify-report.txt`, 2026-12-08 16:34, integration RUN)

| Step | Result |
|---|---|
| uv sync, pip-audit, contract check, grants-file check | PASS |
| backend pytest | **FAIL**: 4 failed, 1251 passed (unit-only run at 15:28: 908 passed) |
| ruff check | WARN: 137 findings (96 auto-fixable) |
| ruff format --check | WARN: 279 files would be reformatted |
| mypy | WARN: 9 errors (8 missing stubs openpyxl/reportlab, 1 `Select` typing in audit repository) |
| frontend npm install | PASS, but `npm install` reports 10 vulnerabilities (6 moderate, 1 high, 3 critical) in the **full** tree. The production gate (`--omit=dev --audit-level=high`) reports 0 |
| frontend typecheck, lint, test (31 files / 242 Vitest + core), build, bundle (149.3 kB / 250 kB), check:contract, check:docs | PASS |
| smoke (15:00) | API start, `/health` 200, `/health/ready` ready with no missing extensions, openapi 89 paths, `/auth/me` 401 unauthenticated |

## 7. Working tree versus the baseline ZIP

**Discrepancy with the continuation prompt:** `~/bpms` **is** a Git repository. It has one commit `19b4fa6 chore: initialize BPMS project` (609 files), the working tree is clean, `origin` = a GitHub repository, and `main` is in sync with `origin/main`, so **the commit has been pushed**.

Differences from `bpms-phase11-fix21-b8-wsl2.zip` (all made by the owner on 2026-12-08; preserve them):

| File | Change |
|---|---|
| `backend/migrations/env.py` | adds `sys.path` insert and `import app.models` (mapper registration) |
| `backend/scripts/create_superuser.py`, `seed_demo.py`, `backend/workers/main.py` | add `import app.models` (unsorted import, so ruff I001) |
| `verify-all.sh` | preflight fix: `pg_available_extensions.name` instead of the non-existent `extname` column (a real bug fix) |
| `.gitignore` | rewritten. **No longer ignores** `var/` (model artifacts dir `backend/var/artifacts`, currently empty), `*.zip`, `coverage/`, `playwright-report/`, `test-results/` |
| New: `BPMS_HANDOFF_v4_CONTINUATION_PROMPT.md`, root copy of `wsl2-ubuntu-setup-and-testing-manual.md` (identical to the docs copy), `backend/uv.lock`, `frontend/package-lock.json`, `backend/users.txt`, `backend/.env` (ignored) | |

`docs/frontend_implementation_plan.md` and `frontend_implementation_plan.md` are byte-identical.

## 8. Security findings (need owner decisions; nothing was changed)

- **S1: live runtime password in the PostgreSQL server log.** `postgresql-16-main.log` holds 3 plaintext `PASSWORD '...'` literals (14:35:56, 16:16:20, 16:19:27). All 3 **equal the current `bpms_app` password** in `backend/.env`. The file is readable by the `adm` group, which includes this user. The same value was also shown in the owner's terminal in the pytest exception. Recommendation (needs approval): (a) change `role_statement` so the password never appears in SQL text, for example by sending a client-side SCRAM-SHA-256 verifier; (b) then rotate the `bpms_app` password once and update `backend/.env`, `APP_DB_PASSWORD` and `TEST_APP_ROLE_PASSWORD` together; (c) purge or rotate the affected log lines (needs sudo). Do (a) first, or the rotation's own statement could leak again on an error.
- **S2: `backend/users.txt` is committed and pushed to GitHub.** It lists 8 demo user e-mails with roles, a "super user" e-mail, and a line that appears to be a plaintext password. During this audit my masking did not cover that one line, so the value was displayed once in this session's tool output. It is not repeated in this report. Recommendation: if that password is in use, change it. Remove the file from the repository and move the content to an ignored location. History rewriting/force-push is the owner's call (not done; CLAUDE.md forbids it without authorization). Check whether the GitHub repository is private.
- **S3: plain secrets in shell profile.** `~/.bashrc` exports `DB_PASSWORD` in plaintext, so every shell and child process inherits it. Prefer the mode-600 `~/.bpms-env` pattern already in use.
- **S4 (hygiene):** the new `.gitignore` drops `var/` and `*.zip`. Model artifacts or project archives could be committed by accident.

## 9. Documentation discrepancies

- `CLAUDE.md` §6 says there is "no `loss_mw` column". Migration **0018 `entry_loss_mw`** exists and is applied, and `loss_mw` is used in 17 app files (C10, `docs/development_status.md`). CLAUDE.md §6 is stale.
- `CLAUDE.md` §10 describes Windows/PowerShell and port 5432 runs. The real environment is WSL2, PostgreSQL 16, port 5434. Earlier verification was on PostgreSQL 18.x, and this run is the first on PostgreSQL 16, which explains failures #2 and #4.
- `docker-compose.yml` still targets port 5432 (container). That's expected for compose, but it differs from the local cluster.
- The continuation prompt says "not a Git repository" and mentions RLS. Both are contradicted by the evidence above.

## Not verified (and why)
- Named execution of the 20 least-privilege tests: it rotates the cluster-wide role password and re-applies grants, which are state changes reserved for Stage 1.
- Full pytest suite, ruff/mypy/frontend checks: not re-run. The 16:34 report is used as the latest real evidence.
- Whether the token string appears in metrics output in the full-suite order (#1), and the cause of #3 and #5: Stage 2.
- API/worker/frontend runtime and login (Stage 6). Whether the GitHub repository is public.

## Next dependency
Owner decisions on S1 (credential rotation plan) and S2 (users.txt), then Stage 1.
