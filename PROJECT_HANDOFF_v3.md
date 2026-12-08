# PROJECT HANDOFF v3 — Bangladesh Power Monitoring System (BPMS)

Written 2026-11-07 at the end of a very long development chat, from the project snapshot and the user's pasted test output. It **supersedes `PROJECT_HANDOFF_v2.md`** (whose business rules, stack and structure sections are still valid; this file adds what changed and what is now verified). Nothing was modified while writing it except `CLAUDE.md` section 10.

> **Read first**
> 1. The latest snapshot is **`bpms-phase11-router7.zip`** (earlier `...-fix2/3/4`, `-flags-ui`, `-gates`, `-monitoring`, `-zod4`, `-router-prep` zips are superseded). The user must upload it; the assistant's sandbox directory does not survive.
> 2. **Trust only what was run.** The user's phrase "all tests passed" arrived several times *without output*; it is recorded as their word, not as verification. Ask for pasted output before claiming anything.
> 3. The assistant's sandbox has **no network, no PostgreSQL, no React packages, no pytest**. It can run only pure logic (a stand-in test runner, `node:test`, strict `tsc` on the pure core). Everything else is verified by the user on their Windows machine.

## 1. What is verified, and where

User's machine: Windows, PowerShell, Python 3.13.x, PostgreSQL + PostGIS, Node >= 22.18. Last pasted reports:

| Area | Result | Date |
|---|---|---|
| Backend `uv run pytest` (with `TEST_DATABASE_URL`) | **483 passed, 1 skipped**, 0 failed (484 collected); earlier 482 + 2 skipped (Windows-only symlink and file-mode tests) | 2026-11-05 |
| Backend start | `uvicorn app.main:app --reload` reaches "Application startup complete" | 2026-11-05 |
| Migrations 0001-0013 | applied by the integration suite (upgrade/downgrade/upgrade test passes) | 2026-11-05 |
| Frontend `typecheck` | clean | 2026-11-05 |
| Frontend `lint` | 2 jsx-a11y errors in `ReviewDialog.tsx` -> **fixed, not re-run** | 2026-11-05 |
| `test:core` (node:test) | 266 pass at the time (270 now in the snapshot) | 2026-11-05 |
| `test:ui` (Vitest) | **22 files, 171 tests passed** | 2026-11-05 |
| `build`, `check:bundle` | ok; **122.2 kB gzip initial load, budget 250 kB** | 2026-11-05 |
| `check:contract`, `check:docs` | up to date | 2026-11-05 |
| `npm audit` | 16 findings (12 moderate, 2 high, 2 critical); only `zod` and `react-router-dom` ship to users (triage in `docs/security.md`) | 2026-11-05 |

**Written after the last report, therefore unverified:** anomaly-scan monitoring (`STALE_ANOMALY_SCANS`, `last_anomaly_scan_success`, status-page card, 1 integration + 3 Vitest tests), the Windows `permissions_warning` at worker start, `lib/redirect.safeRedirect` (login redirect guard), the **zod 4 stack** and **react-router-dom 7** bumps (package.json only; flags removed), the `ReviewDialog` lint fix, and `CLAUDE.md` section 10.

**Never run by anyone:** `seed_demo` (its SQL), the worker as a real separate process, `create_superuser`, `alembic upgrade head` standalone, ruff, mypy, pip-audit, Playwright (not written), `gen:api` (OpenAPI types vs `src/api/types.ts`), the XGBoost code path, CI itself, `docker compose`.

## 2. What was built since handoff v2 (do not rebuild)

