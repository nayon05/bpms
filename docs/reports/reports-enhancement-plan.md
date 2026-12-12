# Reports enhancement: plan (REP-2)

Status: APPROVED by the owner 2026-12-12 (all five proposals in section 9, recorded in `docs/decisions.md` as REP-2-Q1..Q5).
All steps R-1a to R-7 done (sections 10 to 17).

## 1. What the Reports page does today

Page: `frontend/src/features/reports/ReportsPage.tsx` (route `/reports`, permission `reports:read`).
Backend: `backend/app/features/reports/` (router, service, repository, export, logic, tou_logic).

| Tab | Endpoint | Grouping / detail | Filters the API takes | Filters the page shows | Downloads |
|---|---|---|---|---|---|
| PBS / Grid / Zone | `GET /reports/{pbs,grids,zones}` | Hourly (31 days max), Daily (366), Monthly (731) | dates, statuses, ONE `pbs_id` / `grid_id` / `zone_id` of the same kind | dates, statuses, entity kind, detail | CSV of the visible page (browser); Excel and PDF of the whole report (server, 20,000 rows max, audited `reports.export`) |
| Time of use | `GET /reports/tou` | Whole period, by day, by month, by hour of day | dates, statuses, entity kind, `entity_id`, holiday revision | dates, statuses, entity kind, breakdown | CSV of the visible page only |
| Completeness | `GET /reports/completeness` | PBS, Grid or Zone (yesterday at the latest) | dates, statuses, `pbs_id` | dates, statuses, group by | CSV (the whole list, not paged) |
| Missing data | `GET /reports/missing-data` | feeder-day | dates, statuses, `pbs_id`, `feeder_id` | dates, statuses | CSV of the visible page; Enter link (HE-1) |
| Data quality | `GET /reports/data-quality` | PBS | dates, statuses, `pbs_id` | dates, statuses | CSV (the whole list) |

The gaps:

1. **The page cannot narrow by place.** The API takes one entity id, but the page never offers it. A REB user who wants one Zone or one PBS gets every row and has to page through them.
2. **No time-of-day filter.** You cannot ask for "evening hours 17:00 to 23:00 only" on any report.
3. **No feeder-level report.** Feeders are the unit of entry and of forecasting (GF-1), but the finest report level is PBS or Grid.
4. **No whole-period summary.** Daily and Monthly give one row per day or month. Only the Time of use tab has a whole-period view.
5. **Downloads are uneven.**
   - Only PBS / Grid / Zone has a full-report download (Excel/PDF).
   - Time of use and Missing data download only the visible page.
   - There is no full CSV anywhere.
   - The files don't record the filters used beyond dates and statuses.
6. **Filters are lost on reload.** They aren't in the URL, so a filtered report can't be bookmarked or sent as a link.

## 2. RBAC facts the plan must keep

**Who has `reports:read`:** all seven roles.

| Roles | Scope | What they can read |
|---|---|---|
| SUPER_ADMIN, REB_ADMIN, REB_OPERATOR | ALL | every PBS |
| REB_REPORT_VIEWER | GRANTED | only the PBS granted to them now; no home PBS |
| PBS_ADMIN, PBS_OPERATOR, PBS_REPORT_VIEWER | PBS | their own PBS |

**What the server already does:**
- The scope is applied first, in the repository: `feeder_hours(... pbs_ids)` and `_FD_CTE` use `scope.readable_pbs_ids` / `pbs_filter`.
- A client id outside the scope gets 404 (`restrict_pbs_id`, scoped `grids_repo.get_row` / `zones_repo.get`).

**Rules for every new filter:**
- Filters only narrow what the scope allows; they are never a source of scope.
- Every id the client sends is checked against the scope. One outside it gets 404, not an empty result, the same as today.
- Grid and Zone rows for a PBS-scope or GRANTED user already add up only the feeders of the PBS they can read. The page must say so ("Your PBS's feeders only"). The filters keep this rule.
- The lists that fill the filter selects come from the existing scoped lookups:
  - PBS users get their own Zone, the Grids feeding their PBS, and their feeders.
  - The selects narrow each other in the same way as on Entry review (`d29dcc6`).
- **Late-entry reasons** (section 5.4) are operator free text and today are visible only with `entries:read`. Any report that shows them needs `reports:read` AND `entries:read`. That leaves out REB_REPORT_VIEWER, which has no `entries:read`.
- **Exports** stay under `reports:read`, as G1 decided. Each one is audited with its kind, format, filters and row count. No new permission (see section 9, Q3).

## 3. Common filters (one set for every tab)

