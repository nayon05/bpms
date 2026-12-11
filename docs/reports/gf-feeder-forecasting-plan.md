# Feeder-based forecasting: Grid, PBS, Zone and BREB - revised plan (revision 2) for approval

Status: **REVISION 2 APPROVED (owner, 2026-12-11, all six recommended answers) and IMPLEMENTED; NOT committed; verified on
`bpms_test` with SYNTHETIC data only (section 11).** Migrations 0040 and 0041 were applied to dev `bpms` 0039 -> 0041 on 2026-12-11 with owner approval (pg_dump backup taken first, existing row counts unchanged, runtime grants re-applied and verified, `bpms_app` password untouched). Decisions GF-1..GF-15 in `docs/decisions.md`. Sections 3-9 are the approved plan; section 11 records
what was built and how it was checked.

## 1. The clarification and what it changes

| Rule (owner, 2026-12-11) | Consequence |
|---|---|
| A feeder belongs to exactly one Grid | Already true and enforced: `feeders.grid_id` NOT NULL, immutable through the API (GF-2). No change. |
| A feeder belongs to exactly one PBS; never two PBS | One PBS **at a time** is already enforced (`feeder_pbs_assignments`, GiST exclusion: no overlapping periods). Whether a feeder may still **move** between PBS over time is open (Q1): dev holds such a move (G1/F4: DEMO-P2 until 2026-11-05, DEMO-P3 from 2026-11-06), and business rule 3 / CLAUDE.md allow reassignment. |
| Feeder is the source of truth; PBS forecast = sum of its feeders' forecasts | **Changes the PBS forecast.** Today a PBS forecast comes from a PBS-level model trained on the PBS series (feeders already summed). It would become an aggregate of feeder forecasts, with COMPLETE / PARTIAL / MISSING per hour like Zone and Grid. |
| Zone = sum of its PBS; BREB = sum of all PBS | Zone keeps its definition, but its inputs become feeder-based PBS sums. BREB is **new** (a national total). |
| No allocation percentages, no shared feeders | Nothing to build; the design must simply never split a feeder value. |

## 2. What exists (inspection 2026-12-11)

- **Built in revision 1 (uncommitted):** runs, models and forecasts have exactly one subject, PBS or feeder (0040); the feeder
  dataset, training, promotion (GF-6) and hourly feeder forecasts through the worker; the Grid forecast API and screen;
  `forecast:grid_read`. Section 10.
- **PBS forecasting today:** `forecast_service` serves the forecast of the PBS's ACTIVE **PBS-level** model (most recently
  promoted when several targets are active), with optional conformal intervals; the accuracy view and the dashboard compare that
  model's forecasts with PBS actuals; drift checks run per PBS model; promotion (#10) is per PBS.
- **Zone forecasting today (C6-R, ZF-1..ZF-4):** the hourly sum of the latest PBS forecast per PBS for one target and one lead
  time; expected PBS = active PBS of the Zone (ZF-4).
- **Dev database:** 2 Grids, 6 feeders, 7 assignments (one reassignment, above); target `DEMO-synthetic-demand` (SUM); 0 runs,
  models and forecasts of any kind. So no stored PBS forecast history has to be migrated or reinterpreted on dev.

## 3. Target architecture: one feeder-hour set, many groupings

Everything is computed from ONE set, built once per request:

    F(target, lead time, hours) = at most one forecast per (feeder, hour):
        same target definition, same horizon_hours, the latest generated_at (then the highest model id)   -- GF-5 / ZF-2

Each feeder-hour in F then has exactly one key per hierarchy:

| Key | Source | Why it is unique |
|---|---|---|
| Grid | `feeders.grid_id` | one NOT NULL column, never changes (GF-2) |
| PBS | the feeder's assignment effective at that hour (`feeder_pbs_assignments`, inclusive dates) | the exclusion constraint allows one assignment at a time |
| Zone | `pbs.zone_id` of that PBS | NOT NULL; a PBS never moves Zone (decisions) |
| BREB | constant | every PBS is under BREB (0039) |

Every aggregate is a GROUP BY of F on one key: Grid, PBS, Zone or BREB. **No aggregate reads another aggregate's stored
numbers**, and nothing ever writes an aggregate forecast. A feeder-hour is therefore counted at most once in each total, and
the PBS, Zone and BREB totals agree by construction: the PBS totals add up to their Zone and BREB totals. The Grid and PBS
hierarchies are two views of the same feeder-hours and must never be added to each other.

