# API guide (state after Phase 10)

Base path `/api/v1`. Errors use one envelope: `{"error": {"code", "message", "request_id", "details"?}}`. Lists are paginated
(`limit` 1..200, `offset`) and return `{items, total, limit, offset}`. Authentication: `Authorization: Bearer <access token>`.
Authority (role, permissions, PBS scope) always comes from the database, never from the request. Cross-PBS access returns **404**.
Interactive docs: `/docs` (OpenAPI). The authoritative list of schemas is the OpenAPI document; this guide explains behaviour.

| Area | Endpoint | Permission | Notes |
|------|----------|-----------|-------|
| Auth | `POST /auth/login`, `/auth/refresh`, `/auth/logout`, `GET /auth/me` | - / token | B4: login sets the HttpOnly `bpms_refresh` cookie and returns only `{access_token, token_type, expires_in}`; refresh and logout take NO body (the cookie is the token). The cookie routes need `X-BPMS-CSRF: 1` and a trusted `Origin` (else 403 `csrf_rejected`). Refresh tokens rotate; reuse revokes the family; login is rate limited |
| Master data | `/zones`, `/pbs`, `/grids`, `/feeders`, `/network-assignments` (CRUD), `POST /network-assignments/reassign` | `master_data:read` / `:manage` | scoped reads; reassignment preserves history. `GET /zones?q=` (code or name) and `GET /grids?q=` (code, name or district; combines with `near_*`), `GET /pbs?q=` (code, name or district; combines with `zone_id`, `is_active` and `near_*`), `GET /feeders?q=` (code or name; combines with `grid_id` and `is_active`), `GET /network-assignments?q=` (feeder code or name, grid code, PBS code or name; each assignment once; combines with `grid_id` = the feeder's grid, `feeder_id`, `pbs_id`, `as_of`), max 100 chars: case-insensitive substring, applied before paging; `%`, `_` and `\` are literal |
| Entries | `GET/POST /entries`, `PUT /entries/bulk`, `PATCH /entries/{id}`, `POST /entries/{id}/transitions`, `GET /entries/{id}/revisions` | `entries:*` | optimistic locking via `version`; workflow actions need their own permission |
| Entry summary (HE-1) | `GET /entries/summary?zone_id&pbs_id&grid_id&feeder_id&on&hour_from&hour_to` | `entries:read` | read-only; per PBS and Grid: feeders in force on the operational date, the selected periods of the PBS's own schedule (state at server time) and counts (`not_entered`, `late`, `not_open`, one per status); an ALL-scope account must name `zone_id` (422), a `pbs_id` outside it is 422, outside the scope 404; hours are Asia/Dhaka clock hours 0-23, one bound alone = that hour, from > to wraps past midnight; a PBS without a schedule has `schedule_missing: true` and `counts: null` (never zero). `GET /entries` also takes `grid_id`, `zone_id` and `hour_from` / `hour_to` (the Asia/Dhaka clock hour of each entry's period start, same rule as the summary, on every day of the range; 0-23, else 422); all narrow only, after the scope. |
| Reports | `GET /reports/{pbs,grids,zones,feeders}` (`grain` HOURLY, DAILY, MONTHLY or PERIOD = one row per entity for the whole range, at most 366 days; `feeders` covers only the hours attributed to a PBS the caller may read), `/reports/tou` (`entity` pbs, grid, zone or feeder), `/reports/completeness`, `/reports/missing-data`, `/reports/data-quality` | `reports:read` | statuses via repeated `status=`; place filters `zone_id`, `pbs_id`, `grid_id`, `feeder_id` on every report (REP-2: combined with AND, they only narrow the caller's scope; an id outside it, or unknown, is 404; echoed in `meta.filters`); hour filter `hour_from`, `hour_to` (0-23, Asia/Dhaka clock hour of the period start; one bound alone = that hour; from > to wraps past midnight; averages, maxima, the highest official demand and completeness then cover those hours only, with a warning in `meta.warnings`); warnings in every response |
| Late entries (REP-2 R-7) | `GET /reports/late-entries?date_from&date_to[&status][&zone_id&pbs_id&grid_id&feeder_id&hour_from&hour_to]` | `reports:read` AND `entries:read` (403 otherwise, REP-2-Q2; checked in the service) | one row per PBS and operational date: `entries`, `entries_not_judged` (backfilled legacy rows, never treated as on time), `late_first_recordings`, `late_pct` (of judged entries; null when none), `late_edits` (later value writes flagged late, revision_no > 1), `latest_late_at`, `late_reasons` (the 3 most recent distinct, newest first). No `status=` = every status (lateness is about recording). Same scope and filters as every report; at most 366 days; paged; `meta.grain` `LATE` |
| Targets | `GET/POST /forecasting/target-definitions`, `PATCH/DELETE .../{id}`, `POST .../{id}/approve`, `.../retire` | `forecast:read` / `target_manage` / `target_approve` | approval records the hour convention and sign-off note |
| Data quality | `GET /forecasting/data-quality` | `forecast:read` | works on unapproved targets, labelled experimental |
| Forecast | `GET /forecasting/pbs/{id}` | `forecast:read` | GF-11/GF-10 (revision 2): the PBS forecast is the hourly sum of the forecasts of the feeders assigned to the PBS in each hour (operational date under the PBS's schedule; historical reassignment respected). One target (`target`: the most recently promoted target among the PBS feeders' ACTIVE models, or `target_definition_id`), one origin (the newest with a forecast attributed to this PBS). Each point: `status` COMPLETE/PARTIAL/MISSING, `predicted_mw` (null when MISSING; a PARTIAL value is NOT a PBS total), `available_feeder_count`/`total_feeder_count`, `missing_feeders`, `sources` (feeder, forecast id, model, origin). `lower`/`upper` always null and `intervals_available` false (summed feeder ranges are not a valid PBS range). `active_feeder_models`, `other_active_targets`. `horizon` filter |
| Zone forecast zones | `GET /forecasting/zones` | `forecast:zone_read` | Zones whose forecast the caller may read: all for an ALL scope; otherwise only Zones all of whose PBS are readable (ZF-3); paginated |
| Zone forecast | `GET /forecasting/zones/{zone_id}?forecast_date&target_definition_id&horizon=1` | `forecast:zone_read` | hourly sum of the FEEDER forecasts attributed to the Zone's PBS in each hour (GF-10), one target, one lead time; each hour `COMPLETE` / `PARTIAL` (sum of available feeders, missing feeders named with their PBS) / `MISSING` (`forecast_mw` null), `sources`, `excluded_unassigned`, `breakdown` (each PBS's own status and value; they add up to the Zone value); `daily.available` is always false (ZF-1); a Zone outside the scope is 404; 409 for a target whose `feeder_aggregation` is not SUM |
| BREB forecast | `GET /forecasting/breb?forecast_date&target_definition_id&horizon=1` | `forecast:zone_read` | GF-12: ALL scope only (404 otherwise). Hourly sum of every feeder forecast attributed to a PBS in that hour (each feeder-hour counted once); same hour shape as the Zone forecast with a `breakdown` per Zone; feeders without a PBS assignment in the hour are listed in `excluded_unassigned` and counted nowhere (GF-9a); no daily figure |
| Grid forecast grids | `GET /forecasting/grids` | `forecast:grid_read` | every Grid for an all-PBS (ALL) account; an empty list for any other scope (GF-8); paginated |
| Grid forecast | `GET /forecasting/grids/{grid_id}?forecast_date&target_definition_id&horizon=1` | `forecast:grid_read` | hourly sum of the Grid's FEEDER forecasts (never PBS forecasts) for one target and one lead time (GF-1, GF-5); each hour `COMPLETE` / `PARTIAL` (sum of available feeders only, missing feeders named, per-feeder `sources`) / `MISSING` (`forecast_mw` null); expected feeders = active feeders of the Grid assigned to a PBS in that hour (GF-9a: an unassigned feeder-hour is in `excluded_unassigned` and counts in no total); a Grid and a PBS are parallel views, never added together; no daily section (GF-4); 404 for a non-ALL scope or an unknown Grid |
| Training request subject | `POST /forecasting/training-runs` | `forecast:train` | GF-11: send `feeder_id` (ALL scope only, 404 otherwise); `pbs_id` is refused with 409 (PBS models retired; PBS forecasts are feeder sums). Promote and rollback of a PBS model are refused with 409; existing PBS models, runs and forecasts are kept unchanged as history and never forecast again. Models and runs carry `pbs_id` (null for a feeder subject) and `feeder_id`; a feeder model or run is visible to ALL scopes only (GF-13) |
| Actuals | `GET /forecasting/pbs/{id}/actuals` | `forecast:read` | target definition applied to entries as known now; max 31 days |
| Accuracy | `GET /forecasting/pbs/{id}/accuracy` | `forecast:read` | GF-14/15: scores the PBS feeder-sum against PBS actuals on COMPLETE hours only (group `model_version_id` null, `algorithm` `feeder_sum`, `incomplete_hours_excluded` per group); the `model_version_id` parameter is gone; `drift` is empty (drift runs per feeder model in the drift check); monitoring only, never blocks a feeder promotion; max 90 days |
| Overview (G2) | `GET /forecasting/pbs/{id}/overview?horizon&actuals_days=3&accuracy_days=14` | `forecast:read` | forecast + recent actuals + recent accuracy in one request and one scope check; `actuals` is null without an ACTIVE model, `accuracy` null until a forecast exists; a failed optional section is named in `errors` instead of failing the response |
| Models | `GET /forecasting/models`, `GET /forecasting/models/{id}` | `forecast:read` | list = summaries, detail = full evaluation |
| Registry | `POST /forecasting/models/{id}/promote`, `/rollback`, `/reject` | `forecast:promote` | promote requires explicit criteria; 409 if they fail |
| Training | `POST /forecasting/training-runs` (**202**), `GET /forecasting/training-runs[/{id}]` | `forecast:train` / `forecast:read` | `Location` header; never runs inside the request |
| Ops | `GET /forecasting/status` | `forecast:train` | workers, queue, last successes, alerts |
| Policy | `GET /meta` | any signed-in user | non-secret policy flags for the UI (see below) |
| Help | `GET /help/manual` | any signed-in user | the caller's OWN user manual (see below) |
| Users | `GET /users` (filters `q`, `role`, `pbs_id`, `is_active`), `GET /users/{id}`, `POST /users`, `PATCH /users/{id}`, `POST /users/{id}/reset-password`, `POST /users/{id}/unlock` | `users:read` / `users:manage` | PBS admins see only their own PBS (404 otherwise); rules in `docs/business-rules.md`; temporary passwords are returned once |
| Own password | `POST /auth/change-password` | signed in | body `{current_password, new_password}`; 204; ends every session; clears `must_change_password`; rate-limited. One of only two routes (with `GET /auth/me`) usable while the account holds a temporary password |
| Audit | `GET /audit-logs` (filters `entity_type`, `entity_id`, `actor_user_id`, `action_prefix`, `request_id`, `occurred_from`, `occurred_to`) | `audit:read` (super admin) | newest first; read-only (no write verbs exist); timestamps need a UTC offset |

