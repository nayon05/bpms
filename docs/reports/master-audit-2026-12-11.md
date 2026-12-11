# BPMS master audit, gap analysis and roadmap (2026-12-11)

Status: AUDIT ONLY. No source code, migration, database, git history or configuration was changed. Every database query below ran
inside `SET TRANSACTION READ ONLY`. No secret value was printed; credential checks report counts and match/no-match only.
Branch `feature/user-manuals` at `7176f4b`, working tree clean before this file was written.

Evidence labels: **VERIFIED** (seen in this session's command output), **CODE** (read in source, not executed),
**DOC** (only a document says so), **UNVERIFIED** (could not be checked; reason given).

---

## 1. Executive status

The codebase is large and broad (backend app ~16.7k lines, 230 modules; 77 unit + 53 integration test files, 468 integration
test functions; frontend ~23k lines; 39 migrations), and its fast checks are green today. It is **not production-ready**, for
reasons that are mostly **not code**:

1. **No real data has ever been used.** Dev `bpms` holds only today's synthetic demo seed. No model, training run or forecast exists.
2. **Dev `bpms` was rebuilt and re-seeded today (2026-12-11).** Several documented "dev database" facts (OFFICIAL target id 3,
   0039 not applied, backfilled rows) describe a database that no longer exists (see §5).
3. **Two approved features are not built:** Zone/Grid forecasting (C6) and the HttpOnly refresh cookie (B4).
4. **The role rollout's later stages (R3-R6) have no written scope anywhere in the repository.**
5. **CI cannot be green as configured:** it runs `ruff check .` (135 findings) and `mypy app` (10 errors), both failing locally
   (VERIFIED locally; the GitHub run status is UNVERIFIED because `gh` is not installed).
6. **Security follow-ups remain open:** a credential file in pushed git history, one plaintext password literal in the
   PostgreSQL log, a world-readable `backend/.env`, an unenforced CSP.

## 2. Verified architecture overview

```
Browser (React 18 + TS strict, TanStack Query, Tailwind)
   │  same origin: Vite proxy /api (dev, frontend/vite.config.ts:8) or nginx /api/ (deploy/nginx/bpms.conf:39)
   ▼
FastAPI app (backend/app/main.py) ── 134 route decorators in backend/app/features/*/router*.py
   │  features/<x>/{router,schemas,service,repository,models,rules}.py; scope from DB (Principal), never from the client
   │  pure domain modules: app/shared/{operational_time,tou,holiday_calendar,versioned_setting,...}.py, app/ml/*
   ▼
PostgreSQL 16.16 + PostGIS 3.7.0 + btree_gist 1.7 (VERIFIED on both databases)
   │  business rules also in the DB: exclusion constraints, triggers (demand derivation 0037, period validation 0036,
   │  holiday revisions 0027, TOU assignment history 0028, affiliation checks 0039), append-only audit_logs/revisions
   ▲
Worker process (backend/workers/main.py): background_jobs with FOR UPDATE SKIP LOCKED; job types FORECAST, TRAIN,
   ANOMALY_SCAN, MAINTENANCE, DRIFT_CHECK; talks to the API only through the database and the artifact directory.
```

- Auth: JWT access token (memory only), refresh token rotated per use with family revocation on reuse
  (`app/features/auth/service.py:refresh`, `_revoke_family`), stored by the SPA in `sessionStorage` (`AuthProvider.tsx:19-31`).
- Authorization: 7 roles x 26 permissions seeded by 0039 (`app/core/permissions.py` `ROLE_PERMISSIONS`; matrix in §7).
- Contract: `backend/scripts/export_frontend_contract.py` → `frontend/src/contract/generated.ts` (CI checks it is current).
- ML: `app/ml/` pure Python (as-of extract, features, seasonal baselines, rolling-origin evaluation, conformal intervals,
  drift, acceptance gate, artifact SHA-256), driven by worker handlers.
- Deployment assets: `deploy/systemd/*` (api, two workers, backup timer), `deploy/nginx/bpms.conf`,
  `deploy/backup/{backup,restore-check}.{sh,ps1}`, `deploy/postgres/app_role_grants.sql`, `docker-compose.yml` (profile `stack`).

## 3. Git state

| Item | Finding | Evidence |
|---|---|---|
| Branch | `feature/user-manuals`, 3 commits ahead of `main` and `origin/main` (left menu, help manuals, top bar/notifications); not pushed as a branch | VERIFIED `git log main..HEAD` |
| Other branches | `feature/leftmenu` (fully contained in HEAD), 10 open dependabot branches on origin (actions v7, recharts 3, react-leaflet 5, jsdom 31, @hookform/resolvers 7, @types/node 26, reportlab 5.1.3) | VERIFIED `git branch -a` |
| "Users role not complete" (`db654de`) | 100 files, +3022/-581: R1 core (migration 0039, organizations feature, seven roles, permission matrix, report-access and delegation changes, generated contract, tests, `docs/reports/r1-rbac-core.md`) plus a first R2 draft. Its own report listed REB_ADMIN user management as NOT implemented | VERIFIED `git show --stat db654de`; DOC r1 §4.1 |
| Completion of that work | `e8c4c6b` "feat(users): R2 REB account administration with owner's role-change rules" implements REB_ADMIN authority, server-set BREB organization, "only SUPER_ADMIN moves accounts between PBS", UI changes and tests | VERIFIED commit message and stat |
| Sensitive history | `backend/users.txt` added in `19b4fa6`, deleted in `447ae44`; `19b4fa6` is reachable from `origin/main`, so it was pushed. Per the earlier audit it contains demo e-mails and a line that appears to be a plaintext password (content NOT re-read here) | VERIFIED `git log --diff-filter=AD`, `git branch -r --contains 19b4fa6`; content DOC |
| Tracked env files | only `.env.example` and `frontend/.env.example` | VERIFIED `git ls-files` |

## 4. Feature reconciliation matrix

Authority order: `docs/decisions.md` > code/migrations > reports > backlog > handoffs. "Docs say" = the most recent non-authoritative status.

| Feature | Approved decision | Docs say | Code status | Test status | Remaining work |
|---|---|---|---|---|---|
| C6a Zone forecast = sum of PBS forecasts | BUILD (decisions.md:54) | not built | **NOT IMPLEMENTED**: permission `forecast:zone_read` seeded (SUPER, REB_*) but used by no route or screen; forecasting routes are PBS-only (`router_forecasts.py:19-47`) | none | spec gaps (§11), API, UI, tests |
| C6b Grid forecasting | BUILD (decisions.md:54) "via feeders, attributed by feeder->grid at measurement time" | not built | **NOT IMPLEMENTED**; `power_forecasts.pbs_id` NOT NULL, no grid key; dataset is per-PBS | none | **BLOCKED BY DECISION**: needs its own model series per Grid; promotion criteria exist only per PBS |
| B4 HttpOnly refresh cookie | BUILD with CSRF review (decisions.md:62) | TODO | **NOT IMPLEMENTED**: no `set_cookie` in backend; token in body + `sessionStorage` | n/a | full feature (§12) |
| R1 seven roles / 0039 | owner approval 2026-12-10 (r1 report) | "0039 NOT applied to dev" | **COMPLETE** in code; **applied to dev `bpms` (0039)** | integration suite reported green 2026-12-10 (DOC) | docs correction |
| R2 REB account admin | owner prompt 2026-12-10 | "R3-R6 not started" | **COMPLETE** (`e8c4c6b`) | DOC: tested on bpms_test | none known |
| R3-R6 | **no scope recorded anywhere** | "not started" | only trace: comment "Field name kept ... until R4" (`auth/schemas.py:37`) | - | **BLOCKED BY DECISION** (purpose UNKNOWN) |
| REB admin moving accounts between PBS | OPEN (r2 report §60) | open | current rule: SUPER_ADMIN only | tested (DOC) | owner decision (§10) |
| DEM-1 derived demand / C10 loss | APPROVED | done | **COMPLETE** (0018, 0037, 0038) | DOC verified 2026-12-10 | none |
| Official demand target | DEM-1d | "id 3 DRAFT on dev" | `scripts/ml_targets.py` exists; **dev has NO official target** (only id 1 DEMO, APPROVED) | - | re-run script (DRAFT), Super Admin approval |
| D-07 holiday coverage | APPROVED | "training fails until declared" | **0 coverage versions, 0 calendar entries on dev** | - | **BLOCKED BY DATA** (official holiday list) |
| ML training/evaluation/promotion | criteria approved (§13 CLAUDE.md) | written | code complete; **0 runs, 0 models, 0 forecasts on dev** | unit/integration on synthetic data | **BLOCKED BY DATA** |
| Operational schedules on dev | U-7: never auto-assigned | - | **0 operational, 0 TOU assignments on dev**: every entry write fails closed (`periods.py:66` 409 `operational_schedule_missing`) | - | owner/admin action in `/admin/schedules` before any write test |
| G1 PDF/Excel export | - | backlog TODO | **COMPLETE in code** (`reports/export.py`, `GET /reports/export`, `exportFile` client) | UNVERIFIED this session | backlog fix |
| G2 overview endpoint | - | backlog TODO | **COMPLETE** (`/forecasting/pbs/{id}/overview`) | DOC | backlog fix |
| G3 ST_DWithin | - | API only | backend only (`app/shared/spatial.py`); no frontend use | DOC | **PARTIAL** (intentionally API-only; no UI requirement found) |
| D4 `anomalies:review` | BUILD | backlog NI | **COMPLETE** (permission + `anomalies/router.py` Reviewer) | DOC | backlog fix |
| B7 sessions UI | - | inventory NI | **COMPLETE** (`SessionsCard.tsx`, `/auth/sessions*`) | Vitest VERIFIED | inventory fix |
| C3 holidays feature | BUILD as D-07 | backlog BLOCKED | **COMPLETE in code** (`app/ml/holidays.py`) | DOC | data |
| Top-bar notifications | (user request today) | - | **PARTIAL by design**: derived from live data, read state per browser; no server store | Vitest VERIFIED; browser NOT verified | browser check |
| E2E business flows | F14: 6 flows | "16 passed" | 6 spec files / 10 `test()` blocks (help.spec loops roles): auth, security headers, forced password change, help, a11y. **None of the six business flows** | DOC 2026-12-11 | write flows 1-6 (§9) |
| Deployment (D-09) | DECIDED Ubuntu 24.04 + systemd | units verify | assets exist | `systemd-analyze verify` only (DOC) | **BLOCKED BY ENVIRONMENT** (no server) |
| Backup/restore | - | NOT YET RUN | scripts exist | never run | needs approval + throwaway target |
| CSP | - | report-only | `frontend/nginx/security-headers.conf:6` `Content-Security-Policy-Report-Only` | never checked in browser | browser check, then enforce |
| Declined items | B3 MFA, B5 hash-chain, B6, B9, C4, C5, C7-4, D1/E1/B8, E2, E4, E5, G4, G5 | some still TODO/BLOCKED in backlog | correctly absent | - | backlog cleanup only |

## 5. Documentation conflicts

| # | Document says | Evidence shows | Severity |
|---|---|---|---|
| 1 | CLAUDE.md §6: "on dev `bpms` `OFFICIAL-demand` is id 3, a DRAFT" | dev has one target, id 1 `DEMO-synthetic-demand`, **APPROVED**; sequence last value 1; no target audit rows | High (misleads ML work) |
| 2 | `r1-rbac-core.md`, `r2-reb-user-admin.md`: 0039 NOT applied to dev, "still 0038" | dev `alembic_version` = **0039** | Medium |
| 3 | CLAUDE.md §14 / reports: dev has 9,851 *backfilled legacy* rows | dev rows were all **created 2026-12-11** by `demo.seed`; audit log starts 2026-12-11 (40 rows) | Medium |
| 4 | CLAUDE.md §6: historical rows keep `loss_mw` NULL | dev: 0 NULL, all 9,851 = 0 (seed data); all `demand_source = ENTERED` (seed inserts ENTERED explicitly, `seed_demo.py:80`) | Low (seed, not history) |
| 5 | CLAUDE.md §10: ruff/mypy "NOT re-run" | 135 ruff findings, 351 files unformatted, 10 mypy errors (VERIFIED today); CI runs both | Medium |
| 6 | CLAUDE.md D-04/D-05 paragraphs name roles `REPORT_VIEWER`, `PBS_OPERATOR` as the only delegable roles | 0039 renamed/split roles (PBS_REPORT_VIEWER, REB_REPORT_VIEWER, ...) | Low |
| 7 | CLAUDE.md §14 Task 5 "WRITTEN, NEVER EXECUTED", Task 7 "PARTIAL" | later paragraphs and reports say verified | Low (internal contradiction) |
| 8 | `backlog.md` statuses (G1, G2, D4, B7, C3, C8, F9, B9...) | built or decided; file's own banner says decisions.md wins | Low |
| 9 | `implementation_inventory.md` (snapshot fix17) | almost entirely superseded | Low: archive it |
| 10 | `docs/security.md:40` "httpOnly-cookie option should be evaluated in Phase 11" | B4 decided BUILD | Low |
| 11 | `BPMS_HANDOFF_v4_CONTINUATION_PROMPT.md` Part 4/6 | most P0-P2 items since done; "not a git repository" false | Low: archive |
| 12 | Duplicate files: root `frontend_implementation_plan.md` and `wsl2-ubuntu-setup-and-testing-manual.md` = `docs/` copies | byte-identical (DOC continuation audit) | Low |
| 13 | CLAUDE.md §10 environment: Windows/PowerShell, port 5432 | actual: WSL2, PostgreSQL 16.16 on port 5434 | Low |

## 6. Security risk report

| ID | Risk | Status now | Evidence | Recommended action | Who |
|---|---|---|---|---|---|
| S2 | `backend/users.txt` (demo e-mails + an apparent plaintext password) in pushed history (`19b4fa6`) | **OPEN** | §3 | Treat that password as compromised: change it wherever used. Decide on history rewrite (BFG/filter-repo + force-push) and GitHub cache purge. Repo visibility **UNVERIFIED** | Owner |
| S1 | Plaintext `PASSWORD '...'` literal in `/var/log/postgresql/postgresql-16-main.log` (group `adm`, which includes this user) | **PARTIAL**: 1 literal remains (earlier audit: 3); it does **not** match the password in current `DATABASE_URL`, so `bpms_app` was probably rotated. Which role it belongs to: **UNVERIFIED** | count + match test only | Identify the role; rotate it if live; truncate/rotate the log (root) | Owner (root) |
| S3 | `DB_PASSWORD` exported in `~/.bashrc` | **RESOLVED**: 0 occurrences; `~/.bpms-env` is mode 600 | VERIFIED | none | - |
| S4 | `.gitignore` does not ignore `var/` (artifact dir) or `*.zip` | **OPEN** | VERIFIED | add both patterns | Small change |
| S5 (new) | `backend/.env` is mode 644 (world-readable): holds `SECRET_KEY`, `METRICS_TOKEN`, DB URL | **OPEN** | `ls -l` VERIFIED | `chmod 600 backend/.env` | Owner/one command |
| S6 | Refresh token in `sessionStorage` (XSS-readable) | OPEN, approved fix B4 | `AuthProvider.tsx:19` | B4 | Feature |
| S7 | CSP shipped as Report-Only | OPEN | `security-headers.conf:6` | verify in browser, then enforce | Feature (after browser access) |
| S8 | Zero-tolerance refresh reuse: two tabs sharing a refresh token (duplicated tab copies `sessionStorage`) kill the whole session family. 2 `auth.refresh_reuse_detected` events on dev today | OPEN; becomes more likely with a shared cookie | `auth/service.py:refresh`; dev audit counts | handle inside B4 (cross-tab single flight) | Feature |
| S9 | Quality gates not enforced: CI's ruff/mypy steps fail | OPEN (GitHub status UNVERIFIED) | `.github/workflows/ci.yml:29-30` | make the gate pass or scope it | Small feature |
| S10 | 10 unmerged dependabot PRs (some majors) | OPEN | `git branch -a` | review one by one | Hygiene |

Good findings: runtime role `bpms_app` cannot read `alembic_version` (least privilege works); passwords sent to PostgreSQL as
SCRAM verifiers (`scripts/db_grants.py`); audit sanitizer redacts token/password/cookie keys (`audit/sanitize.py:7`).

## 7. Role mapping (R1/R2 as implemented; VERIFIED from the generated contract)

| Permission | SUPER | REB_ADMIN | REB_OPER | REB_VIEW | PBS_ADMIN | PBS_OPER | PBS_VIEW |
|---|---|---|---|---|---|---|---|
| users:read / users:manage | x/x | x/x | | | x/x | | |
| entries:read | x | x | x | | x | x | x |
| entries:write / submit | x/x | | | | x/x | x/x | |
| entries:approve / correct / lock | x | x | | | x | | |
| entries:unlock | x | | | | | | |
| reports:read, forecast:read, master_data:read | x | x | x | x | x | x | x |
| forecast:zone_read | x | x | x | x | | | |
| forecast:train / target_manage | x | x | | | | | |
| forecast:promote / target_approve | x | | | | | | |
| anomalies:review | x | x | x | | x | | |
| master_data:manage, report_access:manage | x | x | | | | | |
| audit:read, schedules:*, anomalies:configure, eligibility:configure, admin_delegation:manage | x | | | | | | |

Approved responsibilities beyond this matrix (R3-R6): **UNKNOWN**. Observations for the owner, not proposals:
`REB_REPORT_VIEWER` lacks `entries:read` while every other role reads entries; no REB user exists on dev (0 accounts), so the REB
roles have never been exercised outside tests; `forecast:zone_read` is granted but has no feature behind it (C6).

## 8. Database and migration status (VERIFIED, read-only)

| | dev `bpms` | test `bpms_test` |
|---|---|---|
| Alembic head | **0039** | **0039** |
| Server / extensions | PostgreSQL 16.16, postgis 3.7.0, btree_gist 1.7 | same |
| Master data | 2 zones, 3 PBS, 2 grids, 6 feeders, 7 assignments | empty |
| Entries | 9,851 (2026-10-02 .. 2026-12-10): APPROVED 8,154, LOCKED 1,412, SUBMITTED 143, DRAFT 142; all `ENTERED`; loss 0 | empty |
| Origin | demo seed run 2026-12-11 (`demo.seed` audit row; all `created_at` today) | throwaway |
| Targets | id 1 DEMO-synthetic-demand APPROVED | none |
| Holiday calendar / coverage | 0 / 0 | 0 / 0 |
| Operational / TOU schedule assignments | **0 / 0** (entry writes fail closed) | 0 / 0 |
| Models / training runs / forecasts | 0 / 0 / 0 | 0 |
| Users | SUPER_ADMIN 2, PBS_ADMIN 3, PBS_OPERATOR 3, PBS_REPORT_VIEWER 1, REB_* 0 | none |
| Anomalies / jobs | 4 OPEN; ANOMALY_SCAN, DRIFT_CHECK, MAINTENANCE 1 each SUCCEEDED; a worker reported 2026-12-11 | none |

Runtime grants on dev after the re-seed: **UNVERIFIED** (`db_grants --verify` not run; it is read-only and is a good first step).

## 9. Testing and real-world validation gaps

| Layer | Today | Gap |
|---|---|---|
| Backend unit | 1,430 passed (VERIFIED today) | - |
| Backend integration (PostgreSQL) | 468 test functions; last full run per docs 1,467 passed (2026-12-10) | **not run in this audit** (it migrates `bpms_test`; Phase 1 forbids migrations) |
| Least-privilege module | opt-in, admin login refused at last run | excluded |
| Frontend | typecheck, lint, test:core 421, test:ui 364, build, bundle 158.7 kB (VERIFIED today) | coverage never measured |
| E2E (Playwright) | 6 specs; none of the six business flows | Flows F14: #1 hourly entry grid, #2 submit→approve→correct→lock (unlock super admin only), #3 reports scoped per PBS, #4 target definition + approval, #5 training request→worker→candidate→promotion, #6 forecast dashboard states |
| Real browser here | **BLOCKED BY ENVIRONMENT**: Chromium fails, `libasound.so.2` missing (needs `sudo apt install libasound2t64`) | all visual/responsive checks |
| Real-world | none | real readings, PBS/feeder counts, loss data, holiday list, per-PBS latency (C9), anomaly thresholds (D2), forecast accuracy |

Business rules with thin or no end-to-end evidence: data entry on non-standard period grids (tested via API, never in a browser);
TOU reports with real holidays; REB roles against real accounts; Zone attribution under reassignment (integration tests exist, DOC).

## 10. Decision proposal: may REB_ADMIN move an account between PBS?

Current rule: only SUPER_ADMIN (`users/rules.py`, `e8c4c6b`). Options:

| Option | Effect | Security | Data integrity |
|---|---|---|---|
| A. Keep SUPER_ADMIN only (current) | nothing to build | smallest blast radius; REB_ADMIN already manages every PBS account, so this only removes "move" | none |
| B. Allow REB_ADMIN to move PBS_* accounts (never SUPER/REB, never itself) with a mandatory reason | rules + UI + tests (Small) | a REB_ADMIN can relocate an approver to a PBS they will then approve in: separation-of-duties (D-03) still holds per entry, but the person's scope changes immediately; must revoke the moved user's refresh tokens and D-04 grants (trigger already revokes grants on home-PBS change) | entries are attributed by assignment, not user, so history is unaffected; `entered_by` keeps the person; audit records old/new PBS |

Recommendation: A unless there is an operational need; if B, require reason + session revocation + audit, same as SUPER_ADMIN.

## 11. Dependency graph

```
SEC containment (S2 rotate, S1 log, S5 chmod, S4 gitignore) ─────────────────────────────┐
CI gate green (ruff/mypy scope) ──► every later feature's evidence                        │
B4 HttpOnly cookie ──► E2E auth flows ──► CSP enforce (needs browser)                      │
R3-R6 scope (OWNER) ──► R3..R6 implementation                                               ├─► production readiness
REB move decision (OWNER) ──► (optional) rules change                                        │
Dev env readiness: schedule assignments (admin action) ──► data entry ──► E2E flows #1-#3    │
Official holiday list (DATA) ──► calendar entries ──► D-07 coverage ──┐                     │
scripts/ml_targets.py official (DRAFT) ──► SUPER_ADMIN approval ──────┼─► TRAIN ──► evaluate vs baselines ──► promote (criteria)
Real readings incl. loss (DATA) ──────────────────────────────────────┘          │                    │
                                                                                  └─► forecasts ──► C6a Zone sum (code can precede) ──► dashboards
C6b Grid forecasting ◄── OWNER: model granularity + acceptance criteria per Grid
Server (ENV) ──► systemd/nginx install ──► backup + restore-check ──► go-live
```

## 12. Prioritised roadmap

| # | ID | Feature | Status | Complexity | Owner/data needed | Key acceptance criteria |
|---|---|---|---|---|---|---|
| 0 | SEC-1 | Security containment | NEEDS SECURITY REMEDIATION | S | **Yes** (rotation, root for log, history decision) | users.txt password rotated; S1 literal identified and removed; `.env` 600; `.gitignore` covers `var/`, `*.zip`; documented in a report |
| 1 | B4 | HttpOnly refresh-token cookie | NOT IMPLEMENTED | M-L | small decisions (below) | refresh token never readable by JS; cookie `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`; CSRF check on cookie endpoints; rotation + reuse detection unchanged; multi-tab safe; all auth tests green |
| 2 | QA-1 | CI gate green (lint fixes, stubs, 2 typing errors; formatting policy decided separately) | PARTIALLY COMPLETE | S | formatting policy | `ruff check .` and `mypy app` exit 0 with reviewed, documented ignores |
| 3 | ENV-1 | Dev environment readiness (schedule assignments via `/admin/schedules`, grants verify, re-create official target DRAFT) | BLOCKED BY DECISION (admin actions) | S | Yes | entry write succeeds on dev; `db_grants --verify` clean |
| 4 | RBAC-R3..R6 | Remaining role stages | BLOCKED BY DECISION | ? | **scope document** | - |
| 5 | RBAC-MOVE | REB_ADMIN account move | BLOCKED BY DECISION | S | Yes (§10) | - |
| 6 | C6a | Zone forecast (sum of PBS forecasts) | NOT IMPLEMENTED | M | semantics (§13 Q6) | sum only when every PBS of the Zone has a forecast for that target hour, else marked partial; no summed intervals; scoped by `forecast:zone_read` + data scope; integration tests with synthetic forecasts |
| 7 | C6b | Grid forecasting | BLOCKED BY DECISION | L | Yes | - |
| 8 | ML-1 | Official target approval + D-07 coverage | BLOCKED BY DATA | S (actions) | holiday list, approver | approved versioned official target; coverage declared over a range with entered holidays |
| 9 | ML-2 | Training and evaluation on real data | BLOCKED BY DATA | M | real readings | measured MAE/RMSE/WAPE/bias per PBS and horizon vs seasonal baselines; promotion only if criteria met |
| 10 | E2E-1 | Six business-flow Playwright tests | NOT IMPLEMENTED | L | ENV-1, browser | flows #1-#6 pass against the compose stack |
| 11 | UI-1 | Browser, responsive, a11y validation (incl. notifications, TOU, period grids) | NEEDS REAL-WORLD VALIDATION | M | `libasound2t64` or another machine | screenshots at 360/768/1280, axe clean, keyboard walkthrough |
| 12 | OPS-1 | Server install, CSP enforce, backup + restore-check | BLOCKED BY ENVIRONMENT | M | server + approval | restore-check passes on a throwaway DB; CSP enforced without violations |
| 13 | DOC-1 | Documentation reconciliation (§5) | PARTIALLY COMPLETE | S-M | - | CLAUDE.md, backlog, inventory, security.md consistent with this audit |

Why this deviates from the suggested order: "Safe Migration 0039 rollout" is dropped (0039 is already on dev; only a grants
check remains, folded into ENV-1). The role items stay high but are blocked on scope, so B4, the highest-priority unblocked
security feature, comes first among code work. QA-1 is small and turns CI into real evidence for every later feature, so it
follows B4 (it can also go first if the owner prefers; it changes no behaviour).

## 13. First recommended feature: B4 HttpOnly refresh cookie

Facts it builds on (VERIFIED in code): same-origin in dev (Vite proxy) and deploy (nginx `/api/`), so no cross-site cookies or
CORS credentials are needed; refresh rotation with family revocation (`auth/service.py:refresh`); sessions identify "this
device" by the refresh token (`/auth/sessions/current`, `/auth/sessions/revoke-others`); refresh TTL `refresh_token_expire_days`
(default 7); no DB change needed (`refresh_tokens` table unchanged).

Plan:
1. **Backend** (`features/auth/router.py`, `service.py`, `schemas.py`, `config.py`): login and refresh set
   `bpms_refresh` cookie (`HttpOnly`, `Secure` = setting default true, `SameSite=Strict`, `Path=/api/v1/auth`, `Max-Age` = TTL);
   `TokenResponse` stops returning `refresh_token`; refresh, logout, `sessions/current`, `sessions/revoke-others` read the cookie;
   logout and every refresh failure clear it. CSRF: these cookie-reading endpoints require a custom header
   (`X-BPMS-CSRF: 1`, which a cross-site form cannot send) and an `Origin`/`Referer` check against `CORS_ORIGINS`/same host;
   everything else stays bearer-only (no CSRF surface).
2. **Frontend** (`api/http.ts`, `app/providers/AuthProvider.tsx`, `api/endpoints.ts`): delete the `sessionStorage` token store;
   boot by calling refresh (cookie); single-flight refresh **across tabs** with the Web Locks API (fallback BroadcastChannel)
   so two tabs never present the same rotated token (S8); remove `refreshToken` plumbing from session calls.
3. **Migration of live sessions**: recommended = one forced re-login at deploy (sessions are tab-scoped today, impact small);
   alternative = a time-boxed compat path accepting the body token once and converting it to a cookie (more code, removed later).
4. **Tests**: integration (cookie attributes, refresh/rotation via cookie, reuse detection still kills the family, missing CSRF
   header → 403, foreign Origin → 403, logout clears cookie and revokes, sessions/current via cookie, no token in JSON);
   unit for the CSRF guard; Vitest for the http client (no token storage, cross-tab lock); Playwright `auth.spec.ts`
   extended (reload keeps session, `document.cookie` cannot see it, two tabs stay signed in), runnable once a browser works.
5. **Docs**: `security.md` finding 2 closed, `api-guide.md` auth section, `deployment.md` (HTTPS required for `Secure`;
   nginx passes cookies unchanged), CLAUDE.md §7, backlog B4, a `docs/reports/b4-refresh-cookie.md` report.
6. **Rollback**: revert the release; refresh tokens in the DB stay valid; users re-login once.

Owner decisions for B4: (a) forced re-login vs compat window; (b) `Secure` on plain-HTTP dev (browsers allow `Secure` cookies on
`localhost`; any other HTTP host needs an explicit dev setting); (c) accept the custom-header + Origin CSRF design.

## 14. Decisions and information required from the owner

1. **R3-R6**: what each stage covers (the only trace is "until R4" in `auth/schemas.py:37`).
2. **REB_ADMIN account move** between PBS: option A or B (§10).
3. **S2**: was the password in `users.txt` ever real/in use? Rotate it; rewrite history yes/no; is the GitHub repo private?
4. **S1**: identify/rotate the role behind the remaining log literal; permission to truncate the server log (root).
5. **B4** sub-decisions (§13).
6. **C6a semantics**: a Zone hour when one PBS lacks a forecast (omit vs partial with count); which forecast per PBS (latest
   origin before the target hour, same rule as the PBS view?); intervals not summed (confirm).
7. **C6b**: per-Grid models? acceptance criteria per Grid? Grid attribution when feeders of one Grid serve several PBS.
8. **Formatting policy**: run `ruff format` once on 351 files (pure whitespace churn) or keep the check out of CI.
9. **Data**: official holiday list (source and owner, U-9), real readings with loss, real PBS/feeder lists, a server for D-09.
10. **Environment**: install `libasound2t64` (or provide another machine) so browser verification can run here.
11. **Dev database**: confirm it was intentionally rebuilt on 2026-12-11; whether to assign schedules on it (admin action).
