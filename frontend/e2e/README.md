# End-to-end tests (Playwright)

**REP-2 R-7 (2026-12-12, assistant): `reports.spec.ts` 5 passed** (Late entries test added) on 4 of 7 runs; the other 3 failed on a 401 for a freshly issued token (the WSL2 clock fault below). Same method; `bpms_test` emptied and rebuilt afterwards.

**REP-2 R-5 (2026-12-12, assistant): `reports.spec.ts` 4 passed** on 5 runs (same method as HE-1: API on :8010 against `bpms_test`, Vite on :5180, throwaway super administrator; `bpms_test` emptied and rebuilt afterwards). Full suite: every spec passed in full at least once; the failures between were the WSL2 clock fault (the B4 tab test measured a wait of 129,601,703 ms, about 36 hours; others showed "Invalid or expired token" right after a login). On this machine use `wsl --shutdown` before a run that must be clean. The spec enters its values for a day four days back, so that day has ended even if the test machine and the server disagree by a day.

**HE-1 (2026-12-12, assistant): 32 passed, 2 skipped** (adds `hourly-entry.spec.ts`; API on :8010 against `bpms_test`, Vite on :5180, a throwaway super administrator made with `create_superuser`; the expiry tests skip as before). The spec builds its own Zone, two PBS, a Grid and three feeders through the API and assigns the seeded STANDARD-60-BEGINNING v1 schedule from yesterday, so it needs no seed; empty `bpms_test` afterwards.

**GF revision 2 (2026-12-11, assistant): 28 passed, 2 skipped** (BREB test added to `grid-forecast.spec.ts`; `zone-forecast.spec.ts` reads feeder fields; run against a SYNTHETIC fixture seeded into `bpms_test` and removed afterwards). Earlier, **GF (2026-12-11): 27 passed, 2 skipped** (adds `grid-forecast.spec.ts`; same Vite + `bpms_test` method). Earlier, **B4 (2026-12-11, assistant): 23 passed, 2 skipped** against Vite (:5180, `E2E_BASE_URL=http://localhost:5180`) + API on `bpms_test`,
including `b4-cookie.spec.ts` (two real tabs). The expiry test needs the API started with `ACCESS_TOKEN_EXPIRE_MINUTES=1` and
`E2E_ACCESS_TOKEN_MINUTES=1` (it skips otherwise). The API's `CSRF_TRUSTED_ORIGINS` must contain the `E2E_BASE_URL` origin.
Logins commit audit rows: do NOT point e2e at the integration-test database unless you will reset it afterwards (several
integration tests count audit rows database-wide).

**Status: RUN 2026-12-11 by the assistant: 16 passed** (adds `help.spec.ts`) against the same kind of isolated stack; build the images first (`docker compose ... build migrate` then `build web`), because a parallel `up --build` races on the shared `bpms-backend:local` image. Headless Chromium again needed `libasound.so.2`: unpacked from `apt-get download libasound2t64` into a scratch folder and passed with `LD_LIBRARY_PATH` (no root needed). The Help spec needs one PBS for its PBS-operator half.

Earlier status: RUN 2026-12-10 by the assistant (WSL2, Docker 29.9.3, Compose v5.7.0): 14 passed** against an isolated compose stack (`-p bpms-e2e`), the forced-password spec after adding one PBS. Two local clashes needed a scratch override file (not committed): an older empty `bpms_bpms` network already held `172.28.0.0/24`, and the host's port 5432 was taken, so the db port was not published. Headless Chromium also needed `libasound.so.2` (not installed on that WSL image).

These tests drive a real browser against a **running** stack. They do not start servers and only touch data they create (and deactivate afterwards).

```powershell
# 1. the stack (from the project root) and a first administrator
docker compose --profile stack up -d --build
docker compose --profile stack run --rm api python -m scripts.create_superuser you@example.test

# 2. once: install the test tooling and a browser
cd frontend; npm install; npx playwright install chromium

# 3. run (PowerShell). Credentials stay in your shell, never in a file.
$env:E2E_SUPER_EMAIL = "you@example.test"; $env:E2E_SUPER_PASSWORD = "<the password you chose>"
$env:E2E_EXPECT_NGINX_HEADERS = "1"                 # only against the compose stack's nginx
npm run e2e                                          # reports: ../playwright-report
```
`E2E_BASE_URL` defaults to `http://localhost:8080` (the compose stack). For the Vite dev server use `http://localhost:5173` (API proxied to :8000).
Flows that need a super administrator skip themselves when the variables are missing; the forced-password flow also needs at least one PBS (`seed_demo`).

