# Bangladesh Power Monitoring System

Status: backend phases 1-10 and frontend stages F1-F12 are written. **Large parts have never been executed against their real
dependencies** (PostgreSQL migrations/integration tests, the React app compiled with its npm packages): see stage F0 in
`docs/frontend_implementation_plan.md` and the "Verification status" notes. Demand forecasting cannot be used for real until the
business approves a demand definition. See `CLAUDE.md`, `docs/implementation-plan.md`, `docs/architecture.md`.

## Backend quick start (PowerShell)
```powershell
$env:DB_PASSWORD = "<choose a password>"
docker compose up -d db
cd backend
uv sync
Copy-Item ..\.env.example .env   # then edit SECRET_KEY and DATABASE_URL password
uv run uvicorn app.main:app --reload
uv run pytest
```
Integration tests need `TEST_DATABASE_URL` pointing at a PostgreSQL with `postgis` and `btree_gist`.
Creating extensions requires sufficient privileges; if unavailable, `/health/ready` returns 503 and lists what is missing.

## Ubuntu / WSL2 (testing)
Complete setup, the automated gate (`./verify-all.sh`) and the manual test plan: `docs/wsl2-ubuntu-setup-and-testing-manual.md`.
`./verify-all.sh --preflight` checks the machine first; `./verify-all.sh --unit-only` is the quick first run.

## Frontend quick start
```powershell
cd frontend
npm install                  # first time: commit the generated package-lock.json (CI uses npm ci)
npm run dev                  # http://localhost:5173, proxies /api to http://localhost:8000
npm run typecheck ; npm run lint ; npm test
```
Details, scripts and environment variables: `frontend/README.md`. Who sees which screen: `docs/screen-permissions.md`. Deployment: `docs/deployment.md`.
