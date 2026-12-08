# Development plan (from the 2026-11-26 master prompt)

Constraint: the authoring environment can run only pure logic (node:test, stand-in Python runner). PostgreSQL, pytest, ruff, mypy, npm install, Vitest, Playwright, Docker, CI and browser checks must be run by the user and pasted back. Every item below therefore ends **WRITTEN** here and becomes **VERIFIED** only after pasted output.

| Order | Work | Depends on | Blocker / decision needed |
|---|---|---|---|
| 0 | Inventory, plan, backlog classes (this change) | - | - |
| 1 | Re-run quality gates: apply mypy-fixes.patch, `ruff check --fix`, `ruff format` (review diff), pytest, frontend gate | user machine | user pastes output |
| 2 | C10 loss_mw: migration 0018, ORM/schemas/bulk/CSV/grid/reports, new target-definition version | decisions Q1, Q2 | Q1 granularity (per feeder-hour, summed to PBS?); Q2 is `demand_mw` derived/read-only or still enterable; Q3 historical rows: loss NULL vs 0 |
| 3 | G2 overview endpoint (+ frontend switch) | - | none |
| 4 | D4 `anomalies:review` permission (new migration, never edit 0007) | - | decide which roles get it |
| 5 | B7, B9, C8, G1, G3, F8, D2, C3 (interface), E1 (interface) | 1-4 | B9 changes the one-role contract; confirm |
| 6 | Playwright six flows against seeded stack | seed_demo run | user runs seed + browsers |
| 7-10 | Infra runs, a11y manual, coverage, CI | user machine | user runs |

Rules kept: no blanket suppressions, no test deletion, new permission seeds only in new migrations, intervals stay NULL unless published, no accuracy claims.
