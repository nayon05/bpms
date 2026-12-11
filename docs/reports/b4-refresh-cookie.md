# B4: HttpOnly refresh cookie (2026-12-11)

Status: IMPLEMENTED, tested on `bpms_test` (PostgreSQL 16.16, WSL2) and VERIFIED IN REAL CHROMIUM by the assistant
(2026-12-11, see "Browser verification"). Not deployed. No database migration. Nothing committed.

## Approved decisions applied
- Option A, force re-login: tokens now carry the prefix `rt2.`; anything else (every pre-B4 token) is refused before any database
  lookup. No compatibility path. Optional deploy step `scripts/revoke_all_sessions.py` marks the old rows revoked.
- CSRF: custom header `X-BPMS-CSRF: 1` + exact `Origin` match against `CSRF_TRUSTED_ORIGINS`, on the five cookie routes only.
- Cookie `bpms_refresh`: HttpOnly, SameSite=Strict, Path=/api/v1/auth, no Domain, Max-Age = refresh lifetime,
  Secure = `REFRESH_COOKIE_SECURE` (default true; false accepted only for loopback plain-HTTP origins).
- Same-origin development (Vite proxy) and deployment (nginx).

## Design notes
- `app/core/origins.py` normalises origins (lowercase host, default port dropped, IPv6 bracketed; wildcard, path, query,
  userinfo, `null` refused). `app/features/auth/csrf.py` decides `missing_header` / `missing_origin` / `invalid_origin` /
  `untrusted_origin`; `require_csrf` answers 403 `csrf_rejected`.
- `service.login/refresh` return `IssuedTokens(response, refresh_token)` (repr redacts the token); the router alone sets the cookie.
  A refused refresh clears the cookie (Set-Cookie on the 401). Logout always clears it; password change clears it.
- Rotation/reuse detection untouched (`FOR UPDATE` row lock; replay revokes the family). New committed concurrency test: two
  threads refreshing the same token -> exactly one succeeds, the family ends revoked (reuse detected), no live token remains.
- Frontend: `TokenStore` holds the access token only; `bpms.refresh` is deleted from session/local storage at start-up and the
  sign-in page says "Sign-in has been upgraded for security". Cookie requests send the contract's CSRF header and
  `credentials: "same-origin"`; every other request `credentials: "omit"`. `api/authSync.ts`: exclusive Web Lock around refresh
  (15 s acquisition timeout -> treated as unreachable, not signed out), 10 s refresh request timeout, BroadcastChannel events
  `signed-in` / `signed-out` / `session-expired` (type only, validated on receipt). A refused refresh in any tab signs every tab
  out with "Your session has expired"; the route guard sends the person to `/login`, which shows the reason.

## Tests (see the final report for the numbers of the last run)
- `backend/tests/unit/test_refresh_cookie.py`: origins, CSRF decision table, config refusals (insecure cookie with HTTPS or
  non-loopback origins, wildcards, paths), start-up refusal with no origins, token shape, redacted repr, cookie path = router mount,
  static guard: every route reading the cookie runs `require_csrf`.
- `backend/tests/integration/test_refresh_cookie_api.py`: cookie attributes, rotation through the jar, body token ignored, missing /
  malformed / expired / revoked / legacy tokens refused and cookie cleared, legacy row untouched and not audited, logout clearing,
  5 routes x 7 CSRF failures, refused cross-site login leaves no trace, bearer-only endpoints unaffected, committed concurrency,
  the release script.
- Mutation check: removing CSRF from refresh, dropping HttpOnly, accepting legacy tokens, or ignoring the origin allow-list each
  made the suite fail.
- Frontend: `authSync.test.ts` (no overlap across tabs, lock timeout, errors, broadcast), `http.test.ts` (header + credentials,
  no body, timeout, lock timeout not a sign-out, no refresh token kept), `endpoints.test.ts`, `AuthProvider.test.tsx` (no storage
  writes, legacy cleanup, two-tab sign-out, two-tab expiry, redirect with message).

## Configuration, deployment, rollback
See `docs/deployment.md`, "Token storage (B4)", "B4 release checklist" and "Rollback"; `docs/security.md`, "Refresh cookie and CSRF".

## Browser verification (2026-12-11, headless Chromium via Playwright, two pages of one context = two real tabs)
Set-up: API on :8010 against `bpms_test` with `ACCESS_TOKEN_EXPIRE_MINUTES=1`, Vite on :5180 proxying `/api` (same origin),
a temporary SUPER_ADMIN created in `bpms_test` (random password kept in a mode-600 scratch file, never printed, shredded after;
account deactivated and its sessions revoked afterwards). Full e2e suite: **23 passed, 2 skipped** (forced-password needs a
PBS; nginx headers need the compose stack). `refresh_reuse_detected` count unchanged across the final run (no forced sign-outs).

| Spec | Result |
|---|---|
| HttpOnly cookie after sign-in; not in `document.cookie`, nothing in session/local storage; reload keeps the session | passed |
| foreign `Origin` refused (403); trusted origin without cookie 401 | passed |
| two tabs reload together 5 times: every refresh 200, no reuse detection (cross-tab Web Lock) | passed |
| sign-out in tab A signs out tab B with "signed out in another tab" | passed (after the fix below) |
| tab A holds the lock and closes: B proceeds within 5 s | passed |
| tab A holds the lock forever: B gives up after the 15 s lock timeout (~16 s) and shows sign-in | passed |
| A's refresh request hangs: aborted after 10 s, lock freed, B signs in; A recovers | passed |
| session revoked on the server + access token expired: the tab that notices and the other tab both show "Your session has expired" | passed (1.1 min, real expiry) |
| pre-B4 token in sessionStorage + legacy-shaped cookie: removed, 401, cookie cleared, "Sign-in has been upgraded" | passed |

**Bug found and fixed by this run:** under React StrictMode (dev) the provider's unmount/remount closed the BroadcastChannel for
good, so other tabs never heard sign-out. The channel is now opened while subscribed and reopened on remount
(`authSync.ts`); regression test `AuthProvider.test.tsx` (StrictMode, real wiring) fails on the old semantics.

**Residual race observed:** if a tab is closed while its refresh request is already at the server, the server rotates the token
but the new cookie can be lost; the next refresh presents the old token, reuse detection revokes the session, and every tab
must sign in again (fail safe; same trade-off as any lost refresh response). Reproduced with a held request + tab close.
A refresh slower than the 10 s client timeout has the same effect.

**Production nginx (`deploy/nginx/bpms.conf`)** run locally on HTTPS (self-signed) in front of the API with
`CSRF_TRUSTED_ORIGINS=["https://bpms.example.org"]`: the browser Origin reaches the API unchanged (trusted -> 401 without a
cookie; other port, foreign or missing Origin -> 403); HTTP -> 301 HTTPS; the cookie carries `Secure`. The API refused to start
with `REFRESH_COOKIE_SECURE=false` and an HTTPS origin. Separate, pre-existing: the site uses `http2 on;` (nginx >= 1.25.1), which
Ubuntu 24.04's nginx 1.24.0 rejects in `nginx -t` (the check needed that line removed).
