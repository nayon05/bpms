# Frontend Implementation Plan — Bangladesh Power Monitoring System

Status: written 2026-10-15, **refreshed 2026-10-17** from an inspection of the repository as it stands (backend Phases 1–10 complete; frontend stages F1–F3 written, F0 and F4–F14 outstanding).
Companion documents: `CLAUDE.md`, `docs/implementation-plan.md`, `docs/api-guide.md`, `docs/business-rules.md`, `docs/security.md`.

> **Currency note (2026-11-07):** sections 1.1-1.3 below are the 2026-10-17 snapshot and are kept for history. Since then every route in section 3 was built (including users, audit, map, anomaly flags and CSV import) and B1-B4 were done. For the current state read the **progress log table at the end of this file**; for what remains read `docs/backlog.md`. Verified on the user's machine on 2026-11-07: typecheck, lint, 174 component tests, build (144.3 kB gzip initial load) and the production `npm audit`.

How to use this plan: work through the stages **in order**. Every stage ends with a **verification gate** (commands + what to paste back to me). Do not start a stage until the previous gate is green. Statuses are `DONE-VERIFIED` (type-checked and tested), `WRITTEN-UNVERIFIED` (exists but has never been compiled or rendered), `TODO`, or `BLOCKED` (needs a backend change first).

---

## 1. Where the frontend stands today

### 1.1 Inventory (measured, not estimated)

| Area | Files | Status | Evidence |
|------|-------|--------|----------|
| Backend→frontend contract (`src/contract/generated.ts`) | 1 (generated: 18 permissions, 9 workflow transitions, vocabularies, request limits) | DONE-VERIFIED | produced by `backend/scripts/export_frontend_contract.py`; `--check` mode exists for CI |
| Pure logic core (`src/lib/*`) | permissions, dates, format, query, series, entryValidation, workflow, promotion, targetSpec, paging, apiErrors, tabs, geo, assignments | DONE-VERIFIED | `tsc` strict clean; node:test suite |
| API layer (`src/api/*`) | http client, typed endpoints, types, pagination helper | DONE-VERIFIED | strict `tsc`; 11 http tests (incl. mutation-tested single-flight refresh, no logout on network failure, no token on login) |
| Core tests | 17 files, **75 tests, all passing** | DONE-VERIFIED | `node --test "src/**/*.test.ts"` |
| Tooling config (`package.json`, `tsconfig*.json`, `vite.config.ts`, `tailwind.config.ts`, `eslint.config.js`, `index.html`) | 8 | WRITTEN-UNVERIFIED | dependency versions are caret ranges; **no lockfile, `npm install` has never run** |
| UI primitives (Button, Input/Select/Textarea, Card, Badge, Dialog, ConfirmDialog, Tabs) | 7 | WRITTEN-UNVERIFIED | never compiled by `tsc -p tsconfig.json`, never rendered |
| Feedback + form + table components (Alert, QueryState, ErrorBoundary, NotFound/Placeholder, Toast, Field, FormDialog, DateRangeFields, EnumSelect, DataTable + `col`, PaginationBar) and hooks (`useApi`, `usePbs`, `useLookups`, `usePaging`, `useApiMutation`) | 15 | WRITTEN-UNVERIFIED | |
| Providers, auth, guards, layout | AuthProvider, Providers, Guards, AppLayout, `useApi`, `usePbs` | WRITTEN-UNVERIFIED | |
| Pages | LoginPage, ProfilePage, ForecastDashboardPage (+ ForecastChart, AccuracyPanel), master data: Zones, Feeders, Grids, PBS (generic `CrudPage`), Assignments (+ reassignment preview) | WRITTEN-UNVERIFIED | the dashboard is the largest screen |
| **App entry** (`src/main.tsx`) and **route table** (`src/app/router/index.tsx`) | 2 | WRITTEN-UNVERIFIED | lazy routes; screens not yet built show a visible placeholder |
| Remaining pages (see §3) | 0 | TODO | entry grid, entry review, reports, models, training, targets, status, map; users/audit blocked on the backend |
| Component tests (Vitest + Testing Library) | 6 files | WRITTEN-UNVERIFIED | PaginationBar, ConfirmDialog, QueryState, LoginPage, AppLayout/guards, ZonesPage; `src/test-utils.tsx` + dialog polyfill in `src/test-setup.ts` |
| E2E, accessibility automation, CI job | 0 | TODO | |

Environment limitation that produced this state: the authoring sandbox has Node and the TypeScript compiler but **no npm registry access**, so React, Vite, Tailwind, Recharts, TanStack, Zod and React Hook Form were never installed. Everything that does not import them is verified; everything that does is not. The first job (Stage F0) is to convert "written" into "verified" on a machine with network access.

### 1.2 What the backend already offers (the frontend must not invent anything beyond this)

All paths are under `/api/v1`. 54 route handlers exist. Coverage by screen:

| Screen | Endpoints (all exist) | Notes |
|--------|----------------------|-------|
| Login / profile | `POST /auth/login`, `/auth/refresh`, `/auth/logout`, `GET /auth/me` | login is rate-limited (429 + `Retry-After`); refresh tokens rotate |
| Zones / PBS / Grids / Feeders | `GET/POST/PATCH/DELETE` on `/zones`, `/pbs`, `/grids`, `/feeders` | PBS/Grid carry `latitude`, `longitude` and GeoJSON polygons |
| Assignments | `/network-assignments` (CRUD), `POST /network-assignments/reassign` | list filters `feeder_id`, `pbs_id`, `as_of` |
| Hourly entry | `GET/POST /entries`, `PUT /entries/bulk`, `PATCH /entries/{id}`, `POST /entries/{id}/transitions`, `GET /entries/{id}/revisions` | optimistic locking via `version`; per-item results from bulk |
| Reports | `/reports/{pbs,grids,zones}`, `/reports/completeness`, `/reports/missing-data`, `/reports/data-quality` | hourly ≤ 31 days, others ≤ 366; `status` repeated |
| Targets | `/forecasting/target-definitions` (+ `approve`, `retire`), `GET /forecasting/data-quality` | draft targets usable for exploration, labelled experimental |
| Forecast | `GET /forecasting/pbs/{id}`, `/actuals`, `/accuracy` | `availability` is `OK`/`NO_ACTIVE_MODEL`/`NO_FORECAST_YET` |
| Models / training | `/forecasting/models[...]`, `promote`/`rollback`/`reject`, `/forecasting/training-runs` (POST → 202) | promotion body: all five criteria required |
| Ops | `GET /forecasting/status` | restricted to `forecast:train` |
| Map | reuse `/pbs` and `/grids` lists (lat/lon + GeoJSON) | no dedicated spatial endpoint exists |
| **User & role administration** | **none** | `backend/app/features/users` has a repository only → **BLOCKED (B1)** |
| **Audit log viewer** | **none** | `backend/app/features/audit` has a service only → **BLOCKED (B2)** |

### 1.3 Gaps that cannot be solved in the frontend

| ID | Gap | Why it matters | Proposed backend work | Blocks |
|----|-----|----------------|----------------------|--------|
| B1 | No users/roles API (**now written, SQL unverified**) | master prompt §10/§11 require user & role administration | `GET/POST/PATCH /users`, deactivate, assign role + PBS, admin password reset; all audited; `users:read/manage` permissions already exist | F13 |
| B2 | No audit-log read API (**now written, SQL unverified**) | master prompt §11 lists an `audit` frontend feature | `GET /audit-logs` with filters (entity, actor, action, date range), paginated, `audit:read` (SUPER_ADMIN) | F13 |
| B3 | No runtime config endpoint (**now written, see log**) | the entry grid needs `allow_demand_entry`, `bulk_entry_max_items`, `workflow_require_distinct_approver`, business timezone, `forecast_stale_after_minutes` — today these are server-only settings | `GET /meta` returning non-secret policy flags | F4, F5 (can start with safe assumptions) |
| B4 | No demo/dev seed (**now written; its SQL is unverified**: `backend/scripts/seed_demo.py`, `docs/demo-data.md`) | the frontend cannot be developed or demoed without data, and real data is not available | `backend/scripts/seed_demo.py`: clearly labelled **synthetic** zones/PBS/grids/feeders/assignments, ~70 days of entries, a *demo* approved target, and (optionally) a trained+promoted model; refuses to run unless `APP_ENV=development` | F0 onward (strongly recommended) |
| B5 | Optional: dashboard summary endpoint | one call instead of five for the landing page | `GET /forecasting/overview` | none (optimization) |

---

## 2. Principles that apply to every stage