| Filter | Query parameter | Who sees it | Meaning |
|---|---|---|---|
| Zone | `zone_id` | ALL scope; GRANTED when its PBS are in more than one Zone | feeder-hours whose PBS (by the assignment at measurement time) is in this Zone |
| PBS | `pbs_id` | everyone except a PBS-scope user (fixed to their own PBS) | feeder-hours attributed to this PBS |
| Grid | `grid_id` | everyone | feeder-hours of feeders on this Grid (`feeders.grid_id`) |
| Feeder | `feeder_id` | everyone | this feeder only |
| Hour / Up to hour | `hour_from`, `hour_to` (0 to 23) | everyone | Asia/Dhaka clock hour of the period start; same rules as Entry review (none = whole day, one = that hour, from > to wraps past midnight) |

**Backend:**
- One pure `ReportFilter` value is checked once in the service (`_resolve_filter`: each id against the scope, 404 otherwise).
- It is applied in the two places that already turn entries into rows:
  - **`FEEDER_HOURS_SQL`**, used by the entity reports and Time of use. Add bound clauses on `e.feeder_id`, `e.pbs_id`, the PBS's zone and the feeder's grid, and `local_hour IN (...)` on the clock hour that is already computed.
  - **`_FD_CTE`**, used by Completeness, Missing data and Data quality. Same place filters. The hour window counts only periods whose start clock hour falls in the window. This changes `expected` too, so it comes after the place filters (step R-1b).
- The existing `pbs_id` / `grid_id` / `zone_id` / `entity_id` parameters keep their meaning (backward compatible). The new ones are added beside them.
- **`window_hours` moves to `app/shared/`.** It lives in `data_entry/summary_logic.py` today, and reports must not import from another feature. Data entry will import it from the shared module.
- `meta` echoes the filters actually applied (`filters: {zone_id, pbs_id, grid_id, feeder_id, hour_from, hour_to}`), and adds a warning when an hour window is set: "Averages, maxima and peak cover the selected hours only."

**Frontend:**
- **Extract `PlaceFilterFields`** (Zone / PBS / Grid / Feeder, narrowing each other) from `EntryReviewPage.tsx` into `components/forms/`. Entry review and Reports both use it.
- **Reuse `HourRangeFields`** (`components/forms/HourRangeFields.tsx`) as it is.
- **The filter card holds every filter:** dates, statuses, place, hours.
- **Filters live in the URL** (`useSearchParams`), so a filtered report can be bookmarked and shared.
- **Every filter change resets paging.** This is the same as today.
- **A "Clear filters" button** returns to the complete report.

## 4. New report levels and views

**4.1 Feeder level.**
- The "Report on" select gets **Feeder**, served by a new `GET /reports/feeders` (`_entity("feeder")`) with Hourly / Daily / Monthly.
- A feeder's row covers only the hours attributed to a PBS the user can read. A feeder that moved between PBS appears in each PBS's hours, never counted twice (GF-10 rule, already true in `feeder_hours`).
- Time of use also gets the feeder level.

