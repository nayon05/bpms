# Security (Phase 3 state)

## Authentication
- Passwords: Argon2id (argon2-cffi defaults), rehash-on-login when parameters change. Policy: 12-128 chars, not repetitive, must not contain the email name.
- Access token: JWT HS256 (algorithm fixed server-side), 15 min default, claims `sub, iat, exp, jti, iss, typ`. It carries NO roles, permissions or PBS: those are read from the database on every request, so deactivation and role changes take effect immediately.
- Clock-skew leeway: 5 seconds (`CLOCK_SKEW_LEEWAY` in `app/core/security.py`, fixed, owner decision 2026-12-09) on `iat`/`exp`. A wall clock that steps back (NTP, WSL2 resync) otherwise makes a just-issued token "not yet valid"; the cost is that a token stays valid up to 5 s past `exp`.
- Refresh token (B4, 2026-12-11): `rt2.` + random 48-byte value, only its SHA-256 is stored, sent ONLY as the `bpms_refresh` cookie (`HttpOnly; SameSite=Strict; Path=/api/v1/auth`, no Domain, `Secure` unless plain-HTTP loopback development, Max-Age = `REFRESH_TOKEN_EXPIRE_DAYS`) and never in a response body; a token without the `rt2.` prefix (issued before B4) is refused before any database lookup, so every pre-B4 session ended at deployment (force re-login, owner decision Option A). Rotated on every use; presenting a rotated/revoked token revokes the whole family (theft assumption; a client retrying a lost response will be logged out - accepted trade-off). Logout revokes the family and is idempotent. Behaviour change with B4: the session now survives closing the tab or the browser (the cookie lasts `REFRESH_TOKEN_EXPIRE_DAYS`), where `sessionStorage` ended it with the tab; on a shared office PC users must use **Sign out**.
- All login failures return the same message; an Argon2 verification always runs (dummy hash for unknown users) to reduce timing differences. Real cause is audited (`reason`), never shown.

## Authorization
- Permissions (`app/core/permissions.py`, seeded by migration 0007, DB is runtime truth). Role split is a PROPOSAL: SUPER_ADMIN everything; PBS_ADMIN entry workflow up to lock + user admin for own PBS; PBS_OPERATOR write/submit; REPORT_VIEWER read-only. Unlock, training, promotion, audit read, master-data management are SUPER_ADMIN only.
- Scope: SUPER_ADMIN -> ALL; otherwise `users.pbs_id` -> that PBS; non-super without a PBS -> NONE (denied). REPORT_VIEWER: own (home) PBS plus any PBS a Super Admin granted individually (D-04, decided and implemented 2026-12-09; see below).
- `Scope.restrict_pbs_id()` resolves client-supplied PBS filters against server scope; cross-PBS returns 404 (no existence leak). Repositories added in Phase 4+ MUST call it.

## Audit
`audit.service.record()` writes inside the caller's transaction; values sanitized (keys containing password/secret/token/hash/authorization/cookie/credential redacted). Login failures store only `{reason}`, no email or password.