1. **The server is the authority.** Menus, buttons and route guards use permissions for *convenience only*; every action must still handle a 401/403/404/409/422 from the server gracefully. Cross-PBS access returns 404 — show "not found", never "forbidden", so existence is not implied.
2. **One source of truth for rules.** Permissions, workflow transitions, vocabularies and limits come from `src/contract/generated.ts`. After any backend change to those, run `npm run gen:contract`; CI runs `npm run check:contract` and fails on drift. Response/request types are verified against `/openapi.json` (Stage F0).
3. **No hard-coded production values.** Every number shown comes from an API response. Constants allowed: UI layout, labels, the business timezone default.
4. **Every data view has five states:** loading, empty, error (with request id), unauthorized, and stale-data (refresh failed → keep showing last data with a warning). `QueryState` implements all five; use it for every query.
5. **Honesty in the UI.** Never show a missing value as `0`; gaps render as "—". Experimental/unapproved targets are labelled. Forecast screens always show: intervals only when the server sends a published pair (otherwise "not available"), data-quality status, freshness. No wording that claims accuracy beyond measured numbers with sample sizes.
6. **Security:** access token in memory only; refresh token in `sessionStorage` (documented trade-off; revisit httpOnly cookie when deploying behind one origin); no `dangerouslySetInnerHTML`; no tokens in logs/URLs; clear the query cache on logout and on auth loss; strict CSP at the reverse proxy (see F14).
7. **Accessibility (WCAG 2.1 AA target):** label every control, `aria-invalid`/`aria-describedby` on errors, status conveyed by text not colour alone, native `<dialog>` for modals, keyboard operability (including the entry grid), visible focus, charts always paired with a data table.
8. **Responsive:** usable at 360 px (single column, horizontally scrollable tables), 768 px, and ≥1280 px.
9. **Time:** all timestamps are rendered in `Asia/Dhaka` using `lib/format`; dates sent to the API are `YYYY-MM-DD` business dates; instants are ISO strings with offset.
10. **Small, verified increments.** Put every new rule that can be pure into `src/lib` with a node test first; keep components thin.

### Test strategy (four layers)

| Layer | Tool | Scope | Runs where |
|-------|------|-------|-----------|
| L1 core | `node:test` + strict `tsc` (`npm run test:core`, `typecheck:core`) | all pure logic, API client, endpoints | anywhere, no install beyond Node |
| L2 components | Vitest + Testing Library + `vitest-axe` (`npm run test:ui`) | pages with a fake `Api` injected through context; states, permissions, forms, a11y | after `npm install` |
| L3 contract | `openapi-typescript` types + `tsc` | request/response shape drift against the live backend | with the backend running |
| L4 end-to-end | Playwright against `docker compose` (db + api + worker + built frontend) seeded by B4 | the 6 business flows in F14 | developer machine / CI |

---

## 3. Target structure and screen inventory

```
frontend/src/
  main.tsx                         (F1)
  app/{config,providers,router}/   router/index.tsx (F1)
  components/
    ui/        Button Input Card Badge Dialog  + Toast, ConfirmDialog, Tabs, Pagination (F2)
    layout/    AppLayout
    feedback/  Alert QueryState + ErrorBoundary, NotFound (F1)
    forms/     Field + DateRangeFields, EnumSelect, FormDialog (F2)
    tables/    DataTable + PaginationBar (F2)
  features/
    auth/            LoginPage ProfilePage                         done (unverified)
    master-data/     ZonesPage PbsPage GridsPage FeedersPage AssignmentsPage (F3)
    data-entry/      EntryGridPage EntryReviewPage RevisionsDialog (F4, F5)
    reports/         ReportsPage (+ tabs)                          (F6)
    forecasting/     ForecastDashboardPage*, ModelsPage, TrainingRunsPage, TargetsPage, StatusPage (F7–F10)
    map/             MapPage                                       (F12)
    users/ audit/    BLOCKED (B1/B2)                               (F13)
  hooks/  lib/  api/  contract/                                    done-verified
```

| # | Route | Screen | Needs permission (any of) | Stage |
|---|-------|--------|--------------------------|-------|
| 1 | `/login` | Login | — | done* |
| 2 | `/profile` | Profile & scope | authenticated | done* |
| 3 | `/forecast` | Forecast dashboard | `forecast:read` | done* → F11 hardening |
| 4 | `/forecasting/models` | Models, evaluation history, promote/rollback/reject | `forecast:read` (+`forecast:promote` for actions) | F7 |
| 5 | `/forecasting/training` | Training runs + request form | `forecast:read` (+`forecast:train`) | F8 |
| 6 | `/forecasting/targets` | Target definitions, approval, data-quality explorer | `forecast:read` (+`target_manage`/`target_approve`) | F9 |
| 7 | `/forecasting/status` | Pipeline status | `forecast:train` | F10 |
| 8 | `/entries/enter` | Hourly entry grid | `entries:write` | F4 |
| 9 | `/entries/review` | Entry review & workflow | `entries:read` | F5 |
| 10 | `/reports` | PBS/Grid/Zone, completeness, missing data, data quality | `reports:read` | F6 |
| 11–15 | `/admin/{zones,pbs,grids,feeders,assignments}` | Master data | `master_data:read` (+`manage`) | F3 |
| 16 | `/map` | PBS/Grid map | `master_data:read` | F12 |
| 17–18 | `/admin/users`, `/admin/audit` | Users, audit | `users:*`, `audit:read` | F13 (blocked) |

\* written but unverified.

---

## 4. Step-by-step plan

Sizes: **S** ≤ half a day, **M** 1–2 days, **L** 3–5 days (one developer; excludes waiting for feedback). Total: roughly 4–6 weeks for one developer, less with the parallel tracks in §6.

### Stage F0 — Bring-up and verification of what exists (S, do first)

**Goal:** turn WRITTEN-UNVERIFIED into VERIFIED before building more on top.

Tasks
1. On a machine with network access: `cd frontend && npm install` (creates `package-lock.json`; commit it). If a caret range resolves to an incompatible major, pin the working versions and note them in `frontend/README.md`.
2. `npm run typecheck:core && npm run test:core` — must still be 75/75.
3. `npm run typecheck` — **expect a first-run error list** in the React files (never compiled). Fix them; common suspects: Recharts `Tooltip`/`formatter` generics, `ColumnDef` typing in `DataTable`, `import.meta.env` typing, RHF + `zodResolver` generics, `Select` value types.
4. `npm run lint` — fix; add `eslint-plugin-jsx-a11y` to the config.
5. Start the backend (`docker compose up -d db`, `uv run alembic upgrade head`, `uv run uvicorn …`, create a super-admin with `python -m scripts.create_superuser`). Set `CORS_ORIGINS=["http://localhost:5173"]` in `backend/.env`.
6. **Contract check:** `OPENAPI_URL=http://localhost:8000/openapi.json npm run gen:api` → `src/api/schema.d.ts`; diff against `src/api/types.ts`. Known thing to confirm: **Decimal fields** (`predicted_mw`, `*_mw`, `elevation_m`) — `types.ts` assumes JSON **strings**; if OpenAPI says number, change types and `formatMw` call sites. Also confirm query-parameter names: `status` (entries, targets), `status_filter` (models, training-runs), `date_from`/`date_to`, `pbs_id`.
7. **Recommended (B4):** write `backend/scripts/seed_demo.py` so every later stage can be exercised against realistic *synthetic* data.

Verification gate (paste back): output of `npm run typecheck`, `npm run lint`, `npm run test:core`, plus the `gen:api` diff summary.
Done when: typecheck and lint are clean, core tests 75/75, `check:contract` passes, the contract diff is resolved.

### Stage F1 — App shell that boots (S)

**Status (2026-10-17): WRITTEN-UNVERIFIED.** `main.tsx`, route table, `ErrorBoundary`, `NotFound`/`PlaceholderPage`, `test-utils`, README and the first component tests exist; the gate below still has to be run.

Files: `src/main.tsx`, `src/app/router/index.tsx`, `src/components/feedback/{ErrorBoundary,NotFound}.tsx`, `src/test-utils.tsx` (providers with an injectable fake `Api`), `frontend/README.md`.

Tasks
1. `main.tsx`: `StrictMode` → `Providers` → `RouterProvider`.
2. Route table: `/login` public; everything else under `RequireAuth` → `AppLayout`; each page wrapped in `Guarded`; index route redirects to `homePath(user)`; `*` → NotFound. Use lazy routes (`React.lazy`) for Recharts/Leaflet-heavy pages.
3. `ErrorBoundary` around the layout outlet (render a recoverable message + request-id-free generic text; log to console only).
4. Dev server proxy (`/api` → backend) as an alternative to CORS; document both.
5. `test-utils.tsx`: `renderWithProviders(ui, { user, api })` so L2 tests never touch the network.
6. First L2 tests: login happy path/validation/server error; `RequireAuth` redirect; nav items by role; `Guarded` denial; auth-loss logout.

Gate: `npm run dev` shows login → profile → dashboard shell; `npm run test:ui` green; manual: sign in as each role (create four users via SQL/script) and confirm menus differ.
Done when: the app boots, session survives a reload (refresh token), logout clears the cache, 401 mid-session returns to `/login`.

### Stage F2 — Shared building blocks (M)

**Status (2026-10-17): pure parts DONE-VERIFIED (`paging`, `apiErrors`, `tabs`, `prettyEnum`); components WRITTEN-UNVERIFIED** (PaginationBar, usePaging, ConfirmDialog, FormDialog, useApiMutation, Toast, DateRangeFields, EnumSelect, Tabs). Not yet built from this list: `useDebouncedValue`.

Build once, reuse in F3–F10.