**Hour to PBS.** A forecast hour belongs to the operational date of the assigned PBS's schedule (Task 10). At a reassignment
between two PBS with different day starts, two assignments could claim the same clock hour. The later assignment wins, the
rule the feeder dataset already uses (`build_feeder_series`). With 00:00 day starts, the only case on dev, this never happens.

**Counted feeder-hours (proposed GF-9a, Q3).** A feeder-hour counts in **any** aggregate only while the feeder has an effective
PBS assignment at that hour. Expected = the active feeders with an effective assignment. An inactive but assigned feeder with a
forecast is counted (the GF-9 rule kept). An unassigned feeder's forecast counts nowhere, not even in its Grid. This
replaces the GF-9 clause "unassigned with a forecast is counted", so the Grid and PBS hierarchies always cover the same
feeder-hours. The forecast job would also stop writing forecasts for target hours on which the feeder has no assignment.

**Statuses** (GF-3 / C6-R, unchanged in meaning) at every level: COMPLETE = every expected feeder has a forecast; PARTIAL = the
sum of the available feeders only, never presented as a total, missing feeders listed; MISSING = no value, never zero.
A Zone or BREB hour is COMPLETE only when every expected feeder in it is: the level's status comes from its own feeder set,
never by combining child statuses.

## 4. Each level

| Level | Expected feeders in an hour | Scope | Change |
|---|---|---|---|
| Feeder | itself | ALL only (Q5) | built (rev. 1) |
| Grid | GF-9a feeders with `grid_id` = Grid | ALL only (GF-8) | built; switch to GF-9a |
| PBS | GF-9a feeders assigned to the PBS at that hour | PBS scope rules as today (own / granted / ALL) | **new path**: replaces the PBS-model forecast (Q2) |
| Zone | GF-9a feeders whose PBS at that hour is in the Zone | ZF-3 unchanged | inputs become feeder-based; ZF-4 "active PBS" becomes the feeders of the Zone's PBS (an inactive PBS has no assignments) |
| BREB | every GF-9a feeder | ALL only (Q4) | **new** endpoint and screen |

Common to all levels: one target and one lead time (1-24 h, default 1; GF-5 / ZF-2); hourly only, no daily figure (GF-4,
ZF-1); aggregation only for targets with `feeder_aggregation = SUM` (a MEAN or MAX target cannot be added up and is refused);
response shape = the Zone/Grid one (value, status, counts, missing feeders, per-feeder sources, newest `generated_at`).
**Prediction intervals are not shown for aggregates:** feeder intervals do not add up into a valid interval, and intervals
stay off by default (`FORECAST_INTERVALS_ENABLED`).

## 5. What changes in the existing PBS and Zone architecture

1. **Serving.** `forecast_service` (PBS dashboard, `/forecasting/pbs/{id}`, overview) reads F grouped by PBS instead of the PBS
   model's rows, with status per hour. The response gains status, counts and missing feeders.
   `availability = NO_ACTIVE_MODEL` becomes "no feeder of this PBS has an ACTIVE model for the target".
2. **PBS-level models (Q2).** Recommended: no longer trained or served. New PBS-subject training runs are refused (the
   database keeps the subject columns; history stays), and the PBS screens never fall back to a PBS model, because mixing
   would break "feeder is the source of truth" and could count feeders twice. Dev has no PBS models, so nothing is archived.