## Configuration exposed to the browser
`GET /meta` returns only the settings named in `app/features/meta/logic.py::PUBLIC_SETTINGS` (an allowlist, never "all settings minus
secrets"), to signed-in users. Unit tests assert that secrets, connection strings, file locations, CORS origins and token lifetimes
cannot appear, and that a newly added setting is not exposed by default. Adding a field there is a security-relevant change: review it.

## Accounts, passwords and sessions (B1)
* New and reset accounts get a **random temporary password** (policy-compliant) returned once in the response and never logged or audited.
  The browser holds it only in the open dialog's state; the mutation is kept out of the query cache (`gcTime: 0`).
* Passwords are Argon2id hashes; `password_hash` is excluded from every audit snapshot and every API response, and write schemas reject unknown
  fields (`extra="forbid"`), so a client cannot smuggle one in.
* Deactivation, admin reset and self-service change revoke **all** refresh tokens of the account. `POST /auth/change-password` checks the
  current password, applies the password policy, and is covered by the same rate limiter as login so a stolen access token cannot be used
  for unlimited guessing.
* **Known gaps:** a temporary password stays valid until changed (no forced change at first sign-in: needs a schema change); no account
  lockout beyond the login rate limiter; no multi-factor authentication.

## Rate limiting
In-memory sliding window, per process (lost on restart, not shared by several API processes). **Only failed attempts count**: 5 per (address, email) and 30 per address per 5 minutes for sign-in and for the current-password check of a password change. Successful sign-ins never use the budget, and a success clears that account's own counter (never the address's). Token refresh has its own, far higher limit (300 per address per window), because many users can legitimately share one address. The client address is the TCP peer unless it is listed in `TRUSTED_PROXIES`, in which case the right-most `X-Forwarded-For` entry that is not itself a trusted proxy is used (`app/core/client_ip.py`). Limitation: guesses against one account from many different addresses are limited per address, not per account (a per-account cap would let anyone lock a person out).

## Known gaps (tracked)
- No user/role admin API yet (first SUPER_ADMIN via `python -m scripts.create_superuser`).
- No account lockout/MFA/password-reset flow.
- ~~Refresh token in the JSON body / sessionStorage~~: done in B4 (HttpOnly cookie, see below).

## Refresh cookie and CSRF (B4, implemented 2026-12-11)
- Only five routes read or set the cookie: `POST /auth/login`, `/auth/refresh`, `/auth/logout`, `/auth/sessions/current`, `/auth/sessions/revoke-others`. Each runs `require_csrf` (`app/features/auth/csrf.py`): the request must carry `X-BPMS-CSRF: 1` AND an `Origin` header that, normalised, is exactly one of `CSRF_TRUSTED_ORIGINS` (no wildcard, no path; `null` and missing Origin are refused). Refusals are 403 `csrf_rejected`, before the cookie or the body is used. SameSite=Strict is a second layer, not the only one. A unit test fails if any route reads the cookie without the guard.
- Every other endpoint authenticates with the `Authorization: Bearer` access token only and ignores cookies, so it is not exposed to CSRF and needs no header. The frontend sends `credentials: "omit"` on them and `"same-origin"` only on the five cookie calls.
- `CSRF_TRUSTED_ORIGINS` empty = the API refuses to start. `REFRESH_COOKIE_SECURE=false` is accepted only when every trusted origin is `http://localhost`, `http://127.0.0.1` or `http://[::1]`; any HTTPS or non-loopback origin with an insecure cookie is a configuration error (there is no environment-mode switch to bypass this).
- Rotation and reuse detection are unchanged (row lock `FOR UPDATE`; a rotated token presented again revokes the family). A refused refresh clears the cookie. Logout and password change clear it with the same attributes.
- Browser tabs share the cookie, so the frontend serialises refreshes across tabs with an exclusive Web Lock (`bpms-auth-refresh`, 15 s acquisition timeout, 10 s request timeout) and mirrors sign-in/sign-out over a BroadcastChannel (`bpms-auth`) that carries only the event type, never a token. Without Web Locks a tab still refreshes single-flight; overlapping refreshes from two tabs can then trigger reuse detection and sign the person out (fail safe).

## Security review (Phase 13, in progress)

Reviewed by reading the code and by adding checks that fail when a protection is removed. **Nothing here has been exercised against a
running system**: the backend integration tests, the migrations and the React app have never been run (stage F0).

### Enforced automatically (backend CI runs these)
`tests/unit/test_route_security.py` reads the source of every router (Python `ast`, no framework) and fails when:
* a route has no authentication and is not on the short, explicit public list (login, refresh, logout, two health probes);
* a state-changing route (POST/PUT/PATCH/DELETE) is guarded by nothing or only by a `:read` permission;
* the "signed in only" routes drift from the known four (`me`, `change-password`, `meta`, workflow `transition`), or the service behind
  `transition` / `change-password` stops checking its own permission / current password;