| Component / hook | Purpose | Pure part (test first) |
|------------------|---------|------------------------|
| `PaginationBar` + `usePagedQuery` | `limit/offset` state in the URL query string, total display | `lib/paging.ts`: page ↔ offset math |
| `FormDialog` | RHF + Zod form in `<Dialog>`, submit/cancel, pending state | — |
| `ConfirmDialog` | destructive confirmations with optional reason field | — |
| `useApiMutation` | wraps `useMutation`; maps `ApiError.details` (422) onto RHF field errors; maps 409 to a form-level message; invalidates keys | `lib/apiErrors.ts`: `fieldErrorsFromDetails(details)` |
| `Toast` provider | non-blocking success/failure messages (`aria-live="polite"`) | — |
| `DateRangeFields` | two date inputs + `checkRange` with limits from `LIMITS` | exists (`dates.ts`) |
| `EnumSelect` | selects fed from contract vocabularies | — |
| `Tabs` | accessible tablist (roving tabindex) | — |
| `useDebouncedValue` | for filters | — |

Tests: L1 for `paging` and `apiErrors`; L2 for FormDialog (validation, server 422 mapping, double-submit prevention), ConfirmDialog, PaginationBar keyboard use.
Done when: each component has a test, and axe finds no violations in their stories/tests.

### Stage F3 — Master-data administration (L)

