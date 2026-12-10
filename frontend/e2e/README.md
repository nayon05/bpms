# End-to-end tests (Playwright)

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
| `auth.spec.ts` | anonymous visitors are redirected; a wrong password gives the generic message; sign-in and sign-out really end the session |
| `security.spec.ts` | the API answers 401 with the error envelope to anonymous and garbage tokens; nginx sets the security headers |
| `forced-password-change.spec.ts` | an administrator-created account gets 403 `password_change_required` from the API and is held on the profile page by the UI |
| `help.spec.ts` | Help opens only the signed-in user's own manual (PBS operator and REB report viewer accounts it creates, then deactivates): the API ignores `?role=`, `?file=` and an `X-Role` header, sub-paths are 404, no other manual title appears; Help works collapsed, by keyboard and in the phone drawer; axe (with contrast) on `/help` |
| `a11y.spec.ts` | axe-core (WCAG 2.1 A/AA, **including colour contrast**) on the sign-in page and the signed-in shell |

Not covered here on purpose: account lockout (the in-memory address limiter answers 429 after five failures from one address, which hides the per-account lock; it is proved by
`backend/tests/integration/test_password_change_and_lockout.py`). The six larger business flows listed in `docs/frontend_implementation_plan.md` (F14) still need the demo seed and are not written.