* a route uses a permission that does not exist or that no role holds;
* a sensitive permission (audit read, training, promotion, target manage/approve, master-data manage, unlock) is granted to anyone but
  the super admin: widening one must be a conscious change that edits the test;
* a route taking a client-supplied `pbs_id`, `zone_id` or `grid_id` never reaches a scope check (`restrict_pbs_id`, `ensure_visible`,
  `scope`), following helpers two levels deep; routes needing only super-admin permissions are exempt (global scope);
* a router module exists but is not registered in `main.py`.
Each rule was proven to fail by committing the mistake it guards against (downgrading a permission, deleting a dependency, removing
scoping from a helper, adding an open route, forgetting to register a router).

Also enforced: startup refuses a secret under 32 characters or one that looks like a placeholder, a CORS wildcard, and a non-psycopg-3
database URL; `/meta` exposes an allowlist only; audit snapshots exclude password hashes; model artifacts are checksum-verified before
they are loaded.

### Limits of that audit
It reads names, not behaviour: it cannot tell that a scope check is *correct*, only that one is reachable. The database-backed
integration tests are what prove behaviour, and they have not run. It does not look at the frontend, at configuration in production, or
at third-party code.

### Open findings
| # | Severity | Finding | Recommendation |
|---|----------|---------|----------------|
| 1 | ~~Medium-High~~ **Fixed in code, needs configuration** | The login limiter used the TCP peer as the client address and counted successful sign-ins, so behind a reverse proxy all users shared one bucket and an ordinary shift change (30 sign-ins in 5 minutes) could lock everyone out; the audit log also recorded the proxy's address | Done: failures-only counting, a separate refresh limit, and a `TRUSTED_PROXIES` setting with a resolver that never believes the header from an untrusted peer (unit-tested with mutations). **You must set `TRUSTED_PROXIES` when deploying behind a proxy**; the integration tests and a real deployment have not exercised it |
| 2 | ~~Medium~~ **Fixed (B4, 2026-12-11)** | The refresh token lived in `sessionStorage`: a script injected through an XSS flaw could read it | The refresh token is an `HttpOnly; SameSite=Strict` cookie scoped to `/api/v1/auth`, with a custom-header + exact-Origin CSRF check; JavaScript never sees it. An XSS flaw can still act as the user while the page is open (strict CSP remains the mitigation) but can no longer steal a long-lived token |
| 3 | ~~Medium~~ **Fixed** | `app_env` defaulted to `development` and was read nowhere | Removed from `Settings` (an old `APP_ENV` line in `.env` is ignored). The demo seed still reads `APP_ENV` from the process environment and refuses anything but an explicit `development`. A unit test fails if application code starts reading `app_env` again |
| 4 | Medium (in progress) | ruff (including the `S` security rules) and mypy were first run on 2026-11-07: ruff 1297 findings (E501 now ignored: 90 left, 63 auto-fixable), mypy 68 -> 18 errors (SQLAlchemy `Select` annotations). `S608` (SQL built from strings) has 6 hits that need review: three seen are safe (constant column names, bound values) | Finish the ruff/mypy pass; review each `S608` site, never silence the rule globally |
| 5 | Low-Medium (partly fixed) | **Written 2026-11-07, not yet run against PostgreSQL:** an administrator-issued temporary password must be changed before anything else works (server-enforced, `403 password_change_required`), and accounts lock with exponential backoff after repeated failures. **Still open:** no multi-factor authentication | MFA for administrators (backlog B3). Lockout trade-off: anyone who knows an email can keep that account locked for at most `LOCKOUT_MAX_SECONDS` at a time by failing on purpose; this is bounded, audited, visible to administrators (Users screen) and cleared by unlock or resetistrators |
| 6 | Low | The audit table is append-only through triggers and permissions, but the database owner or a superuser can bypass both | Export audit rows off-host, or hash-chain them, if the business needs tamper evidence |
| 7 | Low | A model artifact is loaded only after its SHA-256 matches the registry, but anyone able to write both the file and the database row could still plant one (pickle-based formats execute code on load) | Keep the artifact directory writable only by the worker account; prefer native XGBoost formats (already used where possible) |
| 9 | Medium (written, not yet run) | The application connected as the table owner, so a bug or SQL-injection could rewrite history, truncate the audit log or disable the append-only triggers | Dedicated unprivileged role `bpms_app` (`backend/scripts/db_grants.py`, `deploy/postgres/app_role_grants.sql`): audit and revision tables are SELECT/INSERT only, measurements are never deleted, no TRUNCATE/CREATE/ownership. The matrix is tied to the migrations and to every DELETE in the code by unit tests; `--verify` checks a live database; an opt-in integration test proves the refusals by behaviour. The owner/superuser can still bypass it: keep those credentials off the application host |
| 8 | Info (mostly done) | 2026-11-07: `pip-audit` reports no known vulnerabilities; `npm audit --omit=dev --audit-level=high` reports 0 | Commit `package-lock.json` and `uv.lock` (CI refuses to run without the npm lockfile); dev-tooling findings wait for vitest 5 / vite 8 |