| Spec | What it proves |
|------|----------------|
| `auth.spec.ts` | anonymous visitors are redirected; a wrong password gives the generic message; sign-in and sign-out really end the session ; B4: HttpOnly cookie survives a reload with nothing in storage, a foreign Origin is refused |
| `b4-cookie.spec.ts` | B4 in two real tabs: simultaneous refreshes never trip reuse detection, sign-out and session expiry reach the other tab, a closed or hung tab holding the refresh lock does not block the other, a hanging refresh is abandoned, a pre-B4 token is removed and refused |
| `security.spec.ts` | the API answers 401 with the error envelope to anonymous and garbage tokens; nginx sets the security headers |
| `forced-password-change.spec.ts` | an administrator-created account gets 403 `password_change_required` from the API and is held on the profile page by the UI |
| `help.spec.ts` | Help opens only the signed-in user's own manual (PBS operator and REB report viewer accounts it creates, then deactivates): the API ignores `?role=`, `?file=` and an `X-Role` header, sub-paths are 404, no other manual title appears; Help works collapsed, by keyboard and in the phone drawer; axe (with contrast) on `/help` |
| `zone-forecast.spec.ts` | Zone forecast: the hourly table shows exactly the server's statuses and sums (checked hour by hour against the API, whatever data exists; never creates forecasts), PARTIAL is never called a Zone total, the Daily tab explains why it is unavailable, axe passes; a PBS operator has no menu item, no page and 403 from the API; a REB report viewer without grants sees no Zone and 404 |
| `grid-forecast.spec.ts` | Grid forecast (GF): the hourly table shows exactly the server's statuses and sums of feeder forecasts (checked hour by hour; never creates forecasts), PARTIAL is never called a Grid total, no Daily tab, axe passes; a PBS operator has no menu item, no page and 403; a REB report viewer gets an empty list, 404 and an explanation (GF-8); BREB forecast: the hourly values equal the server's feeder sums, the Zones' values add up to BREB, PARTIAL is never called a BREB total, axe passes; a REB report viewer gets 404 and an explanation, a PBS operator 403 (GF-12) |
| `hourly-entry.spec.ts` | Hourly entry (HE-1) on a network it builds (Zone, two PBS, one Grid, three feeders, standard schedule from yesterday): a PBS operator sees only their PBS and its one Grid, types the four measures of a row and sees demand 215.000, cannot save a late row without a reason, saves (the server derives demand and marks it late) and submits; a REB operator picks the Zone, sees both PBS collapsed with their counts, opens one, enters and submits for it (the server records the REB operator as submitter); Reports, Missing data's Enter link opens the feeder's hours with Needs entry; axe (with contrast) on the page |
| `reports.spec.ts` | Reports (REP-2) on a network it builds (Zone, two PBS, one Grid, three feeders, standard schedule; a REB operator enters and submits, the super administrator approves): Zone and hour filters change the figures, go into the address and survive a reload, the peak column becomes "Highest in selected hours", the full CSV download names its filters and reach, holds only the filtered rows and is audited; Feeder level with Whole period gives one row per feeder; Excel, Time of use and Missing data PDF downloads follow the same filters; a PBS report viewer sees only their own PBS and its feeders, their download says so, and another PBS's place is 404 through the report and the export; Late entries (R-7): every value was written days late, so each PBS shows 100.00 % late with the reason, the CSV holds both PBS and the reason while the audit row holds neither, a PBS report viewer sees only their PBS, a REB report viewer gets no tab even from `tab=late` and 403 from the report and the export, axe on the tab; axe (with contrast) on the filtered page |
| `a11y.spec.ts` | axe-core (WCAG 2.1 A/AA, **including colour contrast**) on the sign-in page and the signed-in shell |

Not covered here on purpose: account lockout (the in-memory address limiter answers 429 after five failures from one address, which hides the per-account lock; it is proved by
`backend/tests/integration/test_password_change_and_lockout.py`). The six larger business flows listed in `docs/frontend_implementation_plan.md` (F14) still need the demo seed and are not written.
