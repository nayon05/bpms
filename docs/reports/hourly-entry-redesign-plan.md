# Hourly entry redesign: plan (HE-1)

Status: **steps 1-5 IMPLEMENTED and VERIFIED** (2026-12-11/12, sections 11-15): backend, pure frontend logic, the page, the Missing data Enter link, and a Playwright spec driving the page in a real browser against the API on `bpms_test`. Not yet tried by the owner on dev `bpms` (no operational schedules are assigned there). No migration.
Mockup (sample data, nothing saves): https://claude.ai/artifact/5TCUAPbTpbsc23BPVfHZ3f. The mockup predates decision 6 below
(it still shows a PBS operator every Grid at once); this document wins where they differ.

## 1. Owner decisions (2026-12-11)

| # | Decision |
|---|----------|
| 1 | Transpose the form: one row per feeder x period, grouped Grid -> Feeder; every measure in its own column (received from grid, local generation, load shed, loss) and demand shown read-only, previewed in the browser and derived by the server (DEM-1). Replaces today's "one measure at a time, feeders x hours" grid. |
| 2 | Filters cascade: Zone -> PBS -> Grid -> Feeder, then date, period range and status. A PBS user never sees Zone; the PBS comes from the account. |
| 3 | REB operators (and Super Admins) may enter for several PBS on one page (R1-A1, migration 0042: REB_OPERATOR has `entries:write` and `entries:submit`, never approves). |
| 4 | Long pages are bounded: sections collapsed when more than one PBS is shown, start on the latest ended period, 25 feeders per Grid page, at most 1,000 rows drawn, a "Needs entry" status filter offered (not on by default). |
| 5 | REB / Super Admin: **one Zone at a time is required** (no "All zones"); PBS is optional ("All PBS in this zone" or one). Reports -> Missing data gets an **Enter** link per row that opens Hourly entry already filtered. |
| 6 | PBS users (PBS operator, PBS admin): **one Grid at a time is required** (no "All grids"). |
| 7 | REB / Super Admin with "All PBS in this zone" keep the collapsed multi-PBS view; no Grid is required for them. |
| 8 | REB / Super Admin choose the time as one clock hour (for example 11:00 or 12:00) or a range of hours, and may choose one PBS of the Zone. |

## 2. Page by role

Scope always comes from the server (`Scope`, CLAUDE.md section 7); the filters only narrow it. A filter value the caller may not
read is ignored by the server, never trusted.

### REB operator, Super Admin (ALL scope)

- **Zone (required)**: first visit shows a "Choose a Zone to start" card and nothing is loaded. The last Zone is remembered per
  user on the device (`localStorage`, key includes the user id); it is re-checked against `/zones` on load.
- **PBS**: "All PBS in this zone" (default) or one PBS of that Zone (`/pbs?zone_id=`).
- **Grid**: optional, "All grids" or one, limited to Grids that feed the chosen PBS set on the date (derived from
  `/network-assignments?pbs_id&as_of`, never a PBS-Grid table, rule 2).
- **Feeder**: optional, limited by the choices above.
- Several PBS in view: one collapsible section per PBS (collapsed by default), each with a one-line summary and its own
  "Submit drafts (n)"; Grid sections inside, also collapsible. One PBS chosen: expanded.

### PBS operator, PBS admin (own PBS)

- **PBS**: read-only, from the account.
- **Grid (required, decision 6)**: no "All grids". The list holds the Grids that feed the user's PBS on the chosen date.
  - exactly one Grid: chosen automatically;
  - several: the page asks "Choose a Grid" (same pattern as the REB Zone card) and remembers the last Grid per user on the device,
    used only if it still feeds the PBS on that date;
  - a Grid that also feeds another PBS shows only this PBS's feeders (attribution by the assignment in force, rule 3/7).
- **Feeder**: optional within the Grid.
- No PBS or Grid sections to collapse (one Grid = one table); feeder paging still applies (25 per page).
- Moving between Grids with unsaved edits asks first (today's `pendingChange` guard), as does changing the date.

### Report viewers

No change: no Hourly entry page. In Missing data they see no Enter column.

## 3. Common behaviour

- **Rows**: feeder x period of the operational day under the feeder's PBS schedule (`/operational-time/effective?pbs_id&on`,
  one call per PBS in view). Periods may be 15, 30 or 60 minutes (GATE-1); the "Period from / to" filter is in Asia/Dhaka clock
  time and selects periods whose start falls in the range; labels are the server's.
