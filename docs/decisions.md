# Decision register (BPMS-DEC-002) - FINAL

Recorded 2026-12-09 from the owner's answers. These decisions are **final**: do not ask the owner about them again.
To change one, the owner must ask explicitly. Then record the new value here with its date (never delete the old one).
This document supersedes every "OPEN" marker for these items in `implementation-plan.md` §6,
`operational-time-tou-architecture.md` §U, `backlog.md`, `implementation_inventory.md`, `business-rules.md` and `model-evaluation.md`.
Earlier baselines stay in force (BPMS-DEC-001 and Amendment 1, D-02, D-03, D-04, D-05, D-07, D-09, U-2, U-3, U-4, U-8).

Recording a decision does not implement it. Implementation status is tracked in `backlog.md`.

## Data meaning

| ID | Decision |
|----|----------|
| U-1 | Historical `entry_hour` H is **hour-beginning**: period H:00-(H+1):00 Asia/Dhaka, the same as new data. The Task 9 backfill may map legacy rows on this basis. |
| U-6 | MW values are **instantaneous readings**. The system is **MW-only**: never derive MWh/energy from them, and add no energy fields. |
| U-13 | **Peak demand** = the highest hourly PBS (or Zone/Grid) total of the **official formula** (Gen + Grid + Load Shed + Loss) in the window. Hours with a missing component are excluded and counted, never treated as zero. The old `*_peak_mw` (max of entered `demand_mw`) must not be labelled "peak demand". |
| DEM-1 | `demand_mw` becomes **derived and read-only** for new data: the server computes it from the official formula, and operators cannot type it. Historical entered values stay unchanged and are labelled "entered". Do not rewrite history. If a component is missing, the derived value is NULL, never computed with a zero. |
| DEM-1a | (owner, 2026-12-10) Implementation of DEM-1: every entry carries `demand_source` (ENTERED = history, DERIVED = server-computed). When a gen, grid, load-shed or loss value of an ENTERED row is edited or corrected, the row **switches to DERIVED** and its demand is recomputed; the typed value stays in the append-only revision log, labelled ENTERED. `demand_mw` is never written directly. |
| DEM-1b | (owner, 2026-12-10) The reports' **entered demand** columns (`entered_demand_*`, export 'Entered demand') count **ENTERED rows only**; hours of new data show them blank and are covered by the official demand columns. |
| DEM-1c | (owner, 2026-12-10) **No target may read `demand_mw`**: neither a `COLUMN demand_mw` target nor a `LINEAR` term on it, because it mixes ENTERED history with DERIVED values. Refused on create, edit, approval (also of existing drafts), training (gate, request and worker) and every dataset build (training, evaluation, scoring, data-quality exploration). Other COLUMN targets are unaffected. Existing rows stay readable. |
| DEM-1d | (owner, 2026-12-10) The **official demand target** is DERIVED, LINEAR `local_generation_mw + received_from_grid_mw + loadshed_mw + loss_mw` (coefficient 1 each), feeders summed (AGG-1). It is prepared as a DRAFT only; approval stays a SUPER_ADMIN action in the app (APPROVER) and is never automatic. The DEMO target uses the same formula. |
| ANOM-1 | (owner, 2026-12-10) The anomaly scan **no longer scans `demand_mw`** (derived demand repeats its components) and **scans `loss_mw`** (migration 0038 widens `ck_anomaly_measure`; `demand_mw` stays allowed for flags stored before). For `loss_mw` and `loadshed_mw` a run of **exactly 0** is never a FLAT_RUN (0 = none, the normal state); non-zero runs, SPIKE and every threshold are unchanged (no tuning). |
| AGG-1 (decision #4 in business-rules) | Feeder values are **independent contributions**: SUM over feeders to the PBS hour is correct. Remove the "assumes independent contributions" warning. |

## Operational time

| ID | Decision |
|----|----------|
| U-5 | A schedule profile change (day start, period length, convention) is **allowed, effective only from the start of a future operational day**. Old periods keep their grid, and reports split at the switch. There is no TRANSITION period. This is the basis of the GATE (Task 10). |
| GATE-1 | (owner, 2026-12-09) A Super Admin may change **every profile value**: day start, period length and the period convention (BEGINNING or ENDING), effective from the start of a future operational day (U-5). Timezone stays Asia/Dhaka. ENDING changes only the period's **label** (period N is named by its end); identity, storage, reports and ML always use the period's instants `[start, end)`, so U-1/U-2 still hold (legacy hours are hour-beginning; an ML target never reinterprets entries). |
| GATE-2 | (owner, 2026-12-09) Forecasting stays hourly. For a PBS with periods shorter than 60 minutes, an hour's value is the **mean of its periods**, and only when every period of that hour is present (MW are instantaneous, U-6); otherwise the hour is missing, never partially filled. |
| U-7 | Resolved by B8: no default schedule. An unscheduled PBS is blocked from entry and listed by `/schedule-coverage`. |
| U-9 | Resolved by B5: one national calendar, append-only revision log, retroactive changes need a reason. |
| U-10 | Resolved by B1: grace 5-60 min, one global versioned setting. |
| U-12 | No separate assignment as-of table; entries store the schedule version. |
| U-14 | Resolved by Phase A: late reason 10-200 meaningful characters. |

## Master data

| ID | Decision |
|----|----------|
| #6 / E2 | A PBS **never moves Zone** after its first measurement (existing DB trigger, migration 0008). No PBS-to-Zone history table. E2 is DECLINED. |
| E5 | **Per-entry lock only** (existing LOCKED status). No automated or monthly period close. E5 is DECLINED. |
| E4 | Geography lookups: not built (no verified boundary source). DECLINED until one is supplied. |

## Forecasting

| ID | Decision |
|----|----------|
| #10 | **Promotion acceptance criteria** (stored on every promotion): WAPE at least **5 %** better than the strongest seasonal baseline at both the **1 h and 24 h** horizons, **abs(bias) <= 5 %**, **>= 4** rolling-origin folds, **>= 500** test rows **per PBS**. These must pass for every evaluated PBS. |
| APPROVER | The approver of the official target definition is **any SUPER_ADMIN user**. The approving account is recorded, and no fixed person is named. |
| C7-4 | **Alert only, manual retrain**: drift is reported, and a human starts training and promotion. Automatic retraining is DECLINED. |
| C6 | BUILD a **Zone forecast = sum of PBS forecasts** (no new model; attribution via the PBS's Zone). BUILD **Grid-level forecasting** (via feeders, attributed by feeder->grid at measurement time). |
| C6-R | (owner, 2026-12-11) Zone forecast rules: **(1) partial total**: sum the available PBS forecasts, mark the hour **PARTIAL**, name the missing PBS and show available/total counts; with no PBS forecast the hour is **MISSING** with no numeric value; a missing forecast is never zero and a partial value is never shown as a complete Zone total. **(2) simple sum** of the PBS forecasts of the Zone (no weighting or averaging, each PBS once, source values preserved). **(3) hourly and daily views** (daily: see ZF-1). |
| ZF-1 | (owner, 2026-12-11) The **daily Zone forecast stays BLOCKED**: PBS forecasts are hourly MW only, there is no PBS daily forecast, and hourly MW may not be added into a daily figure (U-6). The daily view says so; no daily figure is derived. |
| ZF-2 | (owner, 2026-12-11) **Forecast basis**: the user chooses one target definition and a **fixed lead time** of 1 to 24 hours (default 1). Each PBS contributes the forecast of that target made that many hours before the hour (`horizon_hours`). If successive model versions forecast the same PBS hour at that lead time, the most recently generated one is used, so no PBS is counted twice. |
| ZF-3 | (owner, 2026-12-11) **Scope**: `forecast:zone_read` is required. An ALL scope reads every Zone; any other scope (a REB_REPORT_VIEWER's granted PBS) reads a Zone only when the Zone has PBS and **every** PBS of it is readable; otherwise 404. No partial view of a Zone is offered. |
| ZF-4 | (owner, 2026-12-11) **Expected PBS** of an hour = every **active** PBS of the Zone, plus an inactive PBS only when it actually has a forecast for that hour (that forecast is summed and counted, so the available count never exceeds the total). |
| GF-1 | (owner, 2026-12-11) **Grid forecast method: per-feeder forecast models.** Each feeder has its own hourly forecast; a Grid forecast aggregates the forecasts of the feeders of that Grid. PBS forecasts are never converted into feeder forecasts. |
| GF-2 | (owner, 2026-12-11) **Grid-feeder mapping**: each feeder belongs to exactly one Grid (primary mapping, `feeders.grid_id`); no feeder contributes to two Grids; no allocation percentages; missing or ambiguous mappings are rejected. |
| GF-3 | (owner, 2026-12-11) **Missing feeder forecast**: per hour, sum the available expected feeders; COMPLETE when all have a forecast, PARTIAL when some are missing (never labelled a Grid total), MISSING when none (no value, never zero). |
| GF-4 | (owner, 2026-12-11) **Hourly only**: no daily Grid forecast. |
| GF-5 | (owner, 2026-12-11) **Lead time** as ZF-2: one target definition and one fixed lead time (1-24 h, default 1) for every feeder of an aggregation; latest generated forecast when model versions overlap; no substitution across lead times. |
| GF-6 | (owner, 2026-12-11) **Feeder model promotion** uses the #10 criteria per feeder: WAPE at least 5 % better than the best seasonal baseline at 1 h and 24 h, abs(bias) <= 5 %, >= 4 folds, >= 500 test rows per feeder. |
| GF-7 | (owner, 2026-12-11) A new permission **`forecast:grid_read`** protects the Grid forecast, granted to the same roles as `forecast:zone_read` (SUPER_ADMIN, REB_ADMIN, REB_OPERATOR, REB_REPORT_VIEWER); not implied by `forecast:read`. |
| GF-8 | (owner, 2026-12-11) **Grid forecast scope**: only accounts whose data scope is every PBS (ALL). Any other scope gets no Grid (404, not listed), so no other PBS's feeder values can leak. |
| GF-9 | (owner, 2026-12-11) **Expected feeders** of a Grid hour = the **active** feeders of the Grid that have an **effective PBS assignment on the forecast date** (inclusive). An inactive or unassigned feeder is not expected; if it nevertheless has a forecast for that hour it is summed and counted (as ZF-4), so the available count never exceeds the total. |
| GF-plan | (owner, 2026-12-11) The per-feeder pipeline is **planned first and built only after the plan is approved**: `docs/reports/gf-feeder-forecasting-plan.md`. Plan approved with GF-9 on 2026-12-11. |
| GF-R2 | (owner, 2026-12-11) **Clarification**: a feeder is connected to exactly one Grid and exactly one PBS, never shared, with no allocation percentages; the feeder is the fundamental forecasting input; Grid, PBS, Zone and BREB forecasts are sums of feeder forecasts, and no feeder forecast is ever counted twice. Revised plan (revision 2, open questions Q1-Q6) in `docs/reports/gf-feeder-forecasting-plan.md`; nothing further is built until it is approved. |
| GF-10 | (owner, 2026-12-11, revision 2, Q1) **One PBS at a time**: historical reassignment is allowed; every forecast hour uses the feeder's PBS assignment effective at that hour (the operational date of the hour under that PBS's schedule; when two assignments claim a clock hour at a day-start change, the later assignment wins). |
| GF-11 | (owner, 2026-12-11, Q2) **PBS-level models are retired** as a forecasting mechanism: PBS forecasts are derived only from the forecasts of the feeders assigned to the PBS. No new PBS-model training, promotion, rollback or forecasting; historical PBS model, run and forecast records are preserved, never deleted or rewritten. |
| GF-9a | (owner, 2026-12-11, Q3; replaces the GF-9 clause on unassigned feeders) A feeder forecast counts in NO aggregate (Grid, PBS, Zone, BREB) for an hour in which the feeder has no effective PBS assignment. Expected feeders = active feeders with an effective assignment; an inactive but assigned feeder counts only in an hour for which it has a forecast. |
| GF-12 | (owner, 2026-12-11, Q4) **BREB forecast** = sum of all PBS forecasts (= every counted feeder-hour), read with `forecast:zone_read` by accounts whose data scope is ALL only. |
| GF-13 | (owner, 2026-12-11, Q5) A PBS-scoped account sees each feeder's forecast value inside its own PBS forecast, only for hours in which that feeder is assigned to that PBS. Feeder model details (evaluation, training runs) stay ALL-scope only. |
| GF-14 | (owner, 2026-12-11, Q6) Promotion uses GF-6 per feeder. PBS-level aggregated accuracy is monitored and displayed and never blocks a feeder model's promotion. |
| GF-15 | (owner, 2026-12-11) **Aggregation invariants**: one feeder forecast selection for every level (same target, same lead time, latest generated, then highest model id); a feeder-hour is counted at most once per hierarchy; Grid and PBS are parallel views, never added together; COMPLETE / PARTIAL / MISSING at every level; every aggregate lists its source forecasts; PBS accuracy uses COMPLETE hours only; summed feeder intervals are never shown as aggregate intervals. |
| C4 | Global multi-PBS model: DECLINED. |
| C5 | ETS/SARIMA: DECLINED. |

## Security and platform

| ID | Decision |
|----|----------|
| B4 | BUILD the refresh token in an **HttpOnly; SameSite=Strict cookie**, with a CSRF review. |
| B3 | MFA for administrators: DECLINED. |
| B5 (backlog) | Hash-chained audit export: DECLINED. |
| B6 | Shared rate-limit store: DECLINED (one API process). |
| B9 | Multiple roles per user: DECLINED (one role per user). |
| R1-A1 | (owner, 2026-12-11; amends the R1 matrix of 2026-12-10) **REB_OPERATOR enters and submits hourly entries** for every PBS: `entries:write` + `entries:submit` (migration 0042), with its ALL scope. It still cannot approve, correct, lock or unlock; D-03 is unchanged. |
| D4 | BUILD a dedicated **`anomalies:review`** permission instead of reusing `entries:approve`. |
| D1/E1 | **In-app only** alerts (status pages, data flags). No email/SMS channel. D1, E1 and B8 (forgot password by email) are DECLINED. |
| #12 / G4 | Map tiles: **configurable online URL** (`VITE_MAP_TILE_URL`, OpenStreetMap by default, light use). Offline tiles are DECLINED. |
| G5 | Bangla localisation: DECLINED. |

## Reports (REP-2, owner, 2026-12-12; plan `docs/reports/reports-enhancement-plan.md`)

| ID | Decision |
|----|----------|
| REP-2-Q1 | With an hour filter, the Daily/Monthly peak is labelled **"Highest in selected hours"** (with its date and hour); it is not the U-13 day peak. |
| REP-2-Q2 | BUILD a **Late entries** report after the other REP-2 steps; it needs `reports:read` AND `entries:read` (it shows operators' late reasons). |
| REP-2-Q3 | Downloads stay under **`reports:read`**; no separate download permission. Every download is audited (`reports.export`). |
| REP-2-Q4 | Download row limits: **CSV 200,000, Excel 20,000, PDF 5,000**; above a limit the download is refused with a request to narrow the filters. |
| REP-2-Q5 | Feeder-level reports are open to every `reports:read` holder within its scope; a PBS report viewer sees only its own PBS's feeders (hours attributed to that PBS). |

## Still not decisions (data or measurements, not choices)
- C9 per-PBS latency and D2 anomaly threshold tuning need real data.
- #13 expected PBS/feeder counts: supply the numbers when known.
- Holiday coverage range (D-07): an operational action a Super Admin performs in the app, not a design decision.
