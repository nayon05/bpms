# DEM-1: derived, read-only `demand_mw` (2026-12-10)

Decisions: DEM-1 (`docs/decisions.md`, 2026-12-09) and the owner's sub-decisions of 2026-12-10:
DEM-1a (editing a component of an ENTERED row switches it to DERIVED; the typed value stays in the revisions) and
DEM-1b (the reports' entered-demand columns count ENTERED rows only).

## What was wrong before
* `demand_mw` was accepted from clients on create, update, bulk and CORRECT. The only guard was `ALLOW_DEMAND_ENTRY`, which defaulted to **true**.
* Nothing computed demand per entry. Only the reports computed the official 4-term demand.
* No column recorded whether a value was typed or computed, so history could not be told apart from new data.

## Design (option A: migration)
Migration `0037_entry_demand_source`:
* `hourly_power_entries.demand_source` is `varchar(8)`, NOT NULL, with a CHECK limiting it to ENTERED or DERIVED.
  * Existing rows read ENTERED through a catalogue-only `ADD COLUMN ... DEFAULT`: no row is rewritten, no trigger fires, and `updated_at` and `demand_mw` are untouched.
  * The default then becomes DERIVED.
* `hourly_power_entry_revisions.demand_source` gets the same treatment. All old revisions read ENTERED, and the append-only table is never UPDATEd.
* Trigger `trg_entries_demand_derive` (BEFORE INSERT OR UPDATE) is the only place the formula lives for stored entries:
  * **Formula:** `demand_mw = local_generation_mw + received_from_grid_mw + loadshed_mw + loss_mw`. SQL NULL arithmetic gives NULL when any part is missing.
  * **INSERT of a DERIVED row:** a written `demand_mw` is refused.
  * **INSERT of an ENTERED row:** kept as given. Only fixtures and the demo seed do this, because they model history.
  * **UPDATE:** writing `demand_mw` or `demand_source` directly is refused. A component change on an ENTERED row switches it to DERIVED (DEM-1a). A DERIVED row is recomputed on every update, so partial updates cannot leave a stale value.
  * **Trigger order:** the name sorts before `trg_entry_state_guard`, so the guard checks the final values.
* The revision trigger also copies `demand_source`.
* **Downgrade** refuses while any DERIVED entry or revision exists. Otherwise it restores 0025's revision function; a test checks the restored text is identical to 0025's.

Option B (no migration) was rejected: it could only guess which values are history, by `created_at` or by "the value happens to equal the sum", and the as-of ML extract, which reads revisions, could not tell them apart at all.

## Code changes
* **Backend**
  * `EntryValues` refuses any `demand_mw` key, even null, with 422 `demand_mw_derived`. This covers create, update, bulk and CORRECT.
  * `EntryOut` and `RevisionOut` expose `demand_source`.
  * `workflow.VALUE_FIELDS` holds the four components only.
  * `service._values` no longer takes settings.
  * `allow_demand_entry` is removed from settings, `/meta` and its schema. An old `ALLOW_DEMAND_ENTRY` line in `.env` is ignored.
  * Reports: `FEEDER_HOURS_SQL` uses demand only from ENTERED rows (DEM-1b), and the warning and export notes are updated.
  * The demo seed inserts ENTERED.
* **Frontend**
  * `WRITABLE_FIELDS` and `isWritableField` are new.
  * Demand is never sent: bulk build, correction, import.
  * Demand cannot be typed or pasted.
  * The grid shows demand read-only with an explanation, and marks ENTERED values: "entered (historical)" in the label, italic.
  * The correction dialog shows the current demand and its source.
  * The revision history shows "(entered)" and "(calculated)" on demand changes.
  * The review table marks "(entered)".
  * CSV import refuses demand values; a blank or absent demand column is fine. The template no longer has a demand column.
  * The policy and `Meta` types lose `allow_demand_entry`.

## Tests
* **New, `tests/integration/test_demand_derived.py` (20 tests):**
  * all four components give the sum
  * each component missing gives NULL (parametrized ×4), and several missing give NULL
  * omitted loss uses the C10 default 0
  * a written demand is refused on insert
  * every component change recomputes; a partial update or a cleared component leaves nothing stale
  * direct writes of demand or source are refused
  * ENTERED rows survive status changes
  * DEM-1a: an edit switches the row to DERIVED, and the revisions keep 12 ENTERED and then 216 DERIVED
  * revisions carry the source
  * API: create returns the derived demand; `demand_mw` (value or null) is refused on create, update, bulk and CORRECT; update and bulk recompute; a CORRECT on history switches to DERIVED; DEM-1b report columns
  * migration 0036 → 0037: no row rewritten (`updated_at` included), labels ENTERED, no revisions added, default DERIVED, downgrade round-trip, downgrade refused once a DERIVED row exists
* **Adapted, because `demand_mw` can no longer be written:**
  * `test_constraints.py` (revisions, state guard, revision timestamps) and `test_entries_api.py` / `test_entry_operational_time.py` / `test_reports_api.py` (the "value to edit") now use a component. They assert the same behaviour.
  * `test_demand_entry_can_be_disabled` was removed: its subject no longer exists, and `test_demand_derived.py` replaces it.
  * The `/meta` tests assert the field is gone.
  * Fixture `seed.entry` adds `demand_source='ENTERED'` when it inserts a typed demand, and only where the column exists, because the migration tests run below 0037.
* **Frontend:**
  * policy, validation, grid, import and review tests were rewritten for read-only demand.
  * new grid page tests: demand is read-only, the entered marker shows, and nothing is sent.
  * new timeline test: demand changes show their sources.

## Commands and results (all run by the assistant, WSL2, PostgreSQL 16.16 on port 5434)
| Command | Result |
|---|---|
| `uv run pytest tests/integration/test_demand_derived.py -q` (bpms_test) | 20 passed |
| `uv run pytest -q --deselect tests/integration/test_least_privilege_role.py` (bpms_test) | 1467 passed, 0 failed, 23 deselected |
| `uv run ruff check .` | 136 findings, the same count as before the change; none in the new files |
| `uv run mypy app` | 10 errors in 3 files, all pre-existing (unchanged count) |
| `python -m scripts.export_frontend_contract --check` / `db_grants --check` | up to date |
| `npm run typecheck` / `npm run lint` | clean |
| `npm run test:core` | 386 passed, 1 failed (the known `.gitignore` / `playwright-report/` test, already failing in HEAD) |
| `npm run test:ui` | 37 files, 290 passed |
| `npm run build` / `check:bundle` / `check:contract` / `check:docs` | ok; 151.3 kB gzip initial load (budget 250 kB) |
| dev `bpms`: `alembic upgrade head` as owner | 0036 → 0037 |
| dev `bpms`: `db_grants --verify` | least-privilege role verified (password untouched: `APP_DB_PASSWORD` unset) |
| dev `bpms`: aggregate check | 9,851 entries ENTERED, 9,851 with demand; 9,851 revisions ENTERED; no DERIVED; trigger present |

## Not verified / limitations
* Not clicked through in a browser.
* ~~A target spec `COLUMN demand_mw` trains on entered history mixed with derived new data.~~ RESOLVED 2026-12-10 (DEM-1c/DEM-1d): no target may read `demand_mw` (refused on create, edit, approval, training and every dataset build); the DEMO target (dev id 2) now uses the official LINEAR DERIVED formula and `OFFICIAL-demand` (dev id 3) exists as a DRAFT awaiting SUPER_ADMIN approval.
* `null_demand` in the data-quality report counts NULL `demand_mw` of any source; for DERIVED rows that means a component is missing.
* ~~The anomaly scan still scans `demand_mw`.~~ RESOLVED 2026-12-10 (ANOM-1, migration 0038): `demand_mw` is not scanned, `loss_mw` is, and zero runs of load shed and loss are not FLAT_RUNs.
* A historical DRAFT whose only value is a typed demand can no longer be submitted ("Enter at least one MW value"), because demand is not a writable measurement any more. CHECKED on dev `bpms` (post-implementation audit, 2026-12-10): 142 DRAFT rows checked, 0 affected, 0 whose only value is demand.

## Follow-up 2026-12-10: targets and anomaly scan (DEM-1c, DEM-1d, ANOM-1)

**Outcome.** No target can read `demand_mw` any more. The official 4-component target exists as a DRAFT on dev. The DEMO target
uses the official formula. The anomaly scan covers loss instead of demand and ignores zero runs of load shed and loss. Nothing was
approved automatically and no measurement was changed.

**Where the rule is enforced** (`app/ml/target.check_no_mixed_demand`; `validate_spec` stays permissive so old rows can be read):
create and edit (via `check_semantics`, 422), approval (`forecasting/service.approve_target`, 422), the training gate
(`ml/gate.assert_trainable`, 409, at request time and again in the worker), data-quality exploration (422), and
`ml/dataset.build_series`, the single path for training, evaluation, scoring and data quality. ENTERED and DERIVED demand therefore
cannot meet in any dataset. The extraction SQL is unchanged; it reads `demand_mw`, but no target can consume it.

**Dev `bpms` changes (owner-approved 2026-12-10):**
- 0037 → 0038; `db_grants --verify` passed.
- `scripts/ml_targets.py official|demo --as-creator-of 2 --apply` acted as user 10:
  - created `OFFICIAL-demand` id 3 as a DRAFT;
  - edited DEMO id 2 (still a DRAFT) to DERIVED LINEAR.
- Both changes are audited (`cli:ml_targets`). Rerunning reports "unchanged".
- Entries: 9,851, all still ENTERED, 0 DERIVED.

**Remaining before official training:**
- A SUPER_ADMIN approves `OFFICIAL-demand` in the app (a different user from its creator only when `TARGET_APPROVAL_REQUIRE_DISTINCT_USER=true`; the default is false), with a sign-off note and HOUR_BEGINNING.
- Holiday coverage is declared (D-07).
- Loss values exist for the hours to be trained on.

**Files changed:**
- Backend code:
  - `app/ml/target.py`, `app/ml/gate.py`, `app/ml/dataset.py`, `app/ml/anomaly.py`, `app/ml/anomaly_scan.py`
  - `app/features/forecasting/service.py`, `app/features/anomalies/schemas.py`
  - `scripts/seed_demo.py`, new `scripts/ml_targets.py`
  - new `migrations/versions/0038_anomaly_loss_measure.py`
- Backend tests:
  - `tests/unit/test_ml_target_and_gate.py`, `test_ml_dataset.py`, `test_seed_demo.py`, `test_anomaly.py`, `test_anomaly_scan.py`, `test_anomaly_migration.py`
  - `tests/integration/test_forecast_api.py`, `test_worker_e2e.py`, `test_anomaly_scan.py`
  - new `tests/integration/test_mixed_demand_targets.py`, `test_ml_targets_script.py`, `test_anomaly_loss_migration.py`
- Frontend:
  - `src/lib/targetSpec.ts`, `src/lib/targets.ts`, `src/lib/anomalies.ts`
  - `src/features/forecasting/TargetFormDialog.tsx`, `ApproveTargetDialog.tsx`
  - tests: `src/lib/targetSpec.test.ts`, `targets.test.ts`, `anomalies.test.ts`, `src/features/forecasting/TargetsPage.test.tsx`
- Docs: `CLAUDE.md`, `docs/decisions.md`, `backlog.md`, `ml-pipeline.md`, `database-schema.md`, `api-guide.md`, `demo-data.md`, `business-rules.md`, this report.

**Tests run (assistant, WSL2, PostgreSQL 16.16, `bpms_test`):**

| Command | Result |
|---|---|
| `uv run pytest` (least-privilege module excluded) | 1491 passed, 1 failed: `test_target_definitions_api::test_data_quality_labels_experimental_and_requires_hour_convention`. It passed on 3 later runs (alone; after the 0038 migration test; full integration suite, 418 passed). The failure text was not captured, so the cause is unknown; it is treated as intermittent. |
| new integration files | 6 + 4 + 1 passed; anomaly scan 10 passed; migrations up/down/up passed |
| `npm run typecheck`, `npm run lint` | clean |
| `npm run test:core` | 389 passed, 1 failed (the known `.gitignore` / `playwright-report/` test) |
| `npm run test:ui` | 37 files, 292 passed |
| `check:contract` (npm and backend), `check:docs` | up to date |
| ruff on changed files | no new findings (pre-existing findings in `gate.py`, `forecasting/service.py`, `seed_demo.py` remain) |
| mypy on changed modules | no issues |

**Browser (headless Chromium 159 via Playwright):**
- **Stack:** API on :8765 and Vite on :5199, both on `bpms_test` only. Chromium's missing system library `libasound.so.2` was taken from the Ubuntu `libasound2t64` package, unpacked into the session scratchpad without root, and loaded through `LD_LIBRARY_PATH`. Nothing was installed system-wide.
- **Data:** a throwaway PBS, two feeders and three users. All of it, including their audit rows and refresh tokens, was purged afterwards. The empty-database tests passed again after the purge.
- **Verified (13 checks; all passed after fixing locators in the script, not the app):**
  - **Entry grid:** the demand view is read-only and explained; the historical row is marked "entered (historical)"; typing into demand changes nothing; saving the four components shows 215; submitting the day works.
  - **CSV import:** a demand column is refused with the reason and Import is disabled; components alone import, and demand reads 76.
  - **Review table:** "230.000 (entered)" before correction; plain 215 and 76; the approval works.
  - **Correction dialog:** no demand input; "Current demand: 230.000 (entered)". Correcting loss makes it 216, calculated (DEM-1a).
  - **Revision history:** "230.000 (entered) → 216.000 (calculated)".
  - **Target form:** the official preset fills the 4-component formula and never offers `demand_mw`.
  - **Data flags filter:** offers "Loss" and "Demand (older flags only)".
- **Not run:** the repository's own `e2e/` Playwright suite (it targets the compose stack and nginx).

## Pre-commit review 2026-12-10

- **Git:** 72 modified and 8 new files, all DEM-1 or its follow-up, plus `.gitignore` and the doc updates listed here. `git diff --check` is clean after removing a trailing blank line in `docs/backlog.md`. No secrets, dumps, screenshots or reports in the tree.
- **Doc correction:** the approver must differ from the creator only when `TARGET_APPROVAL_REQUIRE_DISTINCT_USER=true`; the default is false and it is not set in `backend/.env`. The earlier text said "a SUPER_ADMIN other than user 10" and is fixed in CLAUDE.md, ml-pipeline, backlog and this report.
- **Intermittent data-quality test:** 40 isolated runs, all passed, then the full suite: 1492 passed, 0 failed. Still NOT resolved, because the original failure output was never captured. The probable cause is environmental, and it predates this work:
  - The endpoint uses the API process's wall clock for `as_of`, while `recorded_at` comes from the database.
  - Measured today, the WSL2 clock stepped back 2.45 s and 2.50 s within 70 s.
  - Replaying the test with `as_of` 3 s in the past returns 0 rows, which makes the test fail.
  - A durable fix would take `as_of` from the database clock; that is a separate change.
- **Least-privilege module:** 22 errors, because the `postgres` admin login is refused. This is the same known credential issue as on 2026-12-09.
- **Frontend:** `repoHygiene.test.ts` needs `playwright-report/`, `test-results/` and `coverage/` in the root `.gitignore`; `playwright-report/` alone would not have been enough. All three were added. Results:
  - test:core 390/390, test:ui 292/292
  - typecheck and lint clean
  - build ok, 151.3 kB gzip
  - contract and docs checks up to date
- **E2E:** the compose stack ran on an isolated project and its own volume, and the project's suite passed 14 of 14. Containers, volumes, network and the two built images were removed afterwards, and the secrets lived only in deleted scratch files.
- **Dev `bpms` (read-only checks, no downgrade):**
  - at 0038
  - 9,851 entries and 9,851 revisions, all ENTERED, none changed since 2026-12-08
  - 17 anomaly flags intact (9 demand), and the check constraint includes `loss_mw`
  - targets 2 and 3 are DRAFT with no approval
  - 0 training runs, 0 model versions, 0 forecasts