**Status (2026-10-17): pure parts DONE-VERIFIED (`lib/geo.ts`, `lib/assignments.ts` with the backend planner's test cases ported); screens WRITTEN-UNVERIFIED** (Zones, Feeders, Grids, PBS via a generic `CrudPage`; Assignments with create, correct-dates, reassign + preview, delete). Component tests cover the CRUD pattern (read-only vs manager, empty state, validation, 409 and 422 mapping, delete confirmation); per-screen PBS-scope tests and the E2E run are still to do.

Screens: Zones (reference implementation), PBS, Grids, Feeders, Assignments.

Tasks
1. **Zones page** (pattern for the rest): paginated `DataTable`, create/edit `FormDialog` (Zod: code ≤ 32, name ≤ 200), delete with `ConfirmDialog`; "Add/Edit/Delete" visible only with `master_data:manage`; read-only users see a table only.
2. **PBS page:** fields incl. address block, contact, `latitude`/`longitude` (**both or neither**, ranges −90..90/−180..180), optional GeoJSON service area (textarea with JSON validation + Polygon/MultiPolygon check; backend rejects invalid geometry with 409 `…not a valid geometry` — surface it). Zone selector (from `/zones`). Show the rule: a PBS's Zone cannot change once it has measurements (map the 409 message).
3. **Grids page:** same pattern; `elevation_m` decimal; label `site_boundary` as "Site boundary (not a service area)".
4. **Feeders page:** grid selector; `grid_id` is immutable after creation (disable in edit mode).
5. **Assignments page:** list with filters (`feeder`, `pbs`, `as_of`), inclusive-date help text; create form; **Reassign dialog** (feeder, new PBS, effective-from, optional effective-to, reason ≥ 3 chars) with a client-side *preview* of what will happen (old assignment ends the day before; uses a pure `previewReassignment()` mirroring `planning.py` and tested in L1); map 409 messages (same PBS, overlap, would orphan measurements) to readable text.
6. Pure helpers (L1): `lib/geo.ts` (`validateLatLon`, `validateGeoJsonPolygon`), `lib/assignments.ts` (`previewReassignment`, inclusive-range overlap).
7. Delete-protection UX: a 409 from delete shows "still in use" with the server message.

API: `/zones`, `/pbs`, `/grids`, `/feeders`, `/network-assignments`, `…/reassign`.
Tests: L1 for geo + assignments helpers; L2 per page: read-only vs manager rendering, create success, 422/409 handling, delete confirmation; PBS-scoped user sees only own PBS/zone (fake API returns scoped data).
Done when: all five screens work against the seeded backend for a SUPER_ADMIN, and render read-only for a PBS_OPERATOR.

### Stage F4 — Hourly entry grid (L) — the most-used operational screen

**Status (2026-10-17): pure model DONE-VERIFIED (`lib/entryGrid.ts`: edit overlay, spreadsheet paste, keyboard navigation, chunked saves with merged results, submission planning; `sameMw` numeric comparison); page WRITTEN-UNVERIFIED** (`EntryGridPage`, `EntryGridTable`, `SaveSummaryPanel`, route wired; 6 Vitest tests written, using a data router because the page uses `useBlocker`). Differences from the design below: unsaved edits are an overlay (so a refetch never discards typing), rejected cells keep their edits after a save, and PBS/date changes ask before discarding. Still open: `/meta` (B3) for the demand-entry flag and bulk limit (currently 200), E2E flow #1, and a manual keyboard/screen-reader pass.

Route `/entries/enter`. Design (already supported by `lib/entryValidation.ts`):
1. Header: **PBS selector** (scoped), **date** (default today in Asia/Dhaka; future dates disabled with message), **measure selector** (received / local generation / load-shedding / demand — demand carries a visible note "operator-entered, not official demand").
2. Data load: assignments with `as_of=date&pbs_id=…` → feeders (join with `/feeders`); existing entries via `fetchAllPages(entries.list({pbs_id,date_from:date,date_to:date}))`. If `truncated` is true show a blocking warning.
3. Grid: rows = feeders, columns = hours 00–23. Cell states: editable (no entry or DRAFT), read-only with status badge (SUBMITTED/APPROVED/CORRECTED/LOCKED), invalid (red + message, `aria-invalid`), changed (dirty marker). Keyboard: arrow keys/Tab/Enter move between cells; paste a column of values; `Esc` reverts a cell.
4. **Save drafts:** `buildBulkItems(date, edited, original, {allowDemand})` → `PUT /entries/bulk` (max 200 items per request → chunk at 200 using a pure `chunk()` helper). Show the per-item result table: created / updated / unchanged / **rejected with reason** (non-DRAFT rows are never overwritten by the server).
5. **Submit day:** for DRAFT cells with ≥ 1 value call the `SUBMIT` transition per entry (using each entry's current `version`; refetch first); show a summary; 409 on a stale version → reload and highlight.
6. Unsaved-changes guard (`beforeunload` + router blocker).
7. `B3` dependency: until `/meta` exists, treat demand entry as available and rely on the server's 422/rejection; do not hide it silently.

Pure additions (L1): `chunk`, `gridKey`, `applyPaste` (column paste), `summarizeBulkResults`.
Tests: L1 as above; L2: renders read-only cells for non-DRAFT, blocks future dates, shows per-cell errors, sends only changed fields, displays rejected items, unsaved-changes guard; E2E flow #1.
Done when: an operator can enter a full day for 10 feeders by keyboard, save, see rejected rows, and submit; no data is lost on a failed request.

### Stage F5 — Entry review & workflow (M)

**Status (2026-10-19): pure logic DONE-VERIFIED (`lib/entryReview.ts`: transition-request builder mirroring the backend's reason/value rules, bulk planning, bulk options by permission, error wording, revision timeline); screens WRITTEN-UNVERIFIED** (`EntryReviewPage`, `ActionDialog`, `RevisionsDialog`, route wired; 8 Vitest tests written). Bulk covers only actions that need neither a reason nor values (submit, approve, lock); everything else is per entry. Still open: E2E flow #2 and the distinct-approver wording once `/meta` (B3) exposes the policy flag.

Route `/entries/review`.
1. Filters: PBS, feeder, date range (≤ UI limit, no server limit but keep ≤ 31 days), status (query param name is `status`). Paginated table (date, hour, feeder, values, status badge, version).
2. **Actions column** from `actionsFor(status, user)`: SUBMIT / APPROVE / RETURN / CORRECT / LOCK / UNLOCK. Dialog collects a **reason** when `reasonRequired` (≥ 1 non-blank char, matches server rule) and **new values** for `CORRECT` (reuse `validateMw`; at least one value must change — the server rejects otherwise).
3. Bulk selection for APPROVE/LOCK (sequential requests with progress and per-item failure list; never fire-and-forget).
4. **Revisions drawer:** `GET /entries/{id}/revisions` as a timeline (status, values, who, when, reason).
5. Error mapping: 403 (missing permission or distinct-approver policy), 409 (illegal transition / stale version), 422 (reason missing / no value change).
Tests: L1 `lib/workflow` already covers hints; add L2 for dialog rules and error mapping; E2E flow #2 (submit → approve → correct → lock; unlock only as super admin).
Done when: every transition works for the right role and is hidden/blocked for the wrong role, with server errors shown verbatim.

### Stage F6 — Reports (M)

**Status (2026-10-20): pure logic DONE-VERIFIED (`lib/reports.ts`: RFC 4180 CSV writer with a formula-injection guard, query building, and ONE column spec per report used by both the table and the CSV); screens WRITTEN-UNVERIFIED** (`ReportsPage` with four tabs, shared status checkboxes, `ReportTable` helpers, route wired; 6 Vitest tests written). Gaps render as a dash in the table and as empty cells in the CSV. Still open: E2E flow #3 (grid/zone consistency on seeded data).

Route `/reports` with tabs.
1. **Entity report:** entity (PBS/Grid/Zone), grain (HOURLY ≤ 31 days / DAILY ≤ 366), date range with `checkRange` using `LIMITS`, multi-select statuses (default shows server default; sending none uses the server default), optional entity filter. Table columns differ by grain (hourly vs daily average/peak). Always render `meta.warnings` and `meta.statuses` above the table (they state the feeder-independence and unapproved-demand caveats).
2. **Completeness** (group by PBS/Grid/Zone): expected vs present hours, percentage (null → "—"), `range_capped_to` note.
3. **Missing data:** feeder-day rows with the compact missing-hours string; paginated.
4. **Data quality:** per-PBS counts by status, null counts, revised entries.
5. Export: client-side CSV of the *currently displayed page/all loaded pages* (pure `toCsv()` with RFC-4180 quoting and a formula-injection guard — prefix cells starting with `= + - @`); label as "visible rows".
Tests: L1 `toCsv`; L2 range validation message, warnings always shown, empty/error states, PBS-scoped user (fake API) sees own data; E2E flow #3.
Done when: a Grid that spans two Zones shows consistent totals between the Grid and Zone tabs on the seeded data.

### Stage F7 — Models, evaluation history, promote/rollback/reject (M)

Route `/forecasting/models`.
1. Filters: PBS, status (`status_filter`), target. Table: id, PBS, algorithm, status badge, target, WAPE (candidate), improvement vs strongest baseline, folds, data cutoff, promoted at.
2. **Detail drawer** (`GET /models/{id}`): evaluation summary (horizon 1 and 24 cards), limitations list (always shown), by-horizon table from `evaluation.by_horizon`, acceptance record, dataset hash, feature spec; a plain-language banner: "These numbers come from rolling-origin tests on historical data; they are not a guarantee."
3. **Promote dialog** — five **required, empty** inputs (never prefilled): improvement %, max |bias| %, min folds, min test rows, required horizons. Validation via `parseCriteria` (already verified). On 409 show the server's list of failed checks (`observed` vs `required`).
4. **Rollback** (ACTIVE with a predecessor) and **Reject** (CANDIDATE, reason ≥ 5 chars) with `ConfirmDialog`. Buttons only with `forecast:promote`.
5. Cache invalidation: models, forecast queries for the PBS, pipeline status.
Tests: L2 for dialog (empty ≠ 0), 409 rendering, permission-based actions; E2E flow #5.
Done when: a candidate can be promoted/rolled back end-to-end against the seeded backend and the dashboard reflects the active model.

### Stage F8 — Training runs (S–M)

Route `/forecasting/training`.
1. List (`status_filter`, `pbs_id`), auto-refresh every 5 s while any run is QUEUED/RUNNING (`refetchInterval` function), status badge, error text, link to the resulting model.
2. **Request form** (only with `forecast:train`): approved targets only (filter `status=APPROVED`), PBS, model name (`hist_gbr`/`xgboost`), optional window (validated against `LIMITS.trainWindowMaxDays`), collapsed "advanced" evaluation overrides (max folds, horizons) matching `EvalOverrides` bounds. Submit → 202; show the run and start polling; 409 "already queued or running" mapped to friendly text; 409 for unapproved target explains the approval gate.
3. Explain in the UI that training runs in a background worker and that a finished run creates a **candidate** that must still be promoted.
Tests: L2 polling stops when runs finish; error mapping; E2E flow #5 (request → worker → candidate).

### Stage F9 — Target definitions and the data-quality explorer (M–L)

Route `/forecasting/targets`.
1. List (`status`, `name`): name, version, semantics, aggregation, status, hour convention, approver.
2. **Create/edit (DRAFT)**: name, description (≥ 10), semantics, **spec builder** using `buildTargetSpec` (COLUMN select or LINEAR term rows with coefficient inputs — no free-text formulas), aggregation (SUM/MEAN/MAX with plain-language help: independent contributions vs repeated totals), eligible statuses (checkbox group), timezone, optional hour convention. Show `describeSpec` output live.
3. **Approve dialog** (`forecast:target_approve`): sign-off note (≥ 10 chars: "reference of the business decision") and an **explicit hour convention** (HOUR_BEGINNING/HOUR_ENDING with a worked example of what hour 0 means in each). Warning text: approval is permanent; changes require a new version.
4. Retire (reason ≥ 5) and delete (DRAFT only).
5. **Data-quality explorer** per target: PBS, date range (≤ `LIMITS.qualityMaxDays`), `as_of`, hour-convention override (only when the target has none), partial policy → renders the summary (completeness, gaps, flat runs, coverage-change dates, history note) with the `EXPERIMENTAL` banner when not APPROVED and the dataset hash.
Tests: L1 `targetSpec` already covered; L2 for approve dialog, spec builder, experimental banner; E2E flow #4.
Done when: the business can compare two candidate definitions' data quality side by side and approve one — the unblock for real forecasting.

### Stage F10 — Pipeline status (S)

Route `/forecasting/status` (`forecast:train`): active models, last successful forecast/training (relative + absolute times), queue depth/oldest ready, failures in 24 h, worker table with last-seen, alerts list (`critical`/`warning`/`info`, text + icon + colour). Auto-refresh every 15 s; a banner when the status call itself fails ("monitoring unavailable" — itself an alert). Tests: L2 alert rendering by severity, polling, 403 for non-ops users.

### Stage F11 — Forecast dashboard hardening (M)

The page exists (unverified). After F0 compiles it:
1. Review against requirements: horizon selection ✔, actual-vs-forecast chart ✔, model status ✔, last successful forecast ✔, accuracy ✔, stale/empty states ✔ — add **evaluation history** (link/drawer to the active model's evaluation from F7) and a **data-quality** badge tooltip.
2. Chart: confirm gaps render as gaps, the forecast-origin line, tooltips in MW with 2 decimals, keyboard-accessible data table below, and performance with 3–14 days of hourly points.
3. PBS switching resets horizon/queries; deep-linkable state in the URL (`?pbs=&horizon=`).
4. Loading skeletons to avoid layout jumps; `aria-live` on refresh.
Tests: L2 for each availability state (`OK`, `NO_ACTIVE_MODEL`, `NO_FORECAST_YET`, stale, degraded quality, 404 for another PBS); E2E flow #6.

### Stage F12 — Geographical map (M) — master prompt Phase 12

Route `/map`. Add `leaflet` + `react-leaflet` (+ types).
1. Data: `/pbs` and `/grids` lists (already include lat/lon and GeoJSON). **Render only verified geometry; null stays absent** — show a "n PBS/Grids have no location yet" counter instead of guessing.
2. Layers (toggle): PBS offices (points), PBS service areas (polygons), Grid sites (points), Grid site boundaries (polygons, styled differently and labelled "site boundary, not coverage"). Popups with name/code/district and a link to the screen. Optional: colour PBS by latest completeness (from `/reports/completeness`) — only if time permits.
3. Spatial filters (client-side): by Zone, by district/upazila text; a bounding-box filter. Server-side `ST_DWithin` filtering needs a backend endpoint (deferred; not required).
4. **Tile source & offline** is an open decision (#12): default to OpenStreetMap tiles with attribution; make the tile URL configurable (`VITE_MAP_TILE_URL`) and document that OSM tiles must not be used for heavy production traffic; offline needs a local tile server.
5. Do not imply electrical connectivity from proximity (info note on the page).
Tests: L1 `geoJsonToLeaflet`/bounds helpers; L2 renders counters and handles null geometry; manual check with seeded coordinates.

### Stage F13 — Users and audit (M) — BLOCKED until B1/B2

1. Implement B1/B2 on the backend first (with tests), regenerate types.
2. **Users page:** list/search, create (email, name, role, PBS — a non-super role **requires** a PBS: validate), deactivate/reactivate, role change, admin password reset (generated one-time password shown once, never stored in the UI state beyond the dialog). Password policy hints from `core/password_policy.py` (12–128 chars, not repetitive, not containing the email name) exported through the contract.
3. **Audit page:** filters (entity type/id, actor, action, date range), paginated table, JSON diff viewer for old/new values (redacted fields appear as `[REDACTED]`).
4. Both pages SUPER_ADMIN only (users: `users:read/manage`; audit: `audit:read`).
Tests: L2 for forms and diff viewer; E2E flow for creating an operator and logging in as them.

### Stage F14 — Quality gates, hardening, delivery (M–L)

1. **Component tests** to cover every page's five states and permission variants (target ≥ 80 % of statements on `features/` and `components/`; coverage is a guide, the state matrix in §5 is the requirement).
2. **Accessibility:** `vitest-axe` in L2; manual keyboard walkthrough of login, entry grid, dialogs; screen-reader pass (NVDA/VoiceOver) on the entry grid and the dashboard.
3. **E2E (Playwright)** against `docker compose` with the demo seed. Six flows: (1) operator enters + saves + submits a day; (2) admin approves, corrects with reason, locks; super admin unlocks; (3) reports show Grid/Zone consistency; (4) create two draft targets → data-quality compare → approve one; (5) request training → worker → promote with explicit criteria → rollback; (6) dashboard shows forecast, stale and no-model states; plus a cross-PBS 404 check.
4. **CI:** add a `frontend` job — `npm ci`, `check:contract`, `typecheck`, `typecheck:core`, `lint`, `test`, `build`, `npm audit --omit=dev`; cache npm; publish the build artifact.
5. **Performance:** route-level code splitting (charts/map lazy), bundle budget (e.g. ≤ 250 kB gz initial), avoid refetch storms (`staleTime`), memoize chart data (already done on the dashboard).
6. **Security headers / deployment doc** (`docs/deployment.md`): serve static build behind the same reverse proxy as the API; CSP (`default-src 'self'; img-src 'self' data: <tile host>; connect-src 'self'`), `X-Content-Type-Options`, `Referrer-Policy`, HSTS; SPA fallback to `index.html`; set `CORS_ORIGINS` only if cross-origin; consider moving the refresh token to an httpOnly `SameSite=Strict` cookie when same-origin (requires a small backend change + CSRF review).
7. **Docs:** `frontend/README.md` (setup, scripts, env vars, structure), update `CLAUDE.md` commands, add a "frontend" section to `docs/architecture.md`, document the contract-regeneration workflow and the screen ↔ permission matrix.

---

## 5. Cross-cutting acceptance matrix (apply to every screen before it is "done")

| Check | Requirement |
|-------|-------------|
| States | loading, empty, error (shows request id), unauthorized (401/403), stale-data (refetch failed with cached data) all render and are tested |
| Permissions | UI hides/disables what the role cannot do **and** the server's 403/404 is handled if the UI is bypassed; PBS-scoped user (fake and real) sees only own data |
| Validation | Zod schema + pure validator; server 422 `details` mapped to fields; double-submit prevented |
| Concurrency | any update sends `version`; 409 triggers reload + clear message |
| Accessibility | labels, error association, focus management in dialogs, keyboard path, axe clean, not colour-only |
| Responsive | verified at 360/768/1280 px |
| Honesty | gaps are "—" never 0; experimental/unapproved labelled; no accuracy claims without n; intervals shown only when the server provides them, otherwise "not available" |
| Time & numbers | rendered through `lib/format` in Asia/Dhaka; MW with explicit decimals |
| Security | no secrets/tokens in URL, logs or storage beyond the documented refresh token; no raw HTML injection |
| Tests | L1 for new pure logic, L2 for the screen; E2E flow if it is one of the six |

---

## 6. Recommended order, parallel tracks and milestones

Critical path: **F0 → F1 → F2 → (F3 ∥ F7/F8/F9/F10) → F4 → F5 → F6 → F11 → F12 → F14**; F13 waits for B1/B2.

| Milestone | Stages | What the business can do |
|-----------|--------|--------------------------|
| M1 "It runs" | F0, F1 | sign in, see menus by role, land on the (verified) dashboard |
| M2 "Setup" | F2, F3 | maintain Zones/PBS/Grids/Feeders/Assignments |
| M3 "Operate" | F4, F5, F6 | enter hourly data, run the approval workflow, read reports |
| M4 "Decide" | F9, F10 (then F7, F8) | compare candidate demand definitions, **approve one** (unblocks real training), watch the pipeline |
| M5 "Forecast" | F7, F8, F11 | train, promote, monitor forecasts and accuracy |
| M6 "Complete" | F12, F13, F14 | map, user/audit admin, hardened release |

Parallel tracks (if two people): *Track A* (data operations): F3 → F4 → F5 → F6. *Track B* (forecasting): F9 → F10 → F7 → F8 → F11. Backend B1–B4 can proceed independently.

---

## 7. Risks and decisions needed

| # | Risk / open decision | Mitigation / what I need from you |
|---|---------------------|-----------------------------------|
| R1 | React code has never been compiled; F0 will surface errors in volume | budget a full F0; send me the compiler output and I will fix in batches |
| R2 | Backend integration tests have never run against PostgreSQL either; the frontend depends on that API | run the backend gate first (`uv run pytest …`), otherwise frontend bugs and backend bugs get entangled |
| R3 | Decimal JSON representation and query-param names may differ from my assumptions | F0 step 6 settles it with `gen:api` |
| R4 | Entry grid ergonomics decide adoption (keyboard speed, paste, 24×N cells) | ask 2 real operators to try the F4 prototype before F5 |
| R5 | Open business decisions leak into UI wording: hour convention (#2), eligible statuses (#3), approver ≠ submitter (#4), REPORT_VIEWER scope (#5), demand entry allowed (#7), map tiles/offline (#12) | the UI exposes what the backend decides and never assumes; please answer these as they become relevant |
| R6 | Token storage trade-off (sessionStorage vs cookie) | accept for internal use now; revisit at deployment (F14 step 6) |
| R7 | Library churn (React Router 6→7, Zod 3→4, Tailwind 3→4, React 18→19) | pin via lockfile; upgrade deliberately after M5 |
| R8 | shadcn/ui was named in the brief; the app uses hand-written accessible components in the same style | fine per the brief ("or a consistent accessible component system"); if you want shadcn proper, adopt it in F2 before more screens are built |
| R9 | Large entry days (many feeders × 24 h) may stress the grid | cap rendered feeders per page, virtualize rows if > 60 feeders, chunk saves at 200 items |

---

## 8. Command cheat-sheet

```bash
# one-time
cd frontend && npm install
cp .env.example .env.local            # VITE_API_BASE_URL, OPENAPI_URL

# daily
npm run dev                            # http://localhost:5173
npm run typecheck && npm run typecheck:core
npm run lint
npm run test:core                      # node:test (pure logic + API layer)
npm run test:ui                        # Vitest + Testing Library
npm run build

# contract hygiene (after any backend change to permissions/workflow/limits/schemas)
npm run gen:contract                   # writes src/contract/generated.ts from the backend
npm run check:contract                 # CI: fails if stale
OPENAPI_URL=http://localhost:8000/openapi.json npm run gen:api   # writes src/api/schema.d.ts
```

Backend prerequisites for local work: `docker compose up -d db`; `uv run alembic upgrade head`; `uv run python -m scripts.create_superuser you@example.test`; `uv run uvicorn app.main:app --reload`; set `CORS_ORIGINS=["http://localhost:5173"]`; start `uv run python -m workers.main --types FORECAST` and `--types TRAIN` when working on F7/F8/F11.

---

## 9. Definition of done for the whole frontend

The frontend is complete only when **all** of the following hold:
1. Every route in §3 exists (F13 screens only after B1/B2) and passes the §5 matrix.
2. `check:contract`, `typecheck`, `typecheck:core`, `lint`, `test` (L1+L2), `build` and `npm audit --omit=dev` are green in CI.
3. The six E2E flows pass against the seeded stack, including the cross-PBS 404 check.
4. No screen shows hard-coded production numbers; all figures come from API responses.
5. A keyboard-only user can complete login, hourly entry, workflow actions and forecast review.
6. The deployment guide, README and `CLAUDE.md` describe how to build, configure, secure and operate the app, and state the remaining limitations (token storage choice, tile source, no intervals, no real-data accuracy claims).
7. Forecast screens never present a model as "accurate" beyond measured, sample-size-qualified numbers from real approved data — which still requires the business to approve a target definition (F9) first.

---

## 10. Progress log

| Date | Stage | Result | Verification |
|------|-------|--------|--------------|
| 2026-11-07 | **Drift findings in the accuracy panel** | `lib/drift.ts` (only severity "warning" raises an alert; unknown severities are quiet notes; plain titles), `DriftFinding`/`Accuracy.drift` types, advisory alert + quiet notes in `AccuracyPanel`. **Verified here:** 5 node tests, 6 mutations caught, strict tsc clean, no syntax errors in the edited TSX. **NOT verified:** the 4 new Vitest cases and the rendering | pure part VERIFIED here; React part UNVERIFIED |
| 2026-11-07 | **S6: test scaffolding and a state audit** | `src/lib/stateAudit.test.ts` (static: every `useQuery` result is rendered through `QueryState` or has its failure handled; `QueryState` keeps all five states; no raw `fetch`, no raw HTML or browser-storage credentials) found **two real gaps, now fixed**: the reassign dialog showed nothing when the feeder history failed to load, and the data-quality explorer showed empty selectors with no message when the target list failed. Added vitest-axe (`src/a11y.test.tsx`, `src/test-a11y.ts`), v8 coverage config + `test:coverage`, Playwright scaffold (`e2e/`: auth, security, forced-password-change, axe in a real browser), `repoHygiene.test.ts`, CI steps. **Verified here:** core 292/292, strict tsc clean, scratch name check clean over src and e2e, ~25 mutations caught (after tightening three assertions). **NOT verified (needs `npm install` and your machine):** the new Vitest files, the a11y tests, the coverage run, every Playwright flow, `typecheck:e2e`; the lockfile must be regenerated and committed | pure part VERIFIED here; React/Playwright UNVERIFIED |
| 2026-11-07 | **S3: forced password change + lockout UI** | `lib/permissions.ts` (`mustChangePassword`, `forcedPasswordRedirect`; nav empty and only `/profile` reachable while a temporary password is pending), `RequireAuth` redirect, profile banner, Users screen badges (Locked until, Password change pending) and Unlock action (`lib/users.ts` `isLocked`/`UNLOCK`), login-page hint, `api.users.unlock`. **Verified here:** core 275/275, strict tsc clean, scratch undeclared/unused check clean over all of src, 7 mutations caught. **NOT verified (needs your machine):** React type-check, lint, the new Vitest files (`Guards.test.tsx`, `ProfilePage.test.tsx`, additions to `UsersPage.test.tsx`) | pure part VERIFIED here; React part UNVERIFIED |
| 2026-11-07 | **First `verify-all.ps1` report from the user's machine** (folder bpms-phase11-router7; Windows, Python 3.13.5, Node 22.23.4, uv 0.13.7) | **Reported PASS:** `uv run pytest` 490 passed, 2 skipped (Windows-only symlink/mode tests), integration tests RUN; `pip-audit` no known vulnerabilities; contract and docs checks up to date; `npm install` ok with zod 4.6.7, react-router-dom 7.18.5, react 18.3.1, vite 5.4.21, vitest 2.1.9; `test:ui` 22 files / 174 tests; `npm audit --omit=dev --audit-level=high` 0 vulnerabilities. **Reported FAIL:** `typecheck`/`build` (1 error: `CrudPage.tsx` zodResolver overloads under zod 4, input type `unknown`; `check:bundle` failed only because build did not run), `lint` (1 error: `no-control-regex` in `lib/redirect.ts`), ruff check (1297 findings, 1209 are E501), ruff format (174 of 230 files would change), mypy (68 errors in 30 files). **Fixed here, NOT yet re-run on the user's machine:** `redirect.ts` now uses a char-code loop (no regex); boundary test added (0x1f and 0x7f rejected, space allowed), 3 mutations caught, core 271/271 and strict tsc clean here; `CrudPage` resolver argument cast with `as never` (the line already discarded the type through `as unknown as Resolver<F>`). **Open:** ruff/mypy policy decisions | user's machine for the report; fixes: pure part VERIFIED here, React part UNVERIFIED |
| 2026-10-15 | F0 | NOT DONE: needs a machine with npm access | — |
| 2026-10-15 | F1 App shell | `main.tsx`, route table (lazy pages, placeholders for unbuilt screens), `ErrorBoundary`, `NotFound`/`PlaceholderPage`, `test-utils`, README written | UNVERIFIED (React) |
| 2026-10-15 | F2 Building blocks | Pure: `paging`, `apiErrors`, `tabs`, `prettyEnum` — **verified** (tsc strict + 11 new tests). Components: `PaginationBar`, `usePaging`, `ConfirmDialog`, `FormDialog`, `useApiMutation`, `Toast`, `DateRangeFields`, `EnumSelect`, `Tabs` written | pure VERIFIED; components UNVERIFIED |
| 2026-10-30 | Sign-in throttling and client address (security finding #1) | **Verified here (pure logic):** `core/client_ip.py` (`X-Forwarded-For` believed only from a configured trusted proxy; right-most untrusted entry; garbage never guessed; IPv4-mapped IPv6 from dual-stack sockets normalised; `0.0.0.0/0` refused) and `core/login_throttle.py` (only FAILED attempts count, a success clears that account's own counter but never the address's, asking is free, retry hint is the longer wait, emails normalised): 22 test functions (many parametrized), 11 mutations caught (one survived the first time: my retry-time test could not tell max from min; strengthened). Backend unit stand-in: 274 passed. **Written, never run:** wiring in `auth/router.py`/`rate_limits.py`/`dependencies.py`/`config.py` (`TRUSTED_PROXIES`, `REFRESH_IP_MAX_ATTEMPTS`), 5 integration tests (40 sign-ins never throttled, success clears failures, failures on one account do not lock another, wrong current passwords limited like sign-in failures, refresh not limited at 60). **Why it mattered:** the old limiter counted successful sign-ins and used the proxy's address, so a shift change could lock out a whole office and the audit log would record the proxy. | logic VERIFIED; wiring/integration UNVERIFIED |
| 2026-10-30 | Phase 13 security review: route authorization audit | `backend/tests/unit/test_route_security.py` statically audits every route with Python `ast` (resolves local and shared permission aliases): authentication present except a short explicit public list, writes never guarded by a read permission, signed-in-only routes limited to four known ones (service-side checks verified), permissions exist and are granted, sensitive permissions pinned to the super admin, client-supplied pbs/zone/grid ids reach a scope check (helpers followed two levels; super-admin-only routes exempt), every router registered. 13 tests; each rule proven to fail by 8 injected mistakes (open route, downgraded permission, deleted dependency, unscoped helper, unscoped service, new unscoped route, unregistered router, widened status route). Backend unit stand-in: 247 passed. Findings written to `docs/security.md`: the login limiter would throttle ALL users behind a reverse proxy (X-Forwarded-For untrusted) is the most important. No code under audit was changed. | static audit VERIFIED; behaviour UNVERIFIED (integration tests never run) |
| 2026-11-06 | **Dependency step 3b: react-router-dom 7** | `package.json` only plus deleting the three step-3a flags. Import surface checked by hand against v7 (all still exported). **Unverified until the user runs `npm install` and the full gate and the production audit.** After steps 2 and 3b the production-only audit should be clean; dev-tooling findings (vitest/tinypool, vite/esbuild) remain by design until a later major bump. |
| 2026-11-06 | **Dependency step 3a: react-router v7 future flags + redirect validation** | Flags `v7_relativeSplatPath` (router) and `v7_startTransition` (providers) enabled in `app/router/index.tsx`, `main.tsx` and `test-utils.tsx`; `lib/redirect.ts` (`safeRedirect`, 3 tests plus a wiring guard; 7 mutations all caught) now guards the sign-in redirect. Core 270/270, strict `tsc` clean, static check 0 findings. **The flags and the Vitest effect (the two React Router warnings should vanish) are unverified until the user runs `npm test`.** Step 3b (bump to react-router-dom 7 and delete the flags) is described in security.md. |
| 2026-11-06 | **Dependency step 2 prepared: zod 4 stack** (audit triage in security.md) | `package.json` only: `zod ^4.6.7`, `@hookform/resolvers ^5.0.0`, `react-hook-form ^7.55.0`. Reviewed by hand, not executed: every zod use is version-neutral (see security.md); the only type-level spot, `ZodType<F>` in `CrudPage`, is valid in zod 4. **Unverified until the user runs `npm install` and the full gate** (typecheck, lint, test, build, `npm audit --omit=dev --audit-level=high`). Rollback = restore the three previous version strings. |
| 2026-11-05 | Pipeline status: 'Last data-flag scan' card | `PipelineStatus.last_anomaly_scan_success` (optional, so an older server still works) shown as a sixth card; a null value reads 'No successful run recorded'. 3 new Vitest tests (card present, plain wording when none/absent, a `STALE_ANOMALY_SCANS` warning rendered like any alert); the shared fixture now carries a scan time so the existing 'two never-run cards' count stays 2. **Written, not run** (needs the user's `npm test`). Core 266/266 and strict `tsc` clean here. |
| 2026-11-05 | **Quality gates reported by the user** (folder bpms-phase11-flags-ui) | `typecheck` clean; `test:core` 266/266; `test:ui` **22 files, 171/171 passed** (all 14 Data flags tests included); `build` ok (838 modules); `check:bundle` **122.2 kB gzip initial load, budget 250 kB**; `check:contract` and `check:docs` up to date; `npm run dev` serves on :5173. **`lint`: 2 errors, both `jsx-a11y/label-has-associated-control` on the two radio labels in `ReviewDialog.tsx` (same rule as before): fixed by putting the text directly inside the label, not re-run.** **`npm audit`: 16 vulnerabilities (12 moderate, 2 high, 2 critical)**, triaged in security.md: only `zod` (high) and `react-router-dom` (moderate) ship to users; the rest is dev tooling (vitest/tinypool, vite/esbuild, minimatch via typescript-eslint). CI's `npm audit --omit=dev --audit-level=high` will fail on zod until it is upgraded (the gate was deliberately left as is). Not yet reported: Playwright flows, committing `package-lock.json`. |
| 2026-11-04 | **Data flags screen** (`/anomalies`, nav item 'Data flags', `reports:read`) | **Verified here:** `lib/anomalies.ts` (labels, plain-words descriptions, filters <-> URL with junk fallback, query building, review rules and wording; 15 node tests, 18 mutations run and all caught; core now 266/266, strict `tsc` clean); the generated screen-permission matrix includes the screen (all four roles can read; review needs `entries:approve`); whole-app static check 0 findings. **Written, never run:** `features/anomalies/AnomaliesPage.tsx`, `ReviewDialog.tsx`, 14 Vitest tests (empty/error states, URL filters, reversed range not sent, PBS filter only with several PBS, review only for approvers and OPEN flags, nothing preselected, trimmed note sent, 409 explained). Wording is 'unusual'/'repeated', never 'error', and slots are labelled 'as entered' because the hour convention is undecided. Needs the backend anomaly API (verified on the user's machine). |
| 2026-11-04 | **Stage F0 for the frontend: fully verified on the user's machine** (pasted output, folder bpms-phase11-anomaly-job) | `npm run typecheck` clean; `npm run lint` clean; `npm run test:core` 251/251; `npm run test:ui` **21 files, 157/157 passed**. First time every layer has run together: strict type-check of the whole React app, ESLint with jsx-a11y, node:test for the pure core and Vitest with Testing Library for the 21 component files. Not yet reported: `npm run build`, `check:bundle`, `check:contract`, `check:docs`, `npm audit`, the E2E flows, and a lockfile commit (CI's frontend job fails until `package-lock.json` is committed). |
| 2026-11-03 | **Vitest second report** (user ran the 4 failing files individually): 148 passed, 9 failed, down from 105 failed, which confirms the missing-cleanup diagnosis | All 9 remaining failures were **test** problems, none a product bug. TargetsPage x3: `findByRole('option')` is ambiguous because the Definition and Compare-with selects both contain every option; the wait is now scoped to the Definition select. TrainingRunsPage: two rows share the duration text, so `getAllByText(...).toHaveLength(2)`. MapPage x3: the UI (and verified `lib/map.ts`) deliberately counts 'no location recorded' (1 of 4 PBS) separately from 'stored but invalid, e.g. (0, 0)' (1 location), so the test's '2 of 4' was wrong; the Zone-filter and Zone-name tests raced the asynchronous Zones lookup and now wait for it. ReportsPage x2: switching Detail to HOURLY legitimately issues a second request, so the test now asserts that **nothing more is requested for the invalid range** (and that no call carries the invalid date); `reportQuery` intentionally sends `status: null` for 'server default' and `buildQuery` drops it, so the test checks for null. **Edited in the sandbox, not re-run by the assistant.** Core 251/251, static check 0 findings. |
| 2026-11-03 | **F0 results reported by the user** (their machine, pasted output) and fixes | `npm run test:core` 250/250 on their machine. `typecheck`: whole React app compiled with 2 errors (`EntryReviewPage` bulk-failure entry type, `ForecastChart` tooltip formatter). `lint`: 3 errors + 2 warnings (`label-has-associated-control` on the hour-convention radios, two `_`-prefixed unused names, a misplaced `eslint-disable`). `test:ui`: 105 of 157 failing in 19 of 21 files; visible symptom = the same element found 9 times, i.e. no DOM cleanup between tests (vitest has no `globals: true`, so Testing Library never registered its auto-cleanup). **Fixed in the sandbox, not re-run by the assistant:** explicit `afterEach(cleanup)` in `test-setup.ts`; `planBulk` made generic (keeps the caller's `Entry` type; identity test + mutation added; core 251); tooltip formatter narrows `ValueType`; radio label text moved to depth 1; ESLint `no-unused-vars` accepts the `_` prefix and rest siblings; `eslint-disable` moved onto the line it covers. **Unknown until re-run:** whatever failures remain once cleanup works (the output was truncated: MapPage 'draws only recorded, valid locations', UsersPage 'last active super admin' may be real). |
| 2026-11-03 | CSV import for hourly entries (new feature, after the user reported F0 as working; F0 output was NOT shown to the assistant) | **Verified here:** `lib/csvParse.ts` (RFC-4180 reader: BOM, CRLF/LF/CR, quotes, embedded newlines, `;` delimiter detection, unterminated-quote error) and `lib/entryImport.ts` (strict header check, per-row problems with line numbers, all-or-nothing import, blank cell = unchanged, duplicates are errors, future dates and server-forbidden demand rejected, per-grid feeder codes: an ambiguous bare code is an error and `GRID/FEEDER` resolves it, row cap 20 000). 18 new `node:test` tests (core now 250); `tsc` strict clean; 12 mutations run, 1 survived (`gridCode` guard) and was killed with a new test. **Written, never run:** `ImportDialog.tsx` (file input, template download, problem list, chunked `PUT /entries/bulk` using the server batch size, rejected-row list), its Import CSV button on the entry grid, and 5 Vitest tests in `ImportDialog.test.tsx` (needs jsdom + Testing Library; a `File.text()` fallback to FileReader is included). Whole-app static check (undeclared names / unused identifiers, proven able to fail by injection): 0 findings. Limits: import cannot clear values; feeder lookup uses the feeder list the user can see, the server still validates assignment, scope and status per row. |
| 2026-10-29 | Backend B1/B2 + F13 users and audit screens | **Backend (rules verified; database code written, never run):** `features/users` administration (list/get/create/update/reset-password, scoped in the repository, 404 across PBS, one temporary password shown once, every change audited without secrets, sessions revoked on deactivate/reset), `POST /auth/change-password`, `GET /audit-logs` (super admin, filtered, newest first, read-only), allowlisted filters. Pure rules `users/rules.py` (22 test functions, parametrized into many cases; 8 safeguards each caught by a mutation: PBS admin cannot hand out admin, self-protection, last super admin, cross-PBS moves, visibility, escalation, any-vs-all roles, old self-rename bug), `audit/logic.py` (filter validation, 4 mutations), `shared/like.py` (wildcard-safe search, 2 mutations). Integration tests written for users, password change and audit read (not run). A real design flaw found by writing the integration test: the manage check ran before the self check, so a PBS admin could not rename themselves; fixed with tests. Backend unit stand-in: 234 passed. **Contract:** `ROLES`, `PBS_SCOPED_ROLES`, `MANAGEABLE_ROLES` (from the backend rules) and password length limits are generated into the frontend, so the form cannot offer a role the server would refuse. **Frontend:** `lib/users.ts` (12 tests, 5 mutations) and `lib/audit.ts` (12 tests, 5 mutations: inclusive-to-exclusive Dhaka date range, character set, diff, redaction, null vs absent); `UsersPage` (+ form dialog, one-time password dialog, deactivate/reset confirmations), `AuditPage` (+ detail dialog with before/after diff), change-password card on the profile (signs out afterwards), nav and routes (matrix regenerated: Users for super admin and PBS admin, Audit log for super admin only). 36 component tests written, not run. Core now 232. **Review finding:** I had assumed `Badge` accepted `tone="success"`; it is `"good"` (fixed). Triaging every type-mismatch diagnostic of the full app type-check showed all 82 are caused by uninstalled libraries (React, React Query, router), none by local types. | rules + helpers VERIFIED; endpoints, SQL, screens UNVERIFIED |
| 2026-10-28 | Backend B3 `/meta` + frontend policy | **Backend:** `GET /meta` returns an explicit allowlist of six non-secret settings to signed-in users (`features/meta`); 6 unit tests (allowlist exact, no secret name or value, a new setting is not exposed by default, lists copied, missing setting fails loudly; 3 mutations caught); router and an integration test written (database-backed auth), **not run**. Backend unit stand-in 157 passed. **Frontend:** `lib/policy.ts` validates the untrusted response field by field with safe defaults (8 tests, 3 mutations caught: truthy coercion, chunk bounds, demand removal), `usePolicy` hook; the entry grid now saves in the server's batch size (the hard-coded `BULK_CHUNK` is gone), removes the demand measure and says why when the server forbids it, and warns (with a discard action) about demand values typed before the policy arrived instead of dropping them silently (`blockedDemandEdits`/`withoutField`, tested); the layout shows a banner when the server's business timezone differs from the one the app uses; review and targets pages show the distinct-approver policy. 5 grid + 3 layout component tests written, not run. Core now 208. **New verification technique (applies to ALL earlier React code):** type-checking the whole app with only the unresolved-module noise ignored shows **zero undeclared identifiers (TS2304) and zero unused imports/locals**, with both checks proven able to fail by injecting an error. This does not verify prop types or library typings. | pure + backend logic VERIFIED; router/integration/screens UNVERIFIED |
| 2026-10-28 | Backend B4 demo seed (supports F0 and the E2E flows) | **Verified here:** `scripts/demo_data.py` (pure, stdlib only: environment guard, plan, deterministic synthetic entries; 19 unit tests, 3 mutations caught) and the orchestration in `scripts/seed_demo.py` against a fake gateway (19 tests, 5 mutations caught: refusal on existing data, no plaintext password to the DB, target not approved by default, foreign-key mapping, approver from the wrong PBS); `--dry-run` runs with no database. Backend unit stand-in: 151 passed, 0 failed (was 103). **A real defect found by its own test and fixed:** the load shape used a periodic sine, which gave the night hours a phantom evening peak. **Not verified:** every SQL statement against PostgreSQL/PostGIS, the real-run path (needs SQLAlchemy/psycopg), ruff/mypy (never run). Finding: the application's `app_env` defaults to `development` (currently read nowhere else), so the seed does not trust it and requires the variable explicitly. Existing code has lines over ruff's 100-column limit (E501 is selected), so the first `ruff check` will report on existing files. See `docs/demo-data.md`. | pure + orchestration VERIFIED; SQL UNVERIFIED |
| 2026-10-28 | F14 Quality gates, delivery (partial) | **Verified here:** `lib/bundle.ts` (initial-asset detection from `index.html`, budget report; 7 tests, 2 mutations caught) and `scripts/check-bundle-size.ts` run against fake `dist` folders (exit 0 within budget, 1 over budget, 2 for missing/empty/absent input; lazy chunks not counted); `lib/screenMatrix.ts` (4 tests incl. agreement with `visibleNav`, 1 mutation caught) and `scripts/gen-docs.ts` (generated `docs/screen-permissions.md`; `--check` exits 1 when stale); CI YAML parses and every `npm run` it calls exists; core now 198, tsc strict clean (scripts included). **Written, not exercised:** CI job `frontend` (fails with an explicit message until `package-lock.json` is committed), `dependabot.yml`, Vite dev proxy, `eslint-plugin-jsx-a11y` in the lint config (never installed or run), `engines: node >=22.18`, frontend section of `docs/deployment.md` (nginx/CSP are a starting point, not tested against a browser or proxy), README/CLAUDE.md/architecture updates. **Not done:** Playwright end-to-end flows (need demo seed B4), `vitest-axe` accessibility tests, coverage measurement and the five-states-per-screen audit, real bundle-budget calibration (needs a first build), CSP verification in a browser, refresh-token cookie option. | pure + scripts VERIFIED; CI/lint/docs UNVERIFIED |
| 2026-10-27 | F12 Geographical map | Pure logic **verified** (`lib/map.ts`: a location is drawn only when both coordinates are valid - missing is counted as "no location yet", half pairs / out-of-range / exactly (0, 0) are counted as not drawn; GeoJSON [lon,lat] swapped to [lat,lon]; rings with any bad position are dropped whole, never partly drawn; the Zone filter applies to PBS only because Grids belong to no Zone; text, layer and view-bounds filters; plain-language notices; 18 tests, four rules mutation-tested; core now 187, tsc strict clean). A wording defect fixed ("1 of 2 Grid has"). `MapPage` (route `/map`, nav under Operations, `master_data:read`) written with `react-leaflet` v4 (React 18) using vector `CircleMarker`s (no Leaflet icon-asset problem), Grid site boundaries drawn dashed and labelled "not coverage", a notice that proximity is not electrical connectivity, a table of the same located items beside the map, configurable tile server (`VITE_MAP_TILE_URL`, `VITE_MAP_ATTRIBUTION`; default public OSM, not for heavy production use; CSP `img-src` must allow it). `leaflet`, `react-leaflet`, `@types/leaflet` added to `package.json` (never installed). 11 component tests written against a stubbed `react-leaflet`. Deferred: server-side spatial queries (`ST_DWithin`); colouring PBS by completeness; offline tiles (open decision #12). | pure VERIFIED; map screen UNVERIFIED (syntax-parse only; real Leaflet never rendered) |
| 2026-10-27 | F11 Dashboard hardening | Pure logic **verified** (`lib/dashboard.ts`: URL state with untrusted-input fallbacks, PBS switch resets the horizon, horizon list from `LIMITS.maxHorizon` instead of a hard-coded 24, evaluation deep link, quality explanation for every stored status, text summary of the chart counting gaps; 12 new tests, three rules mutation-tested; core now 169, tsc strict clean). A defect found by its own test and fixed: the summary stated a MW range with no unit and had wrong singular grammar. `ForecastDashboardPage`: PBS/horizon synced to the URL, loading skeleton (new optional `loading` prop on `QueryState`, new `Skeleton`), chart summary text, actual values as a data table (gaps shown as a dash), "View evaluation" link; `ModelsPage` now opens the detail dialog from `?model=ID`. 15 new component tests written (13 dashboard, 2 models deep link) plus 1 for the skeleton. Test fixtures for Models/Training/Pipeline/Dashboard were compiled against the real API types in a scratch tsconfig (the check was first proven able to fail). | pure + fixture types VERIFIED; screens UNVERIFIED (syntax-parse only) |
| 2026-10-27 | F10 Pipeline status | Pure logic **verified** (`lib/pipeline.ts`: alert ordering critical>warning>info, overall banner that says only "no critical or warning alerts" and states when no worker/model exists, last-run/queue/worker views measured against the server's `as_of` rather than the browser clock, no invented worker-liveness verdict because the backend threshold is not in the response; 9 new tests, four rules mutation-tested; core now 157, tsc strict clean). `PipelineStatusPage` (route `/forecasting/status`, polls every 15 s, severity in words not colour alone, separate "Monitoring is unavailable" alert when the status call fails so missing alerts are never read as good news, keeps last data when a refresh fails), route wired, 7 component tests written. | pure VERIFIED; screen UNVERIFIED (syntax-parse only) |
| 2026-10-27 | F9 Target definitions + data-quality explorer | Pure logic **verified** (`lib/targets.ts`: actions per status/permission, create/edit form parsing with the backend's name/description/timezone rules and NO pre-selected business choices, approval parsing that requires an explicit hour convention, hour-convention examples taken from `ml/target.py`, quality query rules incl. required override when the definition has no convention, defensive quality view with dashes, EXPERIMENTAL/official banner; 20 new tests, four rules mutation-tested; core now 148, tsc strict clean). `TargetsPage` (Definitions | Data quality tabs), `TargetFormDialog` (create / edit draft / new version), `ApproveTargetDialog` (permanent-approval warning, sign-off note, explicit hour-convention radios), retire/delete confirms, `QualityExplorer` (one definition or two side by side), route wired, 12 component tests written. Fixed during review: a cleared hour convention on a draft is now sent as an explicit `null` (it was silently kept); the retire confirmation now states only what `retire_target` verifiably does. Deferred: `as_of` input in the explorer (needs a timezone-safe date-time helper). | pure VERIFIED; screens UNVERIFIED (syntax-parse only) |
| 2026-10-27 | F8 Training runs | Pure logic **verified** (`lib/training.ts`: request-form parsing with the backend's exact EvalOverrides/window bounds, blank = server default, polling decision, friendly wording for the two expected 409s, outcome/duration text; 10 new tests, three rules mutation-tested; core now 128, tsc strict clean). `TrainingRunsPage` (filters in URL, `status_filter`, polls every 5 s only while a run is QUEUED/RUNNING), `TrainingRequestDialog` (approved targets only, advanced settings collapsed), route wired, 10 component tests written. | pure VERIFIED; screens UNVERIFIED (syntax-parse only) |
| 2026-10-27 | F7 Models screen | Pure logic **verified** (`lib/models.ts`: action availability mirroring `registry_service`, evaluation view model with dashes for gaps, parser for the server's flat "Acceptance criteria not met" 409 message, reject-reason rule; 12 new tests, two rules mutation-tested; core now 118, tsc strict clean). `ModelsPage` (filters in URL, `status_filter`/`pbs_id`), `ModelDetailDialog`, `PromoteDialog` (five empty required inputs), roll back / reject via `ConfirmDialog`, route wired, 10 component tests written. Also fixed `Dialog` to use a unique `useId` title id (several dialogs on one page shared `dialog-title`). | pure VERIFIED; screens UNVERIFIED (syntax-parse only) |
| 2026-10-20 | F6 Reports | Pure logic **verified** (9 new tests; core now 106, tsc strict clean). Four report tabs, status filter, shared table/CSV columns, export of visible rows, 6 component tests written | pure VERIFIED; screens UNVERIFIED |
| 2026-10-19 | F5 Entry review & workflow | Pure logic **verified** (9 new tests; core now 97, tsc strict clean). Review table with filters, action dialog (reason / corrected values), bulk actions with per-item results, revision timeline, 8 component tests written | pure VERIFIED; screens UNVERIFIED |
| 2026-10-17 | F4 Hourly entry grid | Pure grid model **verified** (13 new tests; whole core now 88 tests, tsc strict clean). Page, table, result panel and component tests written | pure VERIFIED; page UNVERIFIED |
| 2026-10-15 | F3 Master data | Pure: `geo` (lat/lon + GeoJSON polygon checks), `assignments.previewReassignment` (backend test cases ported) — **verified**. Screens: generic `CrudPage` + Zones, Feeders, Grids, PBS, Assignments (+ reassign preview) written; 6 Vitest tests for the CRUD pattern written | pure VERIFIED; screens UNVERIFIED |

Verified state at this point: **266 core tests passing, `tsc` strict clean** on the pure core (`npm run typecheck:core` / `test:core`).
Everything importing React/TanStack/RHF/Zod remains uncompiled until Stage F0 is run on a networked machine.

Next up: the remaining F14 items (E2E, axe, coverage audit) and B5; F13 is written, unverified. Run F0 first if you can — it will surface the first batch of compile errors while the amount of unverified code is still manageable.

### 2026-11-25 - Pipeline status: scheduled drift monitoring card (C7-3)
`lib/driftMonitoring.ts` (pure view model, `node:test`) and a `DriftCard` on the Pipeline status page. The check state (never run / ok / stale / failed) is shown separately from findings; only a finding with severity exactly `warning` raises an advisory warning; unknown statuses/severities and malformed rows are quiet or dropped; a server without the `drift` section shows "unavailable". Core tests 305/305, strict tsc clean. Component tests (8 new in `PipelineStatusPage.test.tsx`) written, NOT run.

## Task 7 (Operational Time and TOU stream) - frontend integration, 2026-12-03 - PARTIAL

Pure logic VERIFIED here (node:test 323/323, strict `tsc -p tsconfig.lib.json` clean): `lib/operationalTime.ts` (hour state from the server's schedule, late-hour count, late-reason rule mirroring the server, bulk body, opening-time label in the schedule's timezone), `mergeBulk` late counts, revision timeline late fields. React code WRITTEN, never compiled with its packages, Vitest not run (no registry here): grid reads `GET /operational-time/effective` (refresh every 60 s), closes hours that have not ended with a tooltip, marks late hours, asks for a reason before saving late values and sends it request-level; freezes with an explanation when no schedule applies or the schedule is not the supported hour profile; CSV import has an optional late reason; history shows "Late entry" and the server receive time; new `/admin/schedules` (schedules:read, writes need schedules:manage): versions (read-only), PBS assignments, add / change (with reason) / assign-to-all-without-schedule / delete-not-yet-started. Component tests updated and added (EntryGridPage, ImportDialog, SchedulesPage). NOT built: TOU admin screens (bands editor, activation, holidays, TOU assignments), `period_start_at` input, period-aware reports (Task 8).