- **Defaults**: the latest ended period of the chosen date (today); "Latest ended period" and "Whole day" buttons.
- **Status filter**: All, Needs entry (ended periods with no value, plus drafts), Not entered, Draft, Submitted, Approved, Not open yet.
- **Cells**: four measure inputs; locked (read-only) when the period is not open or the entry is past DRAFT; loss defaults to 0 on
  new rows (as today); invalid values are marked per cell with an accessible error; demand preview = sum of the four, "—" when
  any is missing or invalid (the server is authoritative; it never receives `demand_mw`).
- **Late rows**: one late reason (10 to 200 characters) for the save, as today; asked only when edited rows are late.
- **Save**: every edited row in the filters, including rows in collapsed sections or other feeder pages, sent through
  `PUT /entries/bulk` in sequential chunks of `bulk_entry_max_items` (from `/meta`), the same reason on every chunk; per-row
  results (`created | updated | unchanged | rejected`) shown in the save summary as today. A version conflict (409) on a row
  leaves that row's edit in place and says who changed it.
- **Submit**: "Submit drafts in view" (open sections only) and per-PBS "Submit drafts"; disabled while edits are unsaved; one
  transition per entry as today's "Submit day".
- **Limits**: 25 feeders per Grid page; a section that would take the screen past 1,000 drawn rows is not drawn and says why.
  Both are page constants first; move them to `/meta` only if the owner wants them configurable.
- **Pinned toolbar**: summary (Zone/PBS in view, periods, rows drawn of the limit), Save, Discard, Import CSV, Submit; for REB a
  "Jump to" list of open PBS sections.
- **States**: loading, empty, error, stale and unauthorized per section (CLAUDE.md section 11); schedule missing is shown per
  PBS (`operational_schedule_missing`), not as a page error.

## 4. Missing data -> Enter link