Finding 9, update 2026-12-08 (verified on PostgreSQL 16.16): the role script used to expand the plaintext password inside the server
(`format(... PASSWORD %L)`), so when the statement failed PostgreSQL echoed it into the client error and the server log; this happened on the
owner's machine. It now sends only a client-side SCRAM-SHA-256 verifier. Passwords set by the old version that failed must be treated as
exposed: rotate (`--apply --rotate-password`), update every `DATABASE_URL` using `bpms_app`, and remove the old log lines.

Finding 1 was the one most likely to hurt a real deployment; it is now fixed in code but only effective once `TRUSTED_PROXIES` is configured. The most likely remaining problem is that none of this has run against a real stack.



## Refresh-token reuse auditing (changed 2026-11-03)
Presenting an already-rotated refresh token revokes the whole token family and writes one `auth.refresh_reuse_detected` audit row. Replaying tokens of a family that is already fully revoked is still rejected with 401 but is not audited again (it would only add one row per attempt). Rate limiting of the refresh endpoint is unchanged.


## Anomaly flags: permissions (decision, 2026-11-04)
No new permission was created. Reading flags uses `reports:read` (so a REPORT_VIEWER sees their own PBS), reviewing uses `entries:approve` (PBS_ADMIN for their own PBS, SUPER_ADMIN). Splitting it into `anomalies:read` / `anomalies:review` would need a new migration seed, a contract regeneration and a change to the sensitive-permission test; do that only if the business wants a different set of reviewers. Cross-PBS reads and reviews return 404.


## Model artifact permissions on Windows (open item, found 2026-11-04)
`save_model` creates artifact files 0600 and directories 0700. On Linux that makes them owner-only. On Windows `os.chmod` only toggles the read-only flag, so a file reported mode 0666 and inherits the folder's ACL: other local users may be able to read model files. Artifacts are SHA-256 verified before any joblib load, so tampering is detected, but confidentiality of models is not enforced by the application on Windows. Until the code warns about it at startup, restrict `ARTIFACT_DIR` yourself: `icacls "<ARTIFACT_DIR>" /inheritance:r /grant:r "<service account>:(OI)(CI)F"` (and remove inherited groups such as Users), and never place it under a web root or a shared folder. The test that asserts 0600/0700 is skipped on Windows for this reason.