- **Anomaly flags, backend:** pure detector `app/ml/anomaly.py` (SPIKE = robust z-score against the *same hour on the previous 7 days*, past-only; FLAT_RUN >= 24 identical hours; missing hours never filled) and `app/ml/anomaly_scan.py` (rows -> per-feeder, per-measure series; slot label as typed; PBS at that slot; left-censored flat runs skipped; `scan_window`). Table `anomaly_detections` (**migration 0012**: immutable evidence trigger, idempotency unique index, review fields only mutable). Job type `ANOMALY_SCAN` (**migration 0013**; `features/anomalies/scan.py`; hourly scheduler key; settings `ANOMALY_SCAN_INTERVAL_MINUTES` default 360, `ANOMALY_SCAN_LOOKBACK_DAYS` default 3). API `GET /anomalies`, `GET /anomalies/{id}`, `POST /anomalies/{id}/review` (permissions **reused**: `reports:read` to view, `entries:approve` to review; decisions are final, 409 on re-review; audited).
- **Anomaly flags, frontend:** `lib/anomalies.ts`, `features/anomalies/{AnomaliesPage,ReviewDialog}.tsx`, route `/anomalies`, nav "Data flags". Wording is "unusual/repeated", never "error"; slots shown "as entered".
- **CSV import for hourly entries:** `lib/csvParse.ts`, `lib/entryImport.ts` (blank cell = unchanged, duplicates are errors, per-grid feeder codes: ambiguous bare code is an error, `GRID/FEEDER` resolves), `features/data-entry/ImportDialog.tsx`.
- **Fixes found by real runs (all verified green except where noted above):** change reason lost on every revision (set_config after autoflush), entry responses showing `"13"` vs stored `"13.000"`, `MAX_ATTEMPTS` missing the new job type, training rejected because the *requested window* (365 days) was counted against the history, refresh-reuse audit spam, Windows-specific tests, Vitest missing cleanup.
- **Monitoring/notices (unverified):** see section 1.
- **Docs updated:** `docs/{implementation-plan,frontend_implementation_plan (both copies identical),security,deployment,api-guide,ml-pipeline,database-schema,architecture}.md`, `CLAUDE.md`. The frontend plan's progress-log table is the authoritative stage history; `docs/implementation-plan.md` ends with dated reports.

## 3. Decisions made this session (do not change without discussion)

- Anomaly flags are **advisory prompts**: nothing reads them to change, exclude or correct data; scans read statuses SUBMITTED/APPROVED/CORRECTED/LOCKED (DRAFT excluded); feeders are never summed; the hour convention is never interpreted; a FLAT_RUN is stored as first detected; scans skip left-censored runs; review decisions are final.
- Training: missingness is judged **inside** the observed history (first to last usable hour); the requested window may be longer than the history.
- New job types need entries in **every per-type table** (`MAX_ATTEMPTS`, `HANDLERS`, the DB `ck_job_type`, scheduler); `test_anomaly_job_wiring.py` guards three of them.
- Dependency policy: keep CI's `npm audit --omit=dev --audit-level=high`; fix by upgrading (zod 4, react-router 7), do not weaken the gate. Dev-tooling findings (vitest/tinypool, vite/esbuild) wait for a later major bump; do not browse untrusted sites while `npm run dev` runs.
- Windows: model files cannot be made owner-only by chmod; restrict `ARTIFACT_DIR` with ACLs (`icacls`, see `docs/security.md`); the worker logs a notice.
- Still in force from v2: sync SQLAlchemy, server-side authority with 404 across PBS, generated contract as the single source of shared rules, no demand-definition assumptions, intervals NULL, no accuracy claims, gaps as a dash, `.ts` imports in `lib/`, new permission seeds only in NEW migrations, no commits or destructive actions without asking.

## 4. Pitfalls that cost real time (avoid repeating)