- New "Action" column in Reports -> Missing data, shown only when the caller holds `entries:write`; rows are already scope-filtered.
- Link (as built in step 2): `/entries/enter?pbs=<id>&grid=<id>&feeder=<id>&date=<YYYY-MM-DD>&from=<hour>&to=<hour>&status=NEEDS`;
  from/to are the clock hours of the first and last missing period (a range may wrap past midnight). The Missing data row has no
  Zone, so the page takes the Zone from the PBS. Hourly entry reads these as initial filters, validates each against the lists it loads and drops any
  it cannot use (a PBS user's `zone`/`pbs` are ignored: the account decides). The URL carries filters only, never values.
- A date other than today opens normally; future periods stay locked.

## 5. Backend changes (no migration)

1. `GET /entries` gains optional `grid_id` and `zone_id` filters (scope still applied in the repository with
   `readable_pbs_ids`; a feeder's Grid is `feeders.grid_id`, its Zone is the Zone of the PBS of the entry's assignment).
2. New read-only `GET /entries/summary?zone_id&pbs_id&grid_id&date&period_from&period_to` (`entries:read`): per PBS and per Grid
   counts of feeders, not entered, late, drafts, submitted/approved and not open yet, for the section headers. Computed from
   assignments in force + the PBS's schedule + entries; scope-filtered in the repository; REB callers must pass `zone_id`
   (422 otherwise) so every request is bounded by one Zone; PBS callers get their own PBS whatever they send.
3. Nothing changes in write rules: `POST/PATCH /entries`, `PUT /entries/bulk` and transitions keep their permission + scope checks,
   period availability, lateness, optimistic versions and D-03.
4. Regenerate the frontend contract and `docs/api-guide.md` entries.

## 6. Frontend changes

- `frontend/src/features/data-entry/EntryGridPage.tsx` and `EntryGridTable.tsx` rewritten for the transposed layout; pure logic
  (row building, Needs-entry filter, demand preview, paging, row ceiling, chunking, URL filter parsing) in `frontend/src/lib/`
  with `test:core` tests; component tests in vitest.
- `ImportDialog` unchanged in format (CSV already carries every measure); it refreshes the view after import.
- `SaveSummaryPanel` labels rows "feeder, period" instead of column numbers.
- Reports -> Missing data: Action column + link builder (`lib/reports.ts`), tested.
- Remove the "one measure at a time" selector and its help text.

## 7. Tests

- Backend integration (`bpms_test` only): summary counts against fixtures with several PBS, Grids shared across PBS and Zones, a
  mid-day reassignment (attribution at measurement time), 30-minute and 60-minute schedules, a PBS without a schedule; scope:
  PBS user cannot read another PBS via `pbs_id`/`grid_id`/`zone_id`, REB without `zone_id` gets 422, report viewer with grants sees
  only granted PBS; `grid_id`/`zone_id` filters on `/entries`.
- Frontend: role variants (REB needs Zone, PBS user needs Grid, auto-choice of a single Grid), cascade resets, unsaved-change
  guard, edits survive collapse and paging, save chunking with a late reason, 409 handling, Enter-link parsing with bad values.
- Playwright: REB operator enters in two PBS of one Zone and submits; PBS operator picks a Grid, enters, submits; Enter link
  from Missing data lands on the right rows.

## 8. Documentation to update with the code

Role manuals (`reb-operator.md`, `pbs-operator.md`, `pbs-admin.md`, `super-admin.md`; `npm run check:manuals`),
`docs/api-guide.md`, `docs/architecture.md` (entry screen), `docs/backlog.md`, CLAUDE.md section 10/11 if a command or rule changes.

## 9. Order of work

1. Backend filters + summary endpoint with integration tests.
2. Pure frontend logic with `test:core` tests.
3. Page rework (PBS user Grid-first, then REB Zone + sections), vitest.
4. Missing data Enter link.
5. Manuals, docs, Playwright; full suites; report real results.

## 10. Not in scope / open

- Dev `bpms` has no operational schedule assignments: every entry write there is refused until a Super Admin assigns them
  (backlog #2); the redesign does not change that.
- No change to approval, correction or locking screens (Entry review).

## 11. Step 1 result (2026-12-11)

- `GET /entries/summary` (`app/features/data_entry/router.py`, service `entry_summary`, pure rules `summary_logic.py`,
  queries in `repository.py`, schemas `Summary*Out` / `EntrySummaryOut`). The time is chosen as Asia/Dhaka clock hours
  `hour_from` / `hour_to` (0-23): one bound alone selects that hour (decision 8: "11:00"), from > to wraps past midnight, none =
  the whole operational day. A period is selected when its start falls in a chosen hour, so one hour is 1, 2 or 4 periods on a
  60-, 30- or 15-minute schedule. The response also carries each PBS's selected periods with their state, so the page needs no
  separate `/operational-time/effective` call per PBS.
- `GET /entries` gains `grid_id` and `zone_id` (narrowing only, inside the scope).
- Not done here (deliberately): a "this Grid also feeds another PBS" marker. Showing it to a PBS user would reveal another PBS's
  assignment; decide in step 3 whether only ALL-scope accounts get it.
- Tests: `tests/unit/test_entry_summary_logic.py` (11), `tests/integration/test_entry_summary_api.py` (7: Zone required,
  per-PBS schedules 60 and 30 minutes, missing schedule, PBS/Grid/feeder filters, wrap-around hours, PBS-operator scope,
  authentication, list filters). Two guard tests extended deliberately: the clock-reader list in
  `tests/unit/test_entry_reason_order.py` (the summary reads the clock once, outside loops, now asserted) and the operational
  objects allow-list in `tests/unit/test_operational_schedule_migrations.py`.
- Checks run: `ruff format --check`, `ruff check`, `mypy app` (243 files), `export_frontend_contract --check`, `db_grants --check`,
  frontend `check:contract`: clean. Full backend suite on `bpms_test`: 2165 passed, 0 failed (`test_least_privilege_role.py`
  deselected: needs the `postgres` admin login).

## 12. Step 2 result (2026-12-12)

- `frontend/src/lib/entryRows.ts` (pure, no React, no clock) with `entryRows.test.ts` (15 tests): status filter ("Needs entry" =
  ended without a value, or a draft; "Approved or later" = APPROVED, CORRECTED, LOCKED); rows per feeder x period in day order
  (feeder named once; a SUPERSEDED period only when it holds an entry; an unknown status throws, never guessed); a per-row edit
  overlay keeping only differences (survives collapsing, paging and refetches; stale edits on rows that left DRAFT are not
  shown); an exact demand preview in thousandths (null when a value is missing or invalid; a new row's blank loss previews as
  the server's default 0); bulk items by `period_start_at` with only changed fields (never `demand_mw`); lateness at save time
  strictly after the deadline from a server-corrected clock; edits kept only for rejected rows; section count labels; feeder
  pages of 25; the 1,000-row ceiling; the latest ended hour default; URL filters (malformed values dropped); the Missing data
  Enter link; remembered Zone/Grid used only while still offered, a single option chosen automatically.
- API client: `api.entries.summary` and the `EntrySummary*` types (`src/api/types.ts`), covered in `endpoints.test.ts`.
- Checks run: `typecheck`, `lint`, `test:core` 467 passed, `test:ui` 47 files / 396 passed, `check:contract`, `check:docs`.

## 13. Step 3 result (2026-12-12)

- `EntryGridPage.tsx` rewritten; `PbsEntrySection.tsx` (one PBS: header with counts and "Submit drafts (n)", Grid sections,
  entries loaded only while open) and `EntryRowsTable.tsx` (feeder x period rows, four measures, calculated demand) are new;
  the old `EntryGridTable.tsx` is deleted; `SaveSummaryPanel.tsx` now names rows ("F1, 10:00").
- REB / Super Admin (ALL scope): Zone required ("Choose a Zone to start"; remembered per user on the device; a Missing data
  link's PBS gives the Zone); "All PBS in this zone" or one PBS; several PBS start collapsed, one PBS opens with its Grids;
  Collapse all, Jump to; one summary call per Zone, entries per PBS only when opened.
- PBS users: PBS from the account, Grid required (a single Grid is chosen for them, several ask "Choose a Grid to start",
  remembered while it still feeds the PBS).
- Time: "Hour" (one clock hour, default the latest ended hour) and "Up to hour" for a range, or "Whole day".
- Deliberate change from section 2: unsaved edits are KEPT when the PBS, Grid, feeder, hours or status change (they stay valid
  for the same operational date and are all saved together; the toolbar shows "n unsaved (m not shown)"). Only a date change,
  a Zone change and leaving the page ask before discarding.
- Remembered choices go through `lib/uiPreference.ts` (positive integer ids only) because feature files may not touch browser
  storage (`lib/stateAudit.test.ts`, unchanged).
- Not done here: the "also feeds another PBS" marker (section 11) and the Missing data Enter column (step 4). Paste from a
  spreadsheet works across the four measures and down the rows of one Grid table.
- Manuals: the Hourly entry sections of `pbs-operator.md`, `pbs-admin.md` (Grid-first), `reb-operator.md`, `super-admin.md`
  (Zone-first) rewritten; heading "Submitting the day for approval" is now "Submitting for approval" (section id updated in
  `tests/unit/test_help_manuals.py` and `tests/integration/test_help_api.py`, same assertions).
- Checks run: frontend `typecheck`, `typecheck:e2e`, `lint`, `test:core` 470 passed, `test:ui` 47 files / 398 passed (the page's
  test file replaced: 19 tests for the new page), `build`, bundle 159.8 kB of 250 kB, `check:contract`, `check:docs`
  (manuals in step); backend `ruff format --check`, `ruff check`, help-manual tests 40 passed.

## 14. Step 4 result (2026-12-12)

- Reports, Missing data: an **Action** column with an **Enter** link per row (`features/reports/ReportsPage.tsx`,
  `MISSING_ENTER_COLUMN`), shown only when the account holds `entries:write`; report viewers see the same rows without it. The
  link is `lib/entryRows.enterLinkFor` (section 4); the CSV export keeps the report's own columns.
- Manuals: the Missing data line of the report table in `pbs-operator.md`, `pbs-admin.md`, `reb-operator.md`, `super-admin.md`
  names the Enter link.
- Tests: `ReportsPage.test.tsx` +2 (operator gets the link with the exact address; a viewer gets no Action column).
- Checks run: `typecheck`, `lint`, `test:core` 470 passed, `test:ui` 47 files / 400 passed, `build`, bundle 159.9 kB of 250 kB,
  `check:docs` (manuals in step), help-manual tests 40 passed.

## 15. Step 5 result (2026-12-12)

- `frontend/e2e/tests/hourly-entry.spec.ts` (4 tests, serial). It builds its own network through the API (Zone, PBS A and B, one
  Grid feeding both, feeders F1/F2 on A and F3 on B, all from yesterday in Asia/Dhaka, and the seeded STANDARD-60-BEGINNING v1
  schedule for both PBS from yesterday, allowed because neither has entries), then:
  1. PBS operator of A: no Zone select, PBS read-only, the only Grid chosen, B's feeder absent; types 120/80/10/5 and sees
     demand 215.000; Save is disabled until the late reason is given; after saving the API shows DRAFT, demand 215.000 (server
     derived), late; Submit drafts in view submits it and the row turns read-only.
  2. REB operator: picks the Zone; both PBS start collapsed, A's chip shows "1 submitted"; opens B and its Grid, enters F3
     (demand 43.000), saves with a reason and submits with B's own button; the API shows SUBMITTED with the REB operator as
     submitter.
  3. Reports, Missing data for yesterday: the Enter link of A/F2 opens Hourly entry with Needs entry and F2's hours only.
  4. axe (WCAG 2.1 A/AA, contrast included) on the entry page: no violations.
- Run (assistant, 2026-12-12): API on :8010 against `bpms_test` (Alembic 0042), Vite on :5180, a throwaway super administrator
  with a random password kept outside the repository and deleted afterwards. First attempt: the spec navigated before sign-in
  finished (fixed: wait for the signed-in shell, as `help.spec.ts` does). Then `hourly-entry` 4 passed; the whole suite 32
  passed, 2 skipped (the expiry tests, which need a 1-minute token setting). The rows it creates stay in `bpms_test` (entries
  cannot be deleted): empty it before the next backend integration run.