## Frontend dependency audit (reported 2026-11-05, `npm audit` on the user's machine; not independently verified, no network here)
16 findings (12 moderate, 2 high, 2 critical). Only two packages are part of what users download; everything else is development tooling.
| Package | Ships to users? | Severity | Does it apply here? | Fix |
|---|---|---|---|---|
| `zod` 3.x (advisory: < 4.6.6) | yes (7 form files) | high | Memory exhaustion when validating very large constrained collections. Our schemas validate small forms the person types themselves (strings, booleans), no collections, so practical exposure is low. It still fails the CI gate. | zod 4.x, with `@hookform/resolvers` 5 and a recent `react-hook-form` (breaking; our surface is small: `z.string`, `z.object`, `z.infer`, `z.union`, `z.literal`, `superRefine` with `addIssue`) |
| `react-router-dom` 6.x | yes | moderate (2) | Open redirect via a backslash in `Link`/`useNavigate` targets, and a server-side-rendering hydration issue. We use no SSR and only navigate to fixed in-app paths (the login redirect uses the in-app pathname kept in router state), so exposure looks low. | react-router-dom 7.x (breaking; enable the v7 future flags first, the test output already prints them) |
| `vitest`, `@vitest/mocker`, `vite-node`, `tinypool` | no (tests) | critical/moderate | Prototype-pollution gadget in worker options; matters if tests run with attacker-controlled options, which they do not. | vitest 5 (major) |
| `vite`, `esbuild` | no (dev server and build tool) | moderate | **Real for developers:** while `npm run dev` is running, any web page you visit could send requests to the dev server and read the response. The production build is static files and unaffected. | vite 8 (major); until then do not browse untrusted sites while the dev server runs |
| `minimatch` via `typescript-eslint` | no (lint) | moderate | Denial of service in lint tooling only. | `npm audit fix` (non-breaking) |
Recommended order, each step followed by `npm run typecheck && npm run lint && npm test && npm run build`: (1) `npm audit fix`; (2) the zod stack; (3) react-router 7; (4) vite/vitest majors later. Keep `npm audit --omit=dev --audit-level=high` in CI: it will pass once step 2 is done. Commit `package-lock.json` after each step.


## Worker startup notice for model-file permissions (2026-11-05)
On Windows the worker logs a warning at startup if it runs there, naming `ARTIFACT_DIR` and the `icacls` command from the section above. It does not change permissions itself. The function is pure (`ml/artifacts.permissions_warning`) and tested; linux/macOS print nothing.


## Prepared fix for the zod finding (2026-11-06; NOT yet installed or run)
`frontend/package.json` now asks for `zod ^4.6.7`, `@hookform/resolvers ^5.0.0` and `react-hook-form ^7.55.0` (resolvers 5 needs react-hook-form 7.55 or later). Before: `zod ^3.23.8`, `@hookform/resolvers ^3.9.0`, `react-hook-form ^7.53.0`: restore those three lines to roll back. A code review of all uses found nothing version-specific: `z.object/string/boolean/union/literal`, `.trim/.min/.max/.regex`, `.refine(fn, "message")`, `.superRefine` with `ctx.addIssue({code: "custom", ...})`, `z.infer`, `z.RefinementCtx` and `ZodType<F>` (one generic) all exist in zod 4. What to run: `npm install` (writes the new lockfile; commit it), `npm run typecheck`, `npm run lint`, `npm test`, `npm run build`, then `npm audit --omit=dev --audit-level=high`. Expected: the zod finding disappears; the react-router findings (moderate) remain until step 3.


## react-router: staged upgrade and redirect hardening (2026-11-06)
Step 3a (done in code, still on 6.x, **not yet run by the user**): the v7 behaviour is switched on through the future flags the test output had been printing: `createBrowserRouter(routes, { future: { v7_relativeSplatPath: true } })` and `<RouterProvider future={{ v7_startTransition: true }}>` in `app/router/index.tsx` and `main.tsx`, and the same flags in the test helper `test-utils.tsx`. Nothing in the app navigates relatively and the only splat route is the not-found catch-all, so behaviour should not change; the React Router warnings in the test output should disappear. The sign-in page now returns to the previous page only through `lib/redirect.safeRedirect`, which accepts in-app paths only (rejects `//host`, backslashes, control characters, absolute and relative URLs, non-strings). This closes the class of problem behind the open-redirect advisory regardless of the library version.
Step 3b (next, after 3a is green): set `"react-router-dom"` to `^7.18.5` (the version the audit names), run `npm install`, and **delete the three flags above** (v7 turned them into defaults and its types may reject them). In v7 `react-router-dom` still exports `createBrowserRouter`, `RouterProvider`, `Navigate`, `useNavigate`, `useLocation`, `MemoryRouter`, `createMemoryRouter`, so imports stay. Then run the full gate and `npm audit --omit=dev --audit-level=high`. Rollback: restore `^6.28.0` and the three flags.