3. **Accuracy and drift (Q6).** The PBS accuracy view scores the aggregate (sum of feeder forecasts) against PBS actuals
   (official-formula target, the feeders' own measured values), **COMPLETE hours only**. Seasonal baselines are computed on the
   same PBS series. Drift checks run per **feeder** model, which revision 1 left out. The `model_drift_checks` table gains a
   feeder subject (a small migration 0041, or folded into 0040 while 0040 is applied nowhere but `bpms_test`).
4. **Promotion (Q6).** GF-6 (the #10 criteria per feeder) gates each feeder model. For each PBS a backtest of the summed fold
   predictions of its feeders against the best seasonal baseline is **reported**, not gating: feeder models are promoted one at a
   time, from different runs, so a PBS-level gate would block every feeder until all are ready.
5. **Zone.** `zone_service` reads F grouped by Zone (via PBS) instead of PBS model rows. The ZF rules and scope stay; ZF-4's
   expected set becomes feeder-based (section 4). The Zone screen gains a per-PBS breakdown with each PBS's own status.
6. **Training data.** Unchanged from revision 1: a feeder's series follows its own assignments (the C8 history as known at the
   cutoff), each hour under the PBS it was assigned to then, using that PBS's schedule. If Q1 is answered "never moves",
   this is the same as using its one assignment.
7. **Scheduling.** The scheduler already forecasts every ACTIVE model. The number of models grows to feeders x targets; FORECAST
   jobs stay cheap and idempotent.

## 6. Approved decisions under the clarification

| Decision | Status |
|---|---|
| GF-1 per-feeder models; Grid = sum of its feeders | kept; generalised to PBS, Zone and BREB |
| GF-2 one Grid per feeder | kept (unchanged) |
| GF-3 COMPLETE / PARTIAL / MISSING, never zero | kept, applied to every level |
| GF-4 hourly only | kept, every level |
| GF-5 one target, one lead time, latest generated | kept, every level |
| GF-6 #10 criteria per feeder | kept; #10's "per PBS" wording superseded for promotion (Q6) |
| GF-7 `forecast:grid_read` | kept |
| GF-8 Grid: ALL scope only | kept |
| GF-9 expected feeders | kept for active + assigned; the clause that counts an **unassigned** feeder's forecast is proposed for removal (GF-9a, Q3) |
| C6 / C6-R / ZF-1..ZF-4 | kept in meaning; C6's "sum of PBS forecasts" is now computed from the feeder sums (the same number, never stored twice); ZF-4 expected set feeder-based |

## 7. Questions for the owner (recommended answer first)

- **Q1. "Exactly one PBS".** (a) One PBS **at a time**: a feeder may be reassigned on a date, and each hour is attributed to
  the PBS it was assigned to then (business rules 3 and 7 as written; dev's G1/F4 is valid). Recommended. (b) Never
  reassigned: a feeder's PBS is fixed for life; the database would refuse a second PBS for a feeder that has entries (needs a
  migration and a decision about dev's G1/F4).
- **Q2. PBS-level models.** (a) Retire them: the PBS forecast is only the feeder sum, and no new PBS-model training is allowed.
  Recommended. (b) Keep PBS models as an unserved comparison benchmark. (c) Keep both served (not recommended: two "PBS forecasts").
- **Q3. GF-9a.** A forecast counts only while its feeder has an effective PBS assignment, in every aggregate including Grids.
  Recommended. Alternative: keep GF-9 as built (an unassigned feeder's forecast counts in its Grid but in no PBS, so Grid totals
  can exceed BREB).
- **Q4. BREB forecast access.** (a) `forecast:zone_read` with an ALL scope (no new permission). Recommended. (b) A new
  permission `forecast:breb_read`.
- **Q5. Feeder detail for PBS users.** (a) A PBS-scoped account sees each contributing feeder's value inside its own PBS
  forecast, only for hours in which the feeder is assigned to that PBS; feeder model details (evaluation, history) stay ALL-only,
  because a moved feeder's model was trained partly on another PBS's data. Recommended. (b) PBS users see only the PBS total.
- **Q6. Evaluation.** (a) GF-6 per feeder gates promotion; the per-PBS summed backtest is reported only; the accuracy view
  scores aggregates on COMPLETE hours; drift runs per feeder model. Recommended. (b) Also require a PBS-level #10 pass of the
  summed backtest before any feeder of that PBS is promoted.

## 8. Work plan after approval

1. Decisions recorded (Q1-Q6 answers, GF-9a, GF-10..). No code before.
2. One pure aggregation module (feeder-hour set to Grid / PBS / Zone / BREB, statuses, GF-9a), replacing `grid_logic` and
   `zone_logic` aggregation with one implementation and property tests: every feeder-hour appears once per hierarchy; the PBS
   totals add up exactly to the Zone and BREB totals; missing never zero.
3. Repository: the F query (one DISTINCT ON over feeder forecasts) plus the assignment and schedule lookup for the hours.
4. Services: PBS (replacing the PBS-model path), Zone (feeder-based), Grid (GF-9a), BREB (new); the forecast job skips
   unassigned target hours; PBS-model training refused (if Q2a).
5. Accuracy on aggregates, per-PBS summed backtest report, feeder drift (needs the drift-table feeder subject: 0041 or folded into
   0040).
6. Frontend: PBS dashboard statuses and contributions, Zone per-PBS breakdown, BREB screen, manuals.
7. Tests: unit and property tests, integration on `bpms_test` (reassignment mid-day and at a day-start change, inactive and
   unassigned feeders, a MEAN target refused, scopes), Playwright, full suites. No commit, push or dev migration without approval.

## 9. Risks

| Risk | Mitigation |
|---|---|
| A feeder-hour counted twice | Every level is a GROUP BY of one deduplicated set F, never a sum of stored aggregates; property tests |
| PBS forecasts become PARTIAL until every feeder has a promoted model | intended (honest); the dashboard says which feeders are missing; dev has no models yet anyway |
| Intervals lost at the PBS level | intervals are off by default and were never validated on real data; aggregate intervals would need their own conformal calibration later |
| Many more models to train and promote | per-feeder runs are one-at-a-time jobs; promotion stays a SUPER_ADMIN action per model |
| Schema already moved (0040) before this revision | 0040's subject columns fit revision 2 unchanged; it is applied only to `bpms_test` |

## 10. Already built (revision 1, uncommitted, verified on `bpms_test` 2026-12-11)


Built as planned; no deviation from sections 2.1-2.5 except: `model_drift_checks` was left unchanged (feeder models are excluded
from drift checks, so it needs no feeder column), and the feeder forecast insert uses the partial index as its explicit conflict
target.

Files: migration `backend/migrations/versions/0040_feeder_forecasting.py`; `app/ml/dataset.py` (`feeder_coverage_days`,
`build_feeder_series`), `app/ml/extract.py` (`build_feeder_dataset`), `app/ml/tasks.py` (`subject_dataset`, per-subject artifact
path and forecast insert), `app/ml/features.py` (`series_of`), `app/ml/quality.py` (summary key); `registry_service.py` (subject
check, `can_access_subject`, promotion by subject), `api_schemas.py`, `models_service.py`, `router_models.py`, `drift_job.py`;
new `grid_logic.py`, `grid_repository.py`, `grid_schemas.py`, `grid_service.py`, routes in `router_forecasts.py`;
`app/core/permissions.py`. Frontend: `GridForecastPage.tsx`, `lib/gridForecast.ts`, Subject column on Models and Training runs,
"Forecast for" in the training dialog (ALL scope only), nav item and route, types and endpoints; four role manuals.

Verification (all on `bpms_test` / local, SYNTHETIC data only):
- backend: ruff format/check and mypy clean; full suite 2101 passed (least-privilege module deselected), including new
  `test_feeder_dataset.py` (6), `test_grid_forecast_logic.py` (11), `test_feeder_forecasting.py` (4: one-subject CHECK and
  unique indexes, viewer grants kept when `forecast:grid_read` is granted, a feeder trained across a PBS reassignment through
  the real worker, promoted, forecast, and absent from PBS views; promotion archives only the same feeder's model),
  `test_grid_forecast_api.py` (3); migration up/down/up passed.
- frontend: typecheck, lint, test:core 447, test:ui all passed, build (159.9 kB of 250 kB), check:contract, check:docs.
- Playwright (Vite :5180 + API on `bpms_test`): full suite 27 passed, 2 skipped (expiry, nginx headers), including the new
  `grid-forecast.spec.ts` (2), which found and led to fixing one axe error (an empty `<dl>`).

Existing tests changed (not weakened): the RBAC matrices gained `forecast:grid_read` for the four GF-7 roles (plus negative checks
for the PBS roles); the 0039 downgrade test asserts "still at the head" instead of the literal `0039`; the interval guard reads
the INSERT constants and also pins the feeder conflict target.

Not real-data validated: dev `bpms` has no migration 0040, no feeder runs, models or forecasts, so every Grid hour there would be
MISSING. See section 5 for the operator actions.

## 11. Revision 2 built (uncommitted, verified on `bpms_test` 2026-12-11, synthetic data only)

Approved answers: Q1 one PBS at a time, each hour uses the assignment effective at that hour (GF-10); Q2 PBS models retired as a
forecasting mechanism, records kept (GF-11); Q3 an unassigned feeder-hour is excluded from every level (GF-9a); Q4 BREB reuses
`forecast:zone_read` for ALL scope (GF-12); Q5 PBS users see their own PBS's feeder values for the hours those feeders were
assigned to it, feeder model details stay ALL-scope (GF-13); Q6 per-feeder promotion (GF-6), PBS aggregate accuracy is
monitoring only (GF-14).

**One engine.** `app/features/forecasting/aggregation.py` (pure) is the only place that attributes, selects and sums:
- attribution (GF-10): a feeder-hour belongs to the PBS whose assignment covers the hour's operational date under that PBS's
  schedule (inclusive ranges; a later `effective_from` wins a theoretical tie); no assignment = excluded everywhere;
- selection (GF-15): one forecast per (feeder, hour) for one target and one lead time (or one origin): latest `generated_at`,
  then highest model version, then highest id; mixed targets raise;
- aggregation: per level from its own feeder set; COMPLETE / PARTIAL (exact Decimal sum of available feeders, never a total) /
  MISSING (no value, never zero); a feeder can never be counted twice (raises); every value carries its `sources`
  (forecast id, feeder, PBS, model, origin, generated_at) and `excluded_unassigned`.
Grid, PBS, Zone and BREB all call it with a different membership test (`grid_member`, `pbs_member`, `zone_member`,
`breb_member`), so the selection and the attribution are the same at every level. Only targets with `feeder_aggregation = SUM`
can be aggregated (409 otherwise). `grid_logic.py`, `grid_repository.py` and `zone_logic.py` are deleted.

**Levels.** PBS `GET /forecasting/pbs/{id}` = sum of attributed feeders (no intervals, GF intervals note); Zone = sum of feeders
attributed to the Zone's PBS, with a per-PBS breakdown; BREB `GET /forecasting/breb` (new; ALL scope) = sum of all attributed
feeders, with a per-Zone breakdown; Grid = sum of the Grid's attributed feeders. Grid and PBS are parallel views and every
response says so; nothing adds them.

**Retirement (GF-11).** Training, promotion and rollback of a PBS model are refused (409 naming GF-11); the scheduler and the
forecast job act on feeder models only (a PBS model's job is skipped); existing PBS models, runs, forecasts and drift checks are
untouched. The forecast job skips feeder rows for hours with no PBS assignment (`skipped_unassigned`).

**Accuracy and drift.** PBS accuracy scores the feeder sum on COMPLETE hours only (`model_version_id` null, `algorithm`
`feeder_sum`, `incomplete_hours_excluded`), never blocks promotion. Migration **0041** gives `model_drift_checks` a `feeder_id`
(exactly one subject, `ck_drift_one_subject`; guard trigger locks it; downgrade refused while feeder checks exist); the drift job
now checks ACTIVE feeder models.

**Frontend.** Shared `AggregateHours.tsx` (Grid, Zone, BREB tables), new BREB page and nav item (`forecast:zone_read`; a non-ALL
account gets an explanation and no request), dashboard shows status, feeder coverage, missing feeders and per-feeder values, draws
only COMPLETE hours, shows no range; training dialog is feeder-only; accuracy shows "Sum of feeder forecasts" and partial hours
left out. Role manuals updated (BREB section for the four REB/super roles; dashboard, Zone, Grid, Models, Training in all seven).

**Tests added** (all SYNTHETIC): `tests/unit/test_feeder_aggregation.py` (every Zone/Grid logic rule ported, historical
reassignment, assignment gaps, operational-date attribution, selection, 40-seed reconciliation property); 
`tests/integration/test_feeder_aggregation_api.py` (historical reassignment, unassigned feeder excluded at every level,
Zone/BREB/Grid reconciliation with traceability, authorization isolation for BREB/GRANTED/PBS roles and GF-13, MEAN target
refused, feeder drift check stored); GF-11 refusal and preservation in `test_registry.py`; the PBS-equals-feeder-sum check in
`test_worker_e2e.py`; 0041 round trip and refused downgrade in `test_migrations.py`; guard tests for no summed intervals and
advisory accuracy; frontend unit and page tests; e2e `grid-forecast.spec.ts` gained a BREB test and `zone-forecast.spec.ts` moved
to feeder fields.

**Not real-data validated.** Dev `bpms` is at 0041 (2026-12-11) but has no feeder model, run or forecast (a read-only check there: 6 feeders expected, all 24 hours MISSING); until feeder models are
trained and promoted on real history, every PBS, Zone, BREB and Grid hour there would be MISSING. Existing ACTIVE PBS models (if
any) stay ACTIVE in the registry but never forecast again.