1. **SQLAlchemy autoflush:** any statement executed after you modify an ORM object flushes it first. A `set_config(...)` that a trigger reads must run **before** the first mutation. (Guard: `tests/unit/test_entry_reason_order.py`.)
2. `expire_on_commit=False` everywhere, so responses echo Python values; call `db.refresh(obj)` after a write if the response must show stored `NUMERIC` scale.
3. A **rollback expires every object in the session**: capture ids before an expected `Conflict`.
4. **Integration tests are silently SKIPPED without `TEST_DATABASE_URL`** (set it in the same PowerShell session). A skipped run proves nothing.
5. `jsx-a11y/label-has-associated-control`: the label's text must be a direct child (or at most one wrapper deep); text built from expressions inside nested spans is not seen.
6. Vitest has no `globals: true`: `test-setup.ts` registers `afterEach(cleanup)` explicitly. In tests with duplicate selects, scope option queries with `within(select)`; wait for async lookups with `findBy...`; run one file with `npx vitest run path`.
7. Windows: creating symlinks needs a privilege; `chmod` has no effect; temp paths differ; line endings are irrelevant to the code.
8. The static route-security audit (`tests/unit/test_route_security.py`, `scan_routes()`) runs without FastAPI, so it can be run in the sandbox against new routers.
9. pandas 4: use `day_of_week`, not `dayofweek`.
10. `/bin/sh` has no brace expansion or `PIPESTATUS`: use `bash -c`. Shell-quoting inside heredocs silently broke a mutation harness once: **prove a mutation applied** (assert the pattern occurs once) before reading its result.
11. Query-parameter names differ per list (`status` vs `status_filter`); Decimals are JSON **strings**; `formatMw` returns a bare number.
12. Mutation testing is the working method: break a rule, confirm a test fails, restore. A surviving mutant means a missing test or an equivalent mutant (document which).

Throwaway sandbox tools (recreate if the new environment is limited the same way; they are not part of the project): a ~60-line stand-in `pytest` runner (supplies `raises`, `approx`, `parametrize`, `skipif`, `tmp_path`; calls every `test_*` in `backend/tests/unit`), a Python mutation harness (replace one string, run the tests, print the fail count, restore), and a scratch `tsconfig` (strict, `jsx: react-jsx`, `noUnusedLocals`) whose `TS2304/TS2552/TS6133/6192/6196` findings stay meaningful without the packages. **Prefer the real tools whenever they exist.**

## 4b. Open business decisions (defaults implemented, unchanged from v2 section 7)

Official `demand_mw` definition and feeder aggregation (**blocks real forecasting**), hour convention (recorded at target approval), eligible statuses (APPROVED/CORRECTED/LOCKED), approver != submitter (off), REPORT_VIEWER scope (own PBS), PBS Zone changes (blocked once measurements exist), operator-entered demand (allowed, labelled), target OS and supervisor (Windows is in use; Linux/systemd undocumented beyond examples), holiday calendar (none), promotion thresholds (no defaults), map tiles/offline (public OSM via `VITE_MAP_TILE_URL`), PBS/feeder counts, user-admin rules (proposed in `docs/business-rules.md`), **new:** whether anomaly review should have its own permissions instead of reusing `entries:approve`.

## 5. Remaining tasks (prioritised)