## Step 3b done in code: react-router-dom 7 (2026-11-06; NOT yet installed or run)
`frontend/package.json`: `react-router-dom` `^6.28.0` -> `^7.18.5`. The three temporary future-flag settings from step 3a were removed (`app/router/index.tsx`, `main.tsx`, `test-utils.tsx`); v7 makes that behaviour the default. Every import in the app (`Link, NavLink, Outlet, Navigate, RouterProvider, createBrowserRouter, createMemoryRouter, MemoryRouter, RouteObject, useLocation, useNavigate, useSearchParams, useBlocker`) is still exported by `react-router-dom` 7. Rollback: restore `^6.28.0` and re-add the flags listed in the step 3a section above.
Run: `npm install` (commit the lockfile), `npm run typecheck`, `npm run lint`, `npm test`, `npm run build`, `npm run check:bundle`, then `npm audit --omit=dev --audit-level=high`. Expected: the zod and react-router findings are gone from the production audit; the remaining findings are dev tooling (vitest/tinypool, vite/esbuild, possibly minimatch) and are not part of the shipped bundle. Where to look if something fails: `usePaging` (functional `setSearchParams`), `EntryGridPage` (`useBlocker`), and the router test helper `test-utils.tsx`.

## Scheduled drift checks (2026-11-25)
No new endpoint and no new permission: results are exposed only inside `GET /forecasting/status` (`forecast:train`, SUPER_ADMIN). The job runs as the worker's database role, which has no DELETE on `model_drift_checks` (and a trigger forbids it). Stored errors are class name plus a short single-line message (<= 300 chars), never a traceback or path. The job is advisory: it cannot change a model's status, promote, train or alter forecasts; a test pins that it writes only to `model_drift_checks`.


## Phase 5 notes (2026-11-27)
- **B7 sessions.** Users see and end only their own sessions; every query is filtered by the authenticated user id and a foreign id answers 404. No token or hash is returned or audited. Revoking ends the refresh token immediately; the short-lived access token lives on until expiry.
- **G1 exports (extended by REP-2 R-4, 2026-12-12).** Every report kind (entity, TOU, completeness, missing data, data quality) can be downloaded as xlsx, pdf or csv; authorization and scope are those of the report service (the export calls the same function as the JSON endpoint), so a file can never contain more than the screen. No separate permission (REP-2-Q3). Spreadsheet text cells are forced to text and CSV text starting with = + - @ tab or CR gets a leading `'` (no formula injection); PDF text is markup-escaped; file names keep only letters, digits and `-` of the codes in them. Row limits CSV 200,000, Excel 20,000, PDF 5,000 (REP-2-Q4) bound memory and time; CSV is streamed. Each download is audited (`reports.export`: kind, format, detail, dates, requested statuses, filters, row count) and committed before the first byte is sent; a refused download writes nothing; values are never audited. The file prints the account's reach ("Data you may read") so a forwarded file says whose view it is. The Late entries report and its download (REP-2 R-7) show operators' late reasons, so `late_report` itself requires `entries:read` on top of the route's `reports:read` (REP-2-Q2); the export reaches the same check, so a REB report viewer gets 403 and no audit row; the reasons are never written to the audit. New dependencies: `openpyxl==3.1.5`, `reportlab==5.0.1` (pulls in `pillow`); both run offline. Run `uv lock` and `pip-audit` after adding them.
- **F8 metrics.** Off unless `METRICS_TOKEN` (32+ characters, not a placeholder) is set; bearer token compared in constant time; a signed-in user's token does not work. Contains no entry values, names or e-mails. Do not expose `/metrics` through the public reverse proxy location; scrape it from the internal network.
- **C8.** `feeder_pbs_assignment_revisions` is append-only (UPDATE, DELETE and TRUNCATE are refused by trigger; the least-privilege role has SELECT, INSERT only).
- **U-8 flat-run threshold (2026-12-09).** New permission `anomalies:configure`, seeded to SUPER_ADMIN only (migration 0029); the
  service also requires the SUPER_ADMIN role for reading and changing, so a custom role given the permission is refused (403,
  integration-tested). Every change is audited (`flat_run_version.create` / `flat_run_version.cancel`) with a mandatory reason;
  changes are future-only and never alter existing flags.