**4.2 Whole-period summary.**
- Detail gets **Whole period**: one row per entity for the date range (Daily's limit, 366 days).
- Each row has, per measure, the average and the maximum, plus official demand average and the U-13 peak with its date and hour.
- Days, hours and entries counted, and complete / incomplete demand hours.
- Built on the same hourly layer as Daily, so it can't disagree with it.

**4.3 No sums of MW.** No totals row and no energy (MWh): MW are instantaneous (U-6). A summary shows averages and maxima only.

## 5. Downloads

**5.1 Full report, every tab.** `GET /reports/export` gains `kind`:

| `kind` | What it exports | Built by |
|---|---|---|
| `entity` | today's export | `entity_report` with one big page |
| `tou` | Time of use | `tou_report` with one big page |
| `completeness` | Completeness | `completeness_report` |
| `missing` | Missing data | `missing_report` with one big page |
| `quality` | Data quality | `data_quality_report` |

- Each export calls the same service function as the screen with one big page, as G1 does now. A file can never show a row the screen wouldn't.
- Each export takes every filter from section 3.

**5.2 Formats.** Add `format=csv` beside `xlsx` and `pdf`.

| Format | How it is built | Row limit |
|---|---|---|
| CSV | streamed from the server | 200,000 rows (Q4) |
| Excel | built in memory | 20,000 rows (the current limit) |
| PDF | built in memory | 5,000 rows |

- A PDF is for printing; a bigger one is refused with "use Excel or CSV".
- Any export over its limit is refused with a message naming the row count and asking to narrow the filters.
- Excel gets a second sheet, "About", with the meta lines.
- CSV keeps the formula-injection guard (`csvSafe`, ported to Python for the server CSV).

**5.3 What the file says.**
- Every file prints:
  - the period, statuses, eligibility policy version;
  - **the filters applied**, or "none: everything you may read";
  - the account's scope ("PBS P1 only" / "all PBS");
  - the generation time in Asia/Dhaka;
  - every `meta.warnings` line.
- The filename includes the kind and filters, for example `bpms-pbs-daily-zone-Z1-h17-23-2026-12-01-2026-12-07.xlsx`. Codes only, sanitised to `[A-Za-z0-9-]`.

**5.4 "Complete" and "filtered".**
- **Filtered:** the download buttons always export the report exactly as filtered on screen, every page.
- **Complete:** clear the filters, then download. The file header makes clear which one it is.
- "Download visible rows (CSV)" stays for the page on screen.

**5.5 Audit.** Every export writes `reports.export` with kind, format, grain, dates, statuses, filters and rows. It's a GET with a side effect only in the audit log, as today.

## 6. Optional later report (needs Q2)

**Late entries.**
- One row per PBS per day: entries made late, the share that were late, and the latest late reasons.
- Uses `is_late`, `late_reason`, `first_recorded_at` (Task 6).
- Needs `reports:read` + `entries:read` (section 2), so REB_REPORT_VIEWER would not see it.
- Built only if the owner wants it.

**Not planned without an owner definition:** loss %, load-shed %, or any other ratio metric. These are new business formulas (CLAUDE.md section 6) and are not invented here.

## 7. Order of work (each step its own commit, tested before the next)

| Step | What | Tests |
|---|---|---|
| R-1a | Backend place filters (zone/pbs/grid/feeder) on entity, TOU, completeness, missing, quality; `meta.filters`; `window_hours` to `app/shared` | integration on `bpms_test`: each filter for ALL, PBS and GRANTED scope; an out-of-scope id is 404 for each filter; a Zone filter on a Grid report counts only that Zone's PBS; a feeder that moved PBS stays attributed by date |
| R-1b | Backend hour window on all five; the completeness `expected` counts window periods only | integration: window, wrap past midnight, 15/30-minute grids (a 60-minute window = 4 or 2 periods), 422 for hour 24 / -1 |
| R-2 | Frontend filter card: `PlaceFilterFields` (extracted, Entry review switched to it), `HourRangeFields`, URL state, Clear filters, scope caption | vitest: Zone shown only for ALL/multi-zone GRANTED; PBS user has a fixed PBS and `zones.list` is never called; narrowing; params sent; URL round-trip; Entry review tests still pass unchanged |
| R-3 | Feeder level (`/reports/feeders`, TOU feeder) and the Whole period detail | unit + integration: summary rows agree with Daily (same average, max and peak); feeder scope |
| R-4 | Export for every kind, CSV streaming, limits, file header with filters and scope, "About" sheet, filename | unit (render functions: filters printed, missing values stay blank, formula guard); integration: each kind × format, scope, row limits, audit row content |
| R-5 | e2e `reports.spec.ts`: filter, download, PBS operator vs REB operator | Playwright on `bpms_test` (the HE-1 step 5 setup) |
| R-6 | Manuals (all seven roles: Reports section), `docs/api-guide.md`, `docs/architecture.md` reports section | `check:docs`, `check:manuals`, help tests |
| (R-7) | Late entries report, only if Q2 is yes | |

No migration is expected for R-1 to R-6. No database changes on dev `bpms`.

## 8. Risks

- **Query cost:**
  - The Zone/Grid filters add joins inside `FEEDER_HOURS_SQL`. Filter early, before the GROUP BY.
  - Measure on `bpms_test` with the demo volume.
  - Use the existing `(pbs_id, entry_date)` indexes. Add none without measuring.
- **Hour window on Daily/Monthly changes the meaning of "peak".** A peak inside a window isn't the U-13 day peak. Label it (Q1).
- **Memory of Excel/PDF exports.** Hence the per-format limits; CSV streams.
- **Shared component extraction touches Entry review.** Its tests must pass unchanged, except for imports.

## 9. Owner questions (answered 2026-12-12: every proposal accepted)

| Id | Question | Proposal (= the decision) |
|---|---|---|
| Q1 | With an hour window, Daily/Monthly "Peak demand" becomes the highest hour INSIDE the window. Keep it under a different label ("Highest in selected hours"), or hide peak when a window is set? | relabel, keep the date and hour |
| Q2 | Build the Late entries report (R-7)? It shows operator reasons, so only roles with `entries:read`. | yes, after R-6 |
| Q3 | Keep exports under `reports:read` (G1), or add a separate `reports:export` permission? | keep under `reports:read`; every export is audited |
| Q4 | Row limits: CSV 200,000, Excel 20,000, PDF 5,000? | as proposed |
| Q5 | Feeder-level reports visible to PBS report viewers (their own PBS's feeders)? | yes, same scope as today |

## 10. Step R-1a result (2026-12-12)

**What changed (backend only, no migration):**
- **Every report takes `zone_id`, `pbs_id`, `grid_id` and `feeder_id`:** the three entity reports, Time of use, Completeness, Missing data, Data quality and the export. They combine with AND.
- **One SQL fragment applies them** (`reports/repository._place_sql`, all values bound), in three places:
  - the feeder-hour layer `FEEDER_HOURS_SQL`, used by the entity reports and Time of use;
  - the coverage CTE `_FD_CTE`, used by Completeness, Missing data and Data quality;
  - `entry_stats`, used by Data quality.

  So a Grid report narrowed to a Zone counts only the feeder-hours of that Zone's PBS on each date, and a feeder that moved PBS stays attributed by date.
- **`service._resolve_place` checks every id against the caller's scope**, using the scoped lookups (PBS, Zone, Grid, Feeder). An id outside the scope, or unknown, is 404. This is new for a PBS id that doesn't exist and an ALL-scope account (it used to return an empty report), and for `missing-data?feeder_id=` outside the scope (it used to return an empty list).
- **The repository still applies the scope itself** (`scoped_pbs_ids`), so the filters can never widen it.
- **The older ids keep their meaning:**
  - `pbs_id` on `/reports/pbs`, `grid_id` on `/reports/grids` and `zone_id` on `/reports/zones` are now the same filters.
  - `entity_id` on Time of use and the export names the filter of the report's own entity. A different value in that filter is 422.
- **`meta.filters` echoes the filters** on every report. The export audit row records them (`new_values.filters`).
- **The filters stay plain route parameters, not a FastAPI dependency.** The route security audit (`tests/unit/test_route_security.py`) scans route parameters for client-supplied ids. A dependency hid the report routes from it, and the audit caught that.
- **Not done in this step:** the hour window, which is R-1b (section 11).

**Tests:** new `tests/integration/test_report_place_filters_api.py` (5 tests):
- every grouping with each filter, on Hourly, Daily and Monthly;
- Time of use, Completeness, Missing data and Data quality;
- a PBS report viewer: another Zone, PBS, Grid or feeder is 404, and a moved feeder shows only its own PBS's dates;
- a granted REB report viewer;
- the export audit row with its filters.

**Results:**

| Check | Result |
|---|---|
| `ruff format --check`, `ruff check`, `mypy app` | clean (413 files formatted, 243 type-checked) |
| frontend contract check | up to date |
| unit tests | 1559 passed |
| report integration files (six, 47 tests) | every test passed at least once |

The WSL clock was still jumping about 36 hours during the integration runs. Each failed run was a 401 "Invalid or expired token" or a KeyError on a rejected login, and passed on re-run. `test_report_viewer_access.py::test_only_a_super_admin_or_a_reb_admin_manages_grants` fails the same way on the committed code without this change. A clean full integration run still waits for the clock fix.

## 11. Step R-1b result (2026-12-12)

**What changed (backend only, no migration):**
- **Every report and the export take `hour_from` / `hour_to`** (0 to 23, 422 otherwise). The rule is Entry review's: the Asia/Dhaka clock hour of the period start; one bound alone = that hour; from > to wraps past midnight.
- **`window_hours` moved to `app/shared/hour_window.py`.** `data_entry/summary_logic` re-exports it, so data entry and its tests are unchanged.
- **Where the window applies:**
  - **Feeder-hour layer (entity reports, Time of use):** keeps only the clock hours in the window. Averages, maxima, hours reporting and the highest official demand cover those hours only.
  - **Coverage CTE (Completeness, Missing data):** counts only entries whose period starts in the window. A new last step computes `expected` as the periods 1..(the day's expected, after the U-5 cut) whose start clock hour is in the window; `expected_day` keeps the whole day. Missing data lists only the window's missing periods (`logic.periods_in_window`, the same formula as the SQL). A day starting at 06:00, or a 15/30-minute grid, is handled by the period's own start minute.
  - **Data quality:** also counts entries in the window only.
- **`meta.filters` carries `hour_from` / `hour_to`.** When a window is set, `meta.warnings` adds `logic.HOUR_WINDOW_WARNING`, which says the highest official demand is the highest hour inside the selection, not the day's peak.
- **REP-2-Q1 in the Excel/PDF export:** with a window, the peak columns are "Highest in selected hours", "Date of highest" and "Hour of highest", and the header prints "Hours: HH:00 to HH:59 (Asia/Dhaka clock hour of the period start)". Without a window, the labels are unchanged.

**Tests:**
- Unit:
  - `test_report_logic.py` +2: `periods_in_window` on 60/30/15-minute grids, a day starting at 18:00, a wrap and the U-5 cut; `PlaceQuery` hours.
  - `test_report_export.py` +1: Q1 labels and the hours line.
  - The export tests' stand-in `meta` gained `filters`, matching the real schema; no assertion was changed.
- Integration, new `test_report_hour_window_api.py` (4 tests):
  - Hourly, Daily and Monthly in a window; one bound alone; a wrap past midnight.
  - A Daily average and maximum over the window; the highest official demand inside the window (hour 9) against the day's peak (hour 23).
  - Time of use by hour of day.
  - Completeness, Missing data and Data quality expecting only window periods.
  - A 30-minute grid from 06:00: the window's two half-hours, a partial feeder-hour still excluded, and a window 05:00-06:59 giving periods 1, 2, 47 and 48 of the operational day.
  - 422 for bad bounds on all eight endpoints.
  - The export's labels, hours line and audited window.
- The two R-1a tests that compare `meta.filters` and the audit filters as exact dictionaries now include `hour_from` / `hour_to` = None.

**Results:**

| Check | Result |
|---|---|
| `ruff format --check`, `ruff check`, `mypy app` | clean (415 files formatted, 244 type-checked) |
| frontend contract check | up to date |
| unit tests | 1562 passed |
| report integration files plus `test_entry_summary_api.py` (eight files, 59 tests) | every test passed at least once |

The other failed runs were 401s or rejected logins from the WSL clock jumps, and each test passed on re-run. A clean full run still waits for the clock fix.

## 12. Step R-2 result (2026-12-12)

**What changed (frontend and manuals, no backend change):**
- **`components/forms/PlaceFilterFields.tsx`:** Zone / PBS / Grid / Feeder, extracted from Entry review, with its pure rules in `lib/place.ts`:
  - Zone shows for ALL scope, and for a GRANTED viewer whose PBS span more than one Zone; never for a PBS account, which never calls `zones.list`.
  - A new Zone clears the PBS; a new Grid drops a feeder of another Grid.
  - The lists come from the server already scoped.
- **Entry review uses the component.** Behaviour is unchanged, except that the feeder id is sent as a number. One existing test expectation changed for that: `feeder_id: "2"` became `feeder_id: 2`; the URL sent is identical.
- **Reports page:**
  - **Filter card:** dates, statuses, the place filters, `HourRangeFields`, and **Clear filters** (disabled when nothing is filtered).
  - **Caption:** "No filters: everything you may read" or "Showing the report for the filters above", the hours caveat, and the scope note: "Grid and Zone figures include only your PBS's feeders" for PBS scope, "only the feeders of the PBS granted to you" for GRANTED.
  - **Every tab and the Excel/PDF download send the filters.**
  - **URL state:** every filter (tab, dates, statuses, entity, detail, breakdown, group by, place, hours) lives in the URL (`lib/reportUrl.ts`). Junk values are ignored, defaults are left out, paging keys are kept, and every change returns to page 1.
- **REP-2-Q1 on screen:** when `meta.filters` says the rows were computed for an hour filter, the Daily, Monthly and Time of use columns read "Highest in selected hours (MW, official)", "Date of highest" and "Hour of highest" (`lib/reports.forHourWindow`). The visible-rows CSV uses the same column specs, so it says the same.
- **Departure from section 3:** a PBS-scope account still sees the **PBS** select, holding only its own PBS (as Entry review always showed it), rather than a fixed label. The server scopes it either way.
- **Manuals:** all seven Reports sections gained steps 4 to 6: the place filters worded per scope, Hour / Up to hour with the "Highest in selected hours" explanation, and Clear filters plus links.

**Tests:**
- `lib/place.test.ts` (4) and `lib/reportUrl.test.ts` (5): Zone rule, cascades, URL round-trip, junk values, defaults left out, a lone Up to hour ignored.
- `lib/reports.test.ts` +1: query parameters and Q1 relabelling.
- `ReportsPage.test.tsx` +7:
  - ALL-scope Zone narrows the PBS list and is sent;
  - a PBS account gets no Zone and no `zones.list`, and sees its scope note;
  - GRANTED with two Zones gets a Zone, with one Zone does not;
  - Grid, Feeder and hours reach the report and the Excel download, and Clear filters removes them;
  - a bookmarked address opens the right tab with its filters;
  - the Q1 headers appear.

**Results:**

| Check | Result |
|---|---|
| typecheck, lint | clean |
| `test:core` | 480 passed |
| `test:ui` | 47 files, 411 passed |
| build | ok |
| initial bundle | 159.9 kB gzip (budget 250 kB) |
| `check:docs`, manual check | ok |
| backend help unit tests | 30 passed |
| `test_help_api.py` | 12 passed on one run; other runs hit the clock 401s |

Not clicked through in a real browser yet: that is R-5, the Playwright spec.

## 13. Step R-3 result (2026-12-12)

**What changed (no migration):**
- **Feeder level:**
  - New `GET /reports/feeders` (Hourly, Daily, Monthly, Whole period), Time of use `entity=feeder`, and export `entity=feeder`. The repository groups the feeder-hour layer by the feeder itself.
  - The scope is unchanged: a feeder's rows hold only the hours attributed to a PBS the caller may read. A feeder that moved PBS shows each PBS's dates to that PBS only, and to an ALL-scope account as one row, never counted twice.
  - REP-2-Q5: PBS report viewers get their own PBS's feeders.
- **Whole period:**
  - `grain=PERIOD`, at most 366 days (`MAX_DAYS["PERIOD"]`; contract `LIMITS.periodReportMaxDays`).
  - `repository.period_query` groups the same hourly rows as Daily and Monthly by entity only. A row has days and hours reporting, entries, per-measure average and maximum, official demand average, and the U-13 peak with its date and hour. With an hour filter, that peak is the highest inside the window (Q1 labels).
  - `PeriodRow` schema. Monthly and Whole period now share one field builder (`service._bucket_fields`).
  - The export has a PERIOD column set (the monthly columns minus Month), titled "... whole-period report".
- **Frontend:**
  - **Report on** offers Feeder (entity and Time of use tabs).
  - **Detail** offers "Whole period (one row each)", with `PERIOD_COLUMNS`.
  - The new choices are kept in the URL.
- **Manuals:** the Reports tab table of all seven manuals names Feeder and Whole period.

**Tests:**
- New `tests/integration/test_report_feeder_period_api.py` (2):
  - **Feeder level:** every feeder, by Zone; the moved feeder in one whole-period row.
  - **PBS viewer:** its own feeders and its PBS's dates only; 404 for another PBS's feeder through filters, Time of use and export; the export audit counts 3 rows.
  - **Whole period agrees with Daily:** hours, entries and peak; average over hours; peak date and hour; an hour filter; the Zone level; 422 past 366 days; a PDF export.
- Backend unit +1: PERIOD export columns and title.
- Frontend:
  - `lib/reports.test.ts` +1, `lib/reportUrl.test.ts` +1;
  - `ReportsPage.test.tsx` +2: a feeder whole-period report opened from the URL, with its columns and the peak date; the new options.

**Results:**

| Check | Result |
|---|---|
| Backend `ruff format --check`, `ruff check`, `mypy app` | clean |
| backend unit tests | 1563 passed |
| contract | up to date (regenerated) |
| Frontend typecheck, lint | clean |
| `test:core` | 482 passed |
| `test:ui` | 413 passed |
| build | ok |
| initial bundle | 159.9 kB |
| `check:docs` | ok |
| integration (ten report, entry-summary and help files, 73 tests) | every test passed at least once; the other failures were the clock 401s |

## 14. Step R-4 result (2026-12-12)

**What changed (no migration):**
- **One export for every report:** `GET /reports/export` gains `kind`: entity (default, unchanged behaviour), tou, completeness, missing or quality. `service.export_report` calls the same service function as each JSON endpoint with one page of `limit + 1` rows. A file therefore never holds a row the screen would not, and the old `export_entity_report` is gone.
- **Formats and limits (REP-2-Q4):**
  - CSV is new.
  - Limits are CSV 200,000, Excel 20,000 (`MAX_EXPORT_ROWS`, unchanged name) and PDF 5,000 (`MAX_CSV_ROWS`, `MAX_PDF_ROWS`; also in the contract as `LIMITS.*ExportMaxRows`).
  - Above a limit the response is 422 asking to narrow the filters; for PDF it also suggests Excel or CSV. No file is built and no audit row is written.
- **What the file says:**
  - `export.ExportTable` (title, caveat lines, columns, rows) is rendered the same way to xlsx, pdf and csv.
  - The lines add `Filters:` (codes from the scoped lookups, plus the hours) and `Data you may read:` (all PBS / PBS X only / the granted PBS).
  - Excel has an `About` sheet repeating the caveats.
  - TOU files also print the holiday calendar revision and the schedule versions.
  - Column sets: `tou_columns(grain)`, `COMPLETENESS`, `MISSING`, `QUALITY` (per-status and per-measure counts as separate columns).
- **CSV:**
  - RFC 4180 with CRLF and a UTF-8 BOM; `#` caveat lines; streamed line by line (`iter_csv`, `StreamingResponse`).
  - Formula guard `csv_safe` matches the screen's `csvSafe`. A missing value is empty.
- **File name:** report, place codes (sanitised to letters, digits and `-`), hours and dates, e.g. `bpms-pbs-daily-zone-ZA-h8-9-2026-01-10-2026-01-10.csv`.
- **Audit:** `reports.export` now also records kind, entity, the requested statuses and the detail. It is committed before any byte is sent; values are never recorded.
- **Frontend:**
  - `FileExportButtons` takes the export query from `lib/reports.exportQuery(kind, filters)`.
  - It offers Excel, PDF and CSV on every tab (PBS/Grid/Zone, Time of use, Completeness, Missing data, Data quality) and shows the limits (`exportLimitNote`).
  - "Download visible rows (CSV)" is kept.
- **Manuals:** the download section of all seven manuals names CSV, every tab, the limits, the About sheet and the audit.

**Tests:**
- New `tests/integration/test_report_export_kinds_api.py` (4):
  - Every kind in every format has the same row count as its JSON report.
  - Filter/reach lines and the file name; the Q1 header.
  - A PBS viewer's reach line, its rows only, and 404 for another PBS's place through three kinds.
  - Formula-looking codes stay text.
  - Limits per format; a refused download writes no audit row.
  - Audit fields with no values; 422 for unknown kind/format/breakdown/grouping.
- The five existing `test_report_export_api.py` tests pass unchanged.
- Backend unit +2: CSV guard, line-by-line output and BOM; TOU/quality columns; About sheet.
- Frontend: `lib/reports.test.ts` +1 (export query per kind, limit note); `ReportsPage.test.tsx` +3 (CSV on Missing data with the limit note; TOU breakdown and URL filter; Completeness grouping and Data quality).

## 15. Step R-5 result (2026-12-12)

**New `frontend/e2e/tests/reports.spec.ts` (4 tests):**
- **Setup:** the spec builds its own network through the API, with values entered and submitted by a REB operator and approved by the super administrator (D-03). Expected figures: PA 215 at 08:00 and 150 at 09:00, PB 20.
- **Super administrator:**
  - The Zone filter changes the figures.
  - Hour 09 to 09 relabels the peak column "Highest in selected hours" and leaves only PA at 150.
  - Zone and hours go into the address and survive a reload.
  - The CSV download has the expected file name, `Filters:` and `Data you may read:` lines and only the filtered rows. Its `reports.export` audit row has the filters and the row count.
  - Clear filters empties the address.
- **Feeder level + Whole period:** one row per feeder that has values (F2, with none, has no row). The Excel file is named for the feeder whole-period report. The Time of use CSV is a feeder report, because the tabs share "Report on", and it carries the holiday calendar line. A Missing data PDF.
- **PBS report viewer:**
  - Sees only their own PBS's feeders (Q5).
  - Their Data quality CSV says "PBS ... only", holds their PBS only, and is audited.
  - A tampered address shows nothing of the other PBS.
  - The report and two exports are 404 for the other PBS and its feeder.
- **axe:** on the filtered page.

**Found and fixed:**
- **Accessibility, older than REP-2:** axe reported `scrollable-region-focusable`: a wide table's sideways scroll box could not be reached by keyboard.
  - `components/tables/DataTable` now wraps the table in a named, focusable region. It is a one-line lint exception for `jsx-a11y/no-noninteractive-tabindex`, with the reason.
  - This applies to every table in the app.
  - New `DataTable.test.tsx`.
- **`hourly-entry.spec.ts`, broken by R-2:** its Reports step used `getByLabel("To")`, which since R-2 also matches "Up to hour". It now matches "From" and "To" exactly.

**Test-only adjustments for the WSL2 clock (no app change):**
- Values are entered four days back.
- Audit rows are found by content rather than by newest-first order.

**Results:**

| Run | Result |
|---|---|
| `reports.spec.ts` | 4 passed on 5 runs; the other runs failed on the clock fault (signed out after a reload, or "Invalid or expired token" during setup) |
| `hourly-entry` + `grid-forecast` | 7 passed twice after the label fix |
| Full suite | every spec passed in full at least once |
| Frontend typecheck, lint | clean |
| `test:ui` | 417 passed (one run); single load-timing failures in the ZonesPage and PbsPage search tests on other runs, both 18/18 alone on 5 runs and untouched by this change |

`bpms_test` was emptied and rebuilt afterwards: tables truncated with triggers paused, then the migration test (5 passed). Everything is back to zero, with permissions and the standard schedule seeded.

## 16. Step R-6 result (2026-12-12)

**Docs:**
- `business-rules.md` Reporting: the endpoints now include Feeder, Monthly, Whole period, TOU and export. New rules for filters, the hour window (Q1), the feeder level (Q5), whole period and downloads (Q3, Q4).
- In the same section, the Measures, Missing data and Data quality bullets were brought up to the recorded decisions they predated: AGG-1, the official demand formula, DEM-1b, U-13, U-6 and Task 10 periods. No new rule was added.
- `security.md`: the G1 export note now covers every kind, CSV and its formula guard, file-name sanitising, the limits, streaming, the audit committed before the file, and the reach line.
- `architecture.md`:
  - New "Reports" section: the layers, the three SQL building blocks, downloads reusing the screen's service, and the frontend state in the address.
  - The stale line saying e2e tests were "not built yet" was corrected: CI type-checks the specs and does not run them.
- `development_status.md`: a REP-2 entry listing each step's commit and evidence. The old G1 limitation is marked superseded, not rewritten.
- `CLAUDE.md`: a one-paragraph REP-2 note in section 13.

**Left as is:** `operational-time-tou-api-contract.md` is the original Task 0A specification, which Task 8 already departed from.

**Already done in earlier steps:** the manuals (all seven carry Feeder, Whole period, the hour filter wording, the downloads on every tab and the limits) and `api-guide.md`.

**Checks:**

| Check | Result |
|---|---|
| `check:docs` (screen permissions and manuals) | ok |
| `check:contract` | ok |
| help unit tests | 28 passed |

## 17. Step R-7 result (2026-12-12): Late entries report

**What it shows:** one row per PBS and operational date:
- entries, and entries not judged;
- late first recordings, and the late share;
- late edits, the latest late write, and the three most recent distinct late reasons (newest first).

**Decisions applied:**
- REP-2-Q2: `reports:read` AND `entries:read`. `service.late_report` checks `entries:read` itself, so the JSON route and the export are both covered. A REB report viewer gets 403 and no audit row, and sees no tab.
- The scope and the place and hour filters are those of every report.

**Choices made here (not owner decisions; easy to change):**
- With no statuses ticked, every status counts, because lateness is about recording, not approval. The page says so, both under the status boxes and in the report.
- Rows written before lateness was tracked (`period_backfilled`) are "not judged". They are left out of the share, which is null when nothing was judged, never 0.
- A late edit is a revision with `is_late_write` and `revision_no > 1`. Revision 1 is the first recording, which the revision trigger writes with the same flag (migration 0037 function), so nothing is counted twice.

**Code:**
- Backend: `GET /reports/late-entries`, export kind `late` (`LATE` columns, reasons in one cell joined with " | " and CSV-guarded), `LateRow`, `logic.late_pct`, `LATE_WARNINGS`, `repository.late_entries`.
- Frontend: a Late entries tab, shown only with `entries:read`; an address with `tab=late` falls back to the first tab without it. `LATE_COLUMNS`, the `noneTicked` wording in `StatusChecks`, and full downloads.
- Manuals: a row in six manuals; the REB report viewer manual says why the tab is absent.

**Tests:**
- New `tests/integration/test_report_late_entries_api.py` (2). The entries are written through the real API with the service clock controlled, so the server decides lateness:
  - counts, share and reasons, including a legacy row and its late edit;
  - hour, zone, grid and status filters; 422 past 366 days;
  - a PBS viewer sees their PBS only, with 404s for the other PBS;
  - a REB viewer gets 403 for both the report and the export, with no audit row;
  - the CSV and Excel files, and an audit row without the reasons.
- Mutants: counting revision 1 as an edit is caught. Dropping the backfilled guard on first recordings is equivalent: a backfilled row can never be `is_late`, because migration 0034's trigger keeps it false.
- Unit +2: share rule; reasons cell.
- Vitest +2: tab and download for a PBS viewer; no tab, and no request, for a REB viewer even from `tab=late`.
- node +1: URL round-trip.

**Results:**

| Check | Result |
|---|---|
| ruff, mypy | clean |
| backend unit tests | 1567 passed |
| contract | up to date |
| Frontend typecheck, lint | clean |
| `test:core` | 484 passed |
| `test:ui` | 419 passed |
| build | ok |
| initial bundle | 159.9 kB |
| `check:docs` | ok |
| integration (13 files, 96 tests) | every test passed at least once; the other failures were the WSL2 clock 401s |

Not clicked through by a person in a browser.

**Later the same day, e2e:**
- `reports.spec.ts` gained a Late entries test. The spec writes its values four days late, so the server records them as late.
- **Super administrator:** 100.00 % late with the reason for both PBS. The CSV has both rows and the reason, and its audit row has neither. axe passes on the tab.
- **PBS report viewer:** sees only their PBS.
- **REB report viewer:** no tab, even from `tab=late`, and 403 from the report and the export.
- **Result:** 5 passed on 4 of 7 runs; the other runs failed on clock 401s. `bpms_test` was rebuilt afterwards.