## Forecast response (`GET /forecasting/pbs/{id}`)
`availability` is `OK`, `NO_ACTIVE_MODEL` or `NO_FORECAST_YET` (HTTP 200 for all three, so a dashboard can render empty states).
The model is in `forecast_model` (`model` would collide with framework names). Points carry `horizon_hours`, `target_ts`,
`predicted_mw`, `lower_mw`/`upper_mw` (`null` unless intervals are enabled AND the model's own evaluation passed the publication rule; then both are set and the response carries `interval_level`, e.g. `0.800`, and `intervals_available: true`) and `data_quality_status`
(`OK`, `DEGRADED_COMPLETENESS`, `STALE_INPUT`). `stale` is true when the forecast is older than `FORECAST_STALE_AFTER_MINUTES`.
GF revision 2: on `GET /forecasting/pbs/{id}` the interval fields above are always null (a PBS forecast is a sum of feeder forecasts and
summed feeder ranges are not a valid PBS range); they still apply to a feeder model's own stored forecasts. If the PBS's feeders have
ACTIVE models for several targets, the most recently promoted target is used and `other_active_targets` says how many others exist;
pass `target_definition_id` to choose.

## Accuracy semantics
Only forecasts whose target interval has completed are scored. Each group has `n_forecasts`, `n_matched`, `matched_pct`, `mae`, `rmse`,
`wape` (null if actuals sum to 0), `bias` (>0 = over-forecast), `bias_pct`, `small_sample` (< 30 matched). Forecasts without a usable
actual are counted but excluded from error metrics (never treated as zero). `horizon_hours = null` is the all-horizons row of a model.

## Promotion criteria (all required, no defaults - open decision #10)
`min_relative_wape_improvement_pct`, `max_abs_bias_pct`, `min_folds`, `min_test_rows`, `required_horizons`. Promotion also needs an
APPROVED target definition and a verified artifact; the previous ACTIVE model is archived in the same transaction.

## Policy flags (`GET /meta`)
Returns an **allowlist** of server settings the UI needs to behave correctly; nothing else. It is defined in
`backend/app/features/meta/logic.py` (`PUBLIC_SETTINGS`), so a setting added to the application later is NOT exposed unless someone
adds it there deliberately.

| Field | Meaning | UI use |
|-------|---------|--------|
| `bulk_entry_max_items` | largest `PUT /entries/bulk` batch | the grid's save batch size |
| `target_approval_require_distinct_user` | approver must differ from creator | explanatory note on the targets screen |
| `business_timezone` | server's business timezone | the app shows a banner if it is not `Asia/Dhaka` (the app does not yet adapt to other zones) |
| `report_default_statuses` | D-02: the central eligibility policy in force (from the database, not a setting) | the status filter's hint |
| `eligibility_policy_version` | D-02: the version of that policy | informational |

The server enforces every one of these again on write; the UI only decides what to offer. If the call fails the UI falls back to defaults
and the server still refuses anything not allowed.

## Not available yet
Exports (CSV is client-side only), a global (multi-PBS) forecast, the dashboard summary endpoint (B5) and multi-factor authentication. (Anomaly flags, forced password change, account lockout and optional prediction intervals exist; see `docs/backlog.md` for the current list.) Accuracy responses also carry `drift`: advisory findings (`code`, `severity` warning|info, `model_version_id`, `message`, `observed`, `expected`, `n`) comparing the window with each model's training-time evaluation; `info` entries explain why nothing could be assessed. Accuracy groups also report `n_interval`, `interval_coverage` and `interval_small_sample`: the LIVE share of scored forecasts carrying bounds whose actual fell inside them (`null` when none did; never `0` for "no sample").


## Anomaly flags (written 2026-11-04, not yet run against PostgreSQL)
Statistical prompts for human review; a flag is not a finding that a value is wrong. Produced by the `ANOMALY_SCAN` worker job.
| Method and path | Permission | Notes |
|---|---|---|
| `GET /api/v1/anomalies` | `reports:read` | Newest first. Filters: `pbs_id`, `feeder_id`, `status` (OPEN/DISMISSED/CONFIRMED), `rule` (SPIKE/FLAT_RUN), `measure` (received_from_grid_mw, local_generation_mw, loadshed_mw, loss_mw, or demand_mw for older flags), `date_from`, `date_to` (business-timezone day of the flagged slot). A PBS-scoped user sees only their PBS; a foreign `pbs_id` is refused. |
| `GET /api/v1/anomalies/{id}` | `reports:read` | 404 for another PBS's flag (existence is not revealed). |
| `POST /api/v1/anomalies/{id}/review` | `entries:approve` | Body `{"status": "DISMISSED"\|"CONFIRMED", "note": "3-1000 chars"}`. Only OPEN flags; 409 if already reviewed (a decision is final); audited as `anomaly.review`. |
| `GET /api/v1/anomaly-settings/flat-run` | `anomalies:configure` + SUPER_ADMIN role | U-8: bounds (60, 10080, default 1440 minutes), the version in force, all versions with `state` (HISTORICAL/CURRENT/SCHEDULED) and `cancellable`, `server_time`. |
| `POST /api/v1/anomaly-settings/flat-run/versions` | `anomalies:configure` + SUPER_ADMIN role | Body `{"threshold_minutes": int, "effective_from": aware datetime, "reason": "3-500 chars"}`; no other field. 422 `threshold_out_of_range` / `effective_in_past`; 409 `effective_conflict` / `nothing_to_change`. Audited. |
| `DELETE /api/v1/anomaly-settings/flat-run/versions/{id}` | `anomalies:configure` + SUPER_ADMIN role | Only a version that has not taken effect (never the baseline): else 409 `flat_run_version_in_force`. Audited. |
Decimals (`observed`, `expected`, `score`) are JSON strings, like the entry values.

## Entry eligibility policy (D-02, verified 2026-12-09 on PostgreSQL 16.16)
| Method and path | Permission | Notes |
|---|---|---|
| `GET /api/v1/eligibility-policy` | `eligibility:configure` + SUPER_ADMIN role | `choices` (SUBMITTED, APPROVED, CORRECTED, LOCKED), `default`, the version in force, all versions with `state` (HISTORICAL/CURRENT/SCHEDULED) and `cancellable`, `server_time`. |
| `POST /api/v1/eligibility-policy/versions` | `eligibility:configure` + SUPER_ADMIN role | Body `{"statuses": [...], "effective_from": aware datetime, "reason": "3-500 chars"}`. 422 `statuses_invalid` (DRAFT, unknown, duplicate, empty) / `effective_in_past`; 409 `effective_conflict` / `nothing_to_change`. Audited. |
| `DELETE /api/v1/eligibility-policy/versions/{id}` | `eligibility:configure` + SUPER_ADMIN role | Only a version that has not taken effect (never the baseline): else 409 `eligibility_version_in_force`. Audited. |

Every report's `meta` carries `eligibility_policy_version` and `statuses_overridden` (true when `status=` differs from the policy).
`POST /forecasting/target-definitions` accepts no `eligible_statuses` (= the policy in force at creation). Training runs expose
`dataset_policy` (policy version, statuses used, `excluded_by_status`).
Worker: `python -m workers.main --types ANOMALY_SCAN` (or no `--types`). It enqueues one scan per UTC hour at most, spaced by `ANOMALY_SCAN_INTERVAL_MINUTES` (default 360), looks back `ANOMALY_SCAN_LOOKBACK_DAYS` (default 3, max 30 per job payload `lookback_days`), and may be limited with payload `pbs_id`.


## Pipeline status additions (2026-11-05)
`GET /api/v1/forecasting/status` now also returns `last_anomaly_scan_success` (timestamp or null) and may raise the alert `STALE_ANOMALY_SCANS` (severity **warning**, never critical: flags are advisory). The alert appears only after at least one `ANOMALY_SCAN` job has ever been scheduled, and only when no scan has succeeded for three scan intervals (`ANOMALY_SCAN_INTERVAL_MINUTES` x 3). A system that never ran a scan is not reported as stale.

## Scheduled drift monitoring in `GET /forecasting/status` (2026-11-25)
The response gains `drift`: `state` (`NEVER_RUN`, `OK`, `STALE`, `FAILED`; describes the scheduled check itself, not the findings), `last_success_at`, `last_attempt_at`, `last_job_status`, `last_job_error` (<= 300 chars, no traceback), `check_date`, `window`, `models_checked`, `counts` (per result status), `models_with_warnings`, and `models` (latest check per model, warnings first, at most 50: `model_version_id`, `pbs_id`, `result_status`, `n_forecasts`, `n_matched`, `findings`, `error`). Result statuses: `DRIFT_DETECTED`, `NO_DRIFT`, `INSUFFICIENT_LIVE_DATA`, `NO_SCORED_FORECASTS`, `NO_TRAINING_BASELINE`, `NO_TRAINING_RANGE`, `CHECK_FAILED`. New alerts: `STALE_DRIFT_CHECKS`, `DRIFT_CHECK_FAILED` (warning), `DRIFT_ADVISORY` (info). Permission unchanged (`forecast:train`). Clients must treat unknown statuses and severities as quiet notes.


## Phase 5 additions (2026-11-27)

| Feature | Endpoint | Access | Notes |
|---|---|---|---|
| B7 | `GET /auth/sessions` | signed in | the caller's own live sessions (id, signed_in_at, last_active_at, expires_at, ip_address, user_agent); never a token |
| B7 | `POST /auth/sessions/current` (cookie + CSRF header, no body) | signed in | which listed session is this browser's; 401 if the token is not the caller's live token |
| B7 | `DELETE /auth/sessions/{id}` | signed in | ends that session's refresh-token family; 404 for an unknown or someone else's id (indistinguishable); audited `auth.session_revoked` |
| B7 | `POST /auth/sessions/revoke-others` (cookie + CSRF header, no body) | signed in | ends every other session of the caller; returns `{revoked}`; audited |
| G1 | `GET /reports/export?kind=entity\|tou\|completeness\|missing\|quality\|late&format=xlsx\|pdf\|csv&date_from&date_to&status&entity=pbs\|grid\|zone\|feeder&grain&tou_grain&group_by&holiday_revision&entity_id&zone_id&pbs_id&grid_id&feeder_id&hour_from&hour_to` | `reports:read` | REP-2 R-4: the WHOLE report of any kind as a file; each kind calls the same service as its JSON endpoint, so scope, validation, filters and rows are identical (`grain` for kind=entity, `tou_grain`/`holiday_revision` for tou, `group_by` for completeness; kind=late also needs `entries:read`, 403 with no audit row otherwise; `entity_id` names the filter of the report's own entity, a different value in that filter is 422). Row limits (REP-2-Q4): CSV 200,000, Excel 20,000, PDF 5,000; above them 422 asking to narrow the filters, with no file and no audit row. Every file prints the period, statuses and policy version, the filters as codes (`Filters: Zone ZA, 08:00 to 09:59`), the account's reach (`Data you may read: ...`), the hours and the warnings; Excel repeats them on an `About` sheet, CSV as `#` lines after a UTF-8 BOM. CSV is streamed; text cells starting with = + - @ tab or CR get a leading `'`; a missing value is empty, never 0. File name `bpms-<report>[-zone-ZA...][-hA-B]-<from>-<to>.<format>`. With an hour filter the peak columns read "Highest in selected hours" (REP-2-Q1). Audited `reports.export` before the file is sent: kind, format, detail, entity, dates, requested statuses, filters, row count; never values |
| G3 | `GET /pbs` and `GET /grids` with `near_lat`, `near_lon`, `radius_km` | `master_data:read` | all three or none; radius 0-500 km; nearest first; features without a point never match; straight-line distance, not electrical connectivity |
| F8 | `GET /metrics` (no `/api/v1` prefix) | `Authorization: Bearer <METRICS_TOKEN>` | Prometheus text 0.0.4; 404 unless `METRICS_TOKEN` is set; operational numbers only |

An access token already issued keeps working after its session is revoked until it expires (`ACCESS_TOKEN_EXPIRE_MINUTES`); only the refresh token dies immediately.

### Metrics exposed by `/metrics`
`bpms_pipeline_healthy`, `bpms_active_models`, `bpms_queue_ready_jobs`, `bpms_queue_oldest_ready_age_seconds` (absent when nothing is due), `bpms_jobs_failed_24h`, `bpms_last_success_timestamp_seconds{job}` (absent for a job that never succeeded), `bpms_worker_last_seen_timestamp_seconds{worker}`, `bpms_alerts{severity}`, `bpms_anomaly_flags_open`, `bpms_http_requests_total{method,route,status_class}` and `bpms_http_request_duration_seconds` (route TEMPLATES only; per API process). Example Prometheus job: `scheme: http`, `metrics_path: /metrics`, `authorization: {type: Bearer, credentials: <token>}`; serve it only on an internal network or behind TLS.

## Holiday calendar coverage for forecasting (D-07, verified 2026-12-09 on PostgreSQL 16.16)
| Method and path | Permission | Notes |
|---|---|---|
| `GET /api/v1/holiday-coverage` | `schedules:read` | `{current, versions, calendar_revision, holidays_in_coverage}`; `current` null = nothing ever declared. |
| `POST /api/v1/holiday-coverage/versions` | `schedules:manage` + SUPER_ADMIN role | Body `{"covered_from": date, "covered_to": date (inclusive), "reason": "3-500 chars"}`, or both dates null to withdraw. Applies immediately; 201. 409 `nothing_to_change`; 422 one date only or a backwards range. Audited `holiday_coverage.change`. |

`GET /forecasts/...` responses carry `holiday_calendar_revision` and `holiday_coverage_version` (null for models without the holiday
feature). New training fails (`HolidayCoverageError`, not retried) while the history is not covered.

## Delegated user administration (D-05, verified 2026-12-09 on PostgreSQL 16.16)
| Method and path | Permission | Notes |
|---|---|---|
| `GET /api/v1/admin-delegation/current` | `users:manage` | What PBS admins may do now: `{version_no, roles, actions, grants: [{role, action}]}`. |
| `GET /api/v1/admin-delegation` | `admin_delegation:manage` + SUPER_ADMIN role | Current version and full history (newest first). |
| `POST /api/v1/admin-delegation/versions` | `admin_delegation:manage` + SUPER_ADMIN role | Body `{"grants": [{"role": "PBS_OPERATOR" or "REPORT_VIEWER", "action": "CREATE"/"EDIT"/"DEACTIVATE"/"RESET_PASSWORD"/"UNLOCK"}], "reason": "3-500 chars"}` = the COMPLETE new matrix; applies immediately; 201. 409 `nothing_to_change`; 422 `grants_duplicate` or any other role/action. Audited `admin_delegation.change`. |

`/users` writes by a PBS admin are checked against the version in force: create = CREATE on the role; rename = EDIT; `is_active`
change = DEACTIVATE; role change = EDIT on the old role and CREATE on the new one; reset-password = RESET_PASSWORD; unlock = UNLOCK.
Refusals are 403.

## Report viewer access to other PBS (D-04, verified 2026-12-09 on PostgreSQL 16.16)
| Method and path | Permission | Notes |
|---|---|---|
| `GET /api/v1/report-viewer-access` | `report_access:manage` + SUPER_ADMIN role | Paged. Filters `user_id`, `pbs_id`, `include_ended` (default: only grants that apply now). `state` = ACTIVE / ENDED / REVOKED; `revoked_by` null with `revoked_at` set = automatic. |
| `POST /api/v1/report-viewer-access` | `report_access:manage` + SUPER_ADMIN role | Body `{"user_id", "pbs_id", "valid_to": date or null (inclusive, Asia/Dhaka), "reason": "3-500 chars"}`. 422 `not_report_viewer` / `user_inactive` / `no_home_pbs` / `home_pbs` / `viewer_role_not_read_only` / `valid_to_in_past`; 409 `already_granted`; 404 unknown user or PBS. Audited. |
| `POST /api/v1/report-viewer-access/{id}/revoke` | `report_access:manage` + SUPER_ADMIN role | Body `{"reason": "3-500 chars"}`; 409 `already_revoked`. Takes effect on the viewer's next request. Audited. |

`GET /auth/me` returns `extra_pbs_ids` (the PBS granted now, home PBS not included). Lists and reports without a PBS filter cover the home
PBS plus these; asking for any other PBS is 404.

## User manual (`GET /help/manual`, 2026-12-11, tested on `bpms_test`)

Returns the signed-in user's own manual as structured JSON, never HTML: `{ "manual": { role, title, description, sections }, "reason": null }`.
Each section has `id`, `title`, `level` (2 or 3), `route` (the app page it documents, or null) and `blocks` (paragraph, note, list,
table; text as spans of kind text, strong, code or link, where a link's `href` is always an app route).

- No parameters of any kind. The server picks the manual from the account's role in the database and removes the sections that need a
  permission the account does not hold now (as `Principal.has`, so reserved permissions count only for a super admin).
- `{ "manual": null, "reason": "no_single_role" }` when the account does not have exactly one known role (B9);
  `"not_available"` when that role's manual is not written yet. No other manual and no list of manuals is ever returned.
- 401 without a session; 403 `password_change_required` while a temporary password must be changed.
- Not audited (read-only, nothing sensitive). Manuals: `backend/app/features/help/manuals/` (see `docs/user-manuals/README.md`).