- **D-02 eligibility policy (2026-12-09).** New permission `eligibility:configure`, seeded to SUPER_ADMIN only (migration 0030); the
  service also requires the SUPER_ADMIN role (a custom role holding the permission gets 403, integration-tested). Changes are
  audited (`eligibility_version.create` / `eligibility_version.cancel`) with a mandatory reason and are future-only; reports and
  training runs record the version they used, and training writes a `training.dataset_extracted` audit row with exclusion counts
  (counts only, no entry values).
- **D-09 production host (2026-12-09).** Ubuntu 24.04, systemd units under separate unprivileged accounts with `NoNewPrivileges`,
  `ProtectSystem=strict` and no capabilities. The API account can READ model files (group `bpms-artifacts`, files 0640, set by
  `ARTIFACT_GROUP_READABLE=true`) only to hash them before promotion; only `bpms-worker` can write them, and every load is still
  SHA-256 verified. Runtime settings in `/etc/bpms/bpms.env` (root:bpms-config 0640); the owner login only in a root-only file used
  for migrations and grants. uvicorn runs with `--no-proxy-headers`, so `TRUSTED_PROXIES` is the only proxy trust decision.
- **D-07 holiday coverage (2026-12-09).** Declaring which dates the holiday calendar is complete for needs `schedules:manage`
  AND the SUPER_ADMIN role (the holiday-calendar managers); immutable versions with a reason, audited (`holiday_coverage.change`).
  Stored models are only ever fed one of the two known feature sets (`checked_feature_columns`).
- **D-05 delegated user administration (2026-12-09).** What a PBS admin may do to operator and report-viewer accounts of their own
  PBS is a versioned matrix (migration 0032) changed only by a Super Admin (`admin_delegation:manage`, SUPER_ADMIN only by seed, AND
  the role, checked in the service); changes apply immediately, carry a reason and are audited (`admin_delegation.change`). Admin
  roles can never be delegated (database CHECK, and `rules.may` intersects the matrix with the delegable pairs). The fixed limits
  (own PBS, no PBS moves, nothing on oneself, last super admin) are outside the matrix. The frontend fails closed while the matrix
  is unknown.
- **D-04 report viewer access (2026-12-09).** New permission `report_access:manage`, seeded to SUPER_ADMIN only (migration 0031); the
  service also requires the SUPER_ADMIN role (a custom role holding the permission gets 403, integration-tested). Fail-closed: extra
  PBS exist only on a principal whose only role is REPORT_VIEWER, with a home PBS, holding only the four read permissions;
  `Principal` refuses anything else, so no write can reach a granted PBS. Grants and revocations are audited
  (`report_access.grant` / `report_access.revoke`); automatic revocations are written by database triggers (`revoked_by` NULL) and
  counted in the `user.update` audit row. Grants are never deleted (history). Scope is re-read from the database on every request, so
  a revocation takes effect on the next request without waiting for token expiry.
