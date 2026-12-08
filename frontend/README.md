# Bangladesh Power Monitoring — frontend

React + TypeScript (strict) + Vite + React Router + TanStack Query/Table + React Hook Form + Zod + Tailwind + Recharts.
Plan and status: `../docs/frontend_implementation_plan.md`. API behaviour: `../docs/api-guide.md`.

## Setup
```bash
npm install
cp .env.example .env.local        # optional; by default the dev server proxies /api to http://localhost:8000 (no CORS setup needed)
npm run dev                       # http://localhost:5173
```

## Scripts
| Command | What it does |
|---------|--------------|
| `npm run typecheck` / `typecheck:core` | strict TypeScript for the whole app / for the pure core only |
| `npm run lint` | ESLint (type-aware rules, hooks, `consistent-type-imports`) |
| `npm run test:core` | `node:test` for pure logic and the API layer (`src/**/*.test.ts`) |
| `npm run test:ui` | Vitest + Testing Library component tests (`src/**/*.test.tsx`) |
| `npm run build` | typecheck then production build |
| `npm run gen:contract` / `check:contract` | write / verify `src/contract/generated.ts` from the backend rules |
| `OPENAPI_URL=… npm run gen:api` | generate `src/api/schema.d.ts` from the running backend |
| `npm run gen:docs` / `check:docs` | write / verify `../docs/screen-permissions.md` (screen-to-role matrix generated from the code) |
| `npm run check:bundle` | after `build`: fail when the initial JS+CSS exceeds the gzip budget (`--max-kb`, default 250) |

Requires **Node >= 22.18**: the pure-logic tests and the scripts run `.ts` files directly (native type stripping).

## Environment variables (all optional, all public once built)
| Variable | Meaning |
|----------|---------|
| `VITE_API_BASE_URL` | API base URL; unset means same origin `/api/v1` |
| `VITE_DEV_PROXY_TARGET` | dev-server proxy target for `/api` (default `http://localhost:8000`) |
| `VITE_MAP_TILE_URL`, `VITE_MAP_ATTRIBUTION` | map tile server and its attribution (default: public OpenStreetMap; see `../docs/deployment.md`) |
| `OPENAPI_URL` | used only by `npm run gen:api` |

## Test layers
| Layer | Command | Covers |
|-------|---------|--------|
| core | `npm run test:core` | pure logic and the API client (`src/lib`, `src/api`), no install needed beyond Node. Includes `stateAudit.test.ts`, a static audit that every data screen handles loading / empty / error / unauthorized / stale, and `repoHygiene.test.ts` for the test scaffolding |
| components | `npm run test:ui` | screens with a fake `Api`: states, permissions, forms (Vitest + Testing Library); `src/a11y.test.tsx` runs axe-core (vitest-axe) on the main screens |
| coverage | `npm run test:coverage` | v8 coverage of the component tests; a guide for finding untested screens, deliberately **not** a gate |
| end-to-end | `npm run e2e` | Playwright against a running stack: redirects, 401s, forced password change, axe-core in a real browser (including colour contrast). See `e2e/README.md` |

After pulling a version that changes `package.json` run `npm install` and commit the updated `package-lock.json`: `npm ci` (CI and the Docker build) refuses a lockfile that disagrees with it.

Screens and who sees them: `../docs/screen-permissions.md` (generated).

## Layout
`src/contract` generated backend rules (never edit) · `src/lib` pure logic (tested with `node:test`) · `src/api` HTTP client, endpoints, types ·
`src/components` shared UI · `src/features/<area>` screens · `src/app` providers and router · `src/hooks`.

## Rules of the road
* Rules live in the contract and `src/lib`; components stay thin. Add a pure helper + `node:test` first.
* Every data view uses `QueryState` (loading, empty, error, unauthorized, stale).
* Menus and guards are UX only; the server enforces permissions and PBS scope (cross-PBS is 404).
* Never show a missing value as 0; label unapproved/experimental data; no accuracy claims without sample sizes.
* Tokens: access token in memory, refresh token in `sessionStorage` (trade-off in `../docs/security.md`).

## Verification status
Verified by the user on 2026-11-07: typecheck, lint, 174 component tests, build and the production audit (see the plan's progress log). Written since and **not yet run**:
the axe-core component tests (`src/a11y.test.tsx`), the coverage configuration, the Playwright flows (`e2e/`), and the component tests added for the interval band, the
forced password change, live interval coverage and the two error states found by the state audit. Run `npm install` first (new dev dependencies), then
`npm run typecheck && npm run lint && npm test`, and `npm run typecheck:e2e`.