**P0 (needs the user's machine; ask for pasted output)**
- [ ] Re-run after the latest changes: `uv run pytest`, then `npm install`, `typecheck`, `lint`, `test`, `build`, `check:bundle`, `npm audit --omit=dev --audit-level=high`. Commit `package-lock.json`. If the zod/router bumps break something, fix from the pasted errors first (rollback strings are in `docs/security.md`).
- [ ] The **bring-up runbook** in `docs/deployment.md`: `seed_demo` (dry run, then real), API + worker as a separate process + `npm run dev`, sign in per role, wait for a scan, check Pipeline status.
- [ ] `ruff check`, `ruff format --check`, `mypy app`, `pip-audit`. Expect first-run noise (E501 is selected; many existing lines exceed 100 columns; import order; test-only `assert`/password-literal rules). Decide the policy (per-file ignores for tests, `extend-immutable-calls` for FastAPI `Depends`) before bulk-reformatting.
- [ ] `OPENAPI_URL=http://localhost:8000/openapi.json npm run gen:api` and diff against `src/api/types.ts`.
**P1**
- [ ] Playwright end-to-end flows (six listed in the frontend plan, F14) against the seeded stack; `vitest-axe` accessibility tests.
- [ ] Run the XGBoost path once (`make_model("xgboost")`).
- [ ] Dev-tooling major bumps (vitest 5, vite 8) once the rest is green.
**P2 (not built)**
- Prediction intervals (must stay NULL until a method is implemented and evaluated), global multi-PBS model, holiday features, retention/partitioning for `power_forecasts`, forced password change at first sign-in, MFA, off-host audit export, httpOnly refresh cookie, `git init`/commit policy.
- Anomaly extras: notifications, threshold tuning on real data, per-permission split.

## 6. Commands

See `CLAUDE.md` section 10: every command is marked VERIFIED (with evidence) or NOT YET RUN.

## 7. Continuation prompt (paste into the new chat after uploading `bpms-phase11-router7.zip` and this file)

```text
I'm continuing a long-running project: the Bangladesh Power Monitoring System (FastAPI + PostgreSQL/PostGIS backend with ML demand forecasting and anomaly flags; React + TypeScript frontend). I'm uploading (1) bpms-phase11-router7.zip, the latest snapshot, and (2) PROJECT_HANDOFF_v3.md.

Please:
1. Read PROJECT_HANDOFF_v3.md completely, then extract the zip and read CLAUDE.md (section 10 marks which commands are verified), docs/security.md, docs/implementation-plan.md and docs/frontend_implementation_plan.md (its progress-log table is the authoritative history).
2. Probe this environment first (node, python, uv, pytest, psql, npm/PyPI reachability) and tell me exactly which verification steps can run here. Then re-verify the pure-logic baseline read-only: frontend `node --test "src/**/*.test.ts"` and strict tsc on tsconfig.lib.json (expect 270 tests), `export_frontend_contract --check`, `gen-docs --check`, and the backend unit tests (real pytest if available; expect about 330 with the stand-in runner). Report real numbers; do not trust the handoff over what you observe.
3. Do NOT rebuild anything listed in section 2 of the handoff. Treat the zod 4 / react-router 7 bumps, the monitoring card and the redirect guard as unverified until I paste output. Never claim a test passed unless it was run and you saw the result.
4. If I paste output from `uv run pytest` (with TEST_DATABASE_URL set), `npm install && npm run typecheck && npm run lint && npm test && npm run build`, or `npm audit --omit=dev --audit-level=high`, fix those failures FIRST. Otherwise ask me for them, or continue with the P0 list in section 5 of the handoff.
5. Respect the decisions in section 3 and the conventions from handoff v2 (sync SQLAlchemy, server-side authority with 404 across PBS, generated contract, no demand-definition assumptions, no accuracy claims, pure node-testable logic with .ts imports, new permission seeds only in NEW migrations, no commits or destructive actions without asking).
6. Work in small verified increments: mutation-test every new rule, update both identical copies of docs/frontend_implementation_plan.md, and end each step by saying what was verified versus only written.

Start by probing the environment and confirming the baseline, then tell me the first task you will do.
```

## Addendum (2026-11-28, Task 0A) - Operational Time and TOU
Against fix21: see `docs/operational-time-tou-*.md`, `docs/development_status.md` and `CLAUDE.md` section 14. Task 0A (specification), Task 1 (pure operational-time engine, `backend/app/shared/operational_time.py`), Task 2 (pure TOU engine, `backend/app/shared/tou.py`) Task 3 (migrations 0021/0022 + ORM) and Task 4 (migration 0023, TOU tables + ORM) exist, the last two WRITTEN BUT NEVER EXECUTED against PostgreSQL (head is 0023); none is wired into entry validation, reports, ML, API or frontend. All of it was verified only with a stand-in test runner, not real pytest. Approved policy, U-1 (partial), U-2, U-3 and the next task (Task 1, pure operational-time engine) are recorded in `CLAUDE.md` section 14.
