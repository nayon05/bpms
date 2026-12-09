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
| D4 | BUILD a dedicated **`anomalies:review`** permission instead of reusing `entries:approve`. |
| D1/E1 | **In-app only** alerts (status pages, data flags). No email/SMS channel. D1, E1 and B8 (forgot password by email) are DECLINED. |
| #12 / G4 | Map tiles: **configurable online URL** (`VITE_MAP_TILE_URL`, OpenStreetMap by default, light use). Offline tiles are DECLINED. |
| G5 | Bangla localisation: DECLINED. |

## Still not decisions (data or measurements, not choices)
- C9 per-PBS latency and D2 anomaly threshold tuning need real data.
- #13 expected PBS/feeder counts: supply the numbers when known.
- Holiday coverage range (D-07): an operational action a Super Admin performs in the app, not a design decision.
