// API response/request shapes (hand-written from the backend contract in docs/api-guide.md).
// After the backend boots, regenerate/verify against /openapi.json (`npm run gen:api` writes src/api/schema.d.ts).
import type { CurrentUser } from "../lib/permissions.ts";

export type { CurrentUser };
export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}
/** B4: no refresh token here; the server keeps it in an HttpOnly cookie. */
export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

export interface Zone { id: number; code: string; name: string }
export interface Pbs {
  id: number; zone_id: number; code: string; name: string;
  address_line: string | null; division: string | null; district: string | null; upazila: string | null;
  postal_code: string | null; contact_phone: string | null; contact_email: string | null;
  latitude: number | null; longitude: number | null; service_area: GeoJson | null; is_active: boolean;
}
export interface Grid {
  id: number; code: string; name: string; address_line: string | null; division: string | null;
  district: string | null; upazila: string | null; elevation_m: string | null;
  latitude: number | null; longitude: number | null; site_boundary: GeoJson | null; is_active: boolean;
}
export interface Feeder { id: number; grid_id: number; code: string; name: string; is_active: boolean }
export interface Assignment { id: number; feeder_id: number; pbs_id: number; effective_from: string; effective_to: string | null }
export interface GeoJson { type: string; coordinates: unknown }

export interface Entry {
  /** entry_hour: the legacy hour label, null when the period is not on the 00:00/60-minute grid (Task 10, migration 0036). */
  id: number; assignment_id: number; feeder_id: number; pbs_id: number; entry_date: string; entry_hour: number | null;
  received_from_grid_mw: string | null; local_generation_mw: string | null; loadshed_mw: string | null; demand_mw: string | null;
  loss_mw: string | null;
  /** DEM-1: demand_mw is read-only. ENTERED = historical operator-typed value; DERIVED = Gen + Grid + Load Shed + Loss (server). */
  demand_source: "ENTERED" | "DERIVED";
  status: string; version: number; entered_by: number; updated_by: number | null;
  submitted_by: number | null; submitted_at: string | null; approved_by: number | null; approved_at: string | null;
  created_at: string; updated_at: string;
  /** Operational time (Task 6). null / false for entries that pre-date it. `entry_date`/`entry_hour` keep their meaning. */
  period_start_at?: string | null; period_end_at?: string | null; operational_date?: string | null; period_number?: number | null;
  schedule_version_id?: number | null; is_late?: boolean; late_reason?: string | null; first_recorded_at?: string | null;
}
export interface EntryRevision {
  revision_no: number; received_from_grid_mw: string | null; local_generation_mw: string | null;
  loadshed_mw: string | null; demand_mw: string | null; loss_mw: string | null; status: string; changed_by: number | null;
  change_reason: string | null; recorded_at: string;
  /** Task 6: when the server received this write (null for revisions older than the migration) and whether it was a late write. */
  server_received_at?: string | null; is_late_write?: boolean;
  /** DEM-1: origin of this revision's demand. */
  demand_source?: "ENTERED" | "DERIVED";
}
export interface BulkItemResult {
  index: number; outcome: string; entry_id: number | null; error: { code: string; message: string } | null;
  /** This write was late (the request-level late_reason was used). */
  late?: boolean;
}

// ---- operational time (Task 6/7) -------------------------------------------------------------------------------------
/** SUPERSEDED (U-5): the PBS's next schedule has taken over this period's time; it cannot be written. */
export type PeriodStateName = "NOT_ENDED" | "ENDED_ON_TIME_WINDOW" | "ENDED_LATE" | "SUPERSEDED";
export interface EffectivePeriod { period_number: number; label: string; start_at: string; end_at: string; deadline_at: string; state: PeriodStateName }
export interface ScheduleSummary {
  /** The immutable schedule VERSION id (what entries store as schedule_version_id). */
  id: number; schedule_id: number; schedule_key: string; version_no: number; timezone: string; day_start: string;
  period_minutes: number; period_convention: string;
  /** The GLOBAL grace in force now (U-10), not a per-schedule value. */
  grace_minutes: number; late_entry_policy: string;
}
export interface EffectiveSchedule {
  pbs_id: number; on: string;
  /** The authoritative server clock: displayed only; the server alone decides availability and lateness. */
  server_time: string;
  schedule: ScheduleSummary; operational_date: string; periods: EffectivePeriod[];
}
export interface OperationalVersion {
  id: number; schedule_id: number; version_no: number; timezone: string; day_start: string; day_start_minute: number;
  period_minutes: number; period_convention: string; grace_minutes: number; late_entry_policy: string; description: string | null; created_at: string;
}
/** B8 (U-7): a PBS with NO schedule of one kind on a date. Nothing is ever assigned automatically. */
export type CoverageStatus = "NEVER_ASSIGNED" | "STARTS_LATER" | "ENDED" | "GAP";
export interface UnscheduledPbs { pbs_id: number; code: string; name: string; status: CoverageStatus; next_start: string | null; last_end: string | null }
export interface ScheduleCoverage {
  kind: "OPERATIONAL" | "TOU"; as_of: string; pbs_total: number; covered_total: number; unscheduled_total: number; limit: number; offset: number;
  items: UnscheduledPbs[];
}
/** B1 (U-5, U-10): the one global, versioned grace period. `state` and `cancellable` are decided by the server clock. */
export interface GraceVersion {
  id: number; version_no: number; grace_minutes: number; effective_from: string; reason: string; created_by: number | null; created_at: string;
  state: "HISTORICAL" | "CURRENT" | "SCHEDULED"; cancellable: boolean;
}
export interface GraceOverview { server_time: string; minimum: number; maximum: number; default: number; current: GraceVersion; versions: GraceVersion[] }

/** U-8: the one global, versioned flat-run threshold (elapsed minutes). `state` and `cancellable` are decided by the server clock. */
export interface FlatRunVersion {
  id: number; version_no: number; threshold_minutes: number; effective_from: string; reason: string; created_by: number | null; created_at: string;
  state: string; cancellable: boolean;
}
/** D-02: one version of the central entry-eligibility policy (which workflow statuses count as evidence). */
export interface EligibilityVersion {
  id: number; version_no: number; statuses: string[]; effective_from: string; reason: string; created_by: number | null; created_at: string;
  state: string; cancellable: boolean;
}
export interface EligibilityOverview { server_time: string; choices: string[]; default: string[]; current: EligibilityVersion; versions: EligibilityVersion[] }
export interface FlatRunOverview { server_time: string; minimum: number; maximum: number; default: number; current: FlatRunVersion; versions: FlatRunVersion[] }
export interface OperationalVersionCreate {
  timezone: string; day_start: string; period_minutes: number; period_convention: string; grace_minutes: number;
  late_entry_policy: string; description?: string | null;
}
export interface OperationalSchedule { id: number; schedule_key: string; description: string | null; created_at: string; versions: OperationalVersion[] }
export interface PbsScheduleAssignment {
  id: number; pbs_id: number; schedule_version_id: number; effective_from: string; effective_to: string | null; created_at: string; updated_at: string;
}
// ---- TOU administration (Task 7; SUPER_ADMIN to manage) ------------------------------------------------------------------
export interface TouBand { id: number; day_type: string; category: string; start_minute: number; duration_minutes: number }
export interface TouBandIn { day_type: string; category: string; start_minute: number; duration_minutes: number }
export interface TouVersion {
  id: number; tou_schedule_id: number; version_no: number; timezone: string; status: string; description: string | null;
  activated_by: number | null; activated_at: string | null; created_at: string;
  /** Filled by the detail endpoints only (empty in the schedule list). */
  bands: TouBand[];
}
export interface TouSchedule { id: number; schedule_key: string; description: string | null; created_at: string; versions: TouVersion[] }
export interface TouValidation { valid: boolean; problems: { kind: string; day_type: string; from_minute: number | null; to_minute: number | null }[] }
export interface TouHoliday {
  id: number; holiday_date: string; name: string; added_by: number | null; added_at: string; add_reason: string | null;
  revoked_by: number | null; revoked_at: string | null; revoke_reason: string | null;
}
export interface TouHolidayRevision {
  revision_no: number; action: string; holiday_entry_id: number; holiday_date: string; changed_by: number | null; changed_at: string;
  reason: string | null; retroactive: boolean;
}
export interface TouAssignment {
  id: number; pbs_id: number; tou_schedule_version_id: number; effective_from: string; effective_to: string | null; created_at: string; updated_at: string;
}
export interface TouAssignmentHistory {
  assignment_id: number; revision_no: number; event: string; pbs_id: number; tou_schedule_version_id: number; effective_from: string;
  effective_to: string | null; previous_effective_to: string | null; recorded_at: string; changed_by: number | null; reason: string | null;
}
export interface AssignMissingResult { pbs_id: number; outcome: string; assignment_id: number | null; code: string | null; message: string | null }
export interface BulkResponse { results: BulkItemResult[]; created: number; updated: number; unchanged: number; rejected: number }

export interface ReportMeta {
  entity: string; grain: string; statuses: string[]; date_from: string; date_to: string; aggregation: string;
  range_capped_to: string | null; note: string | null; warnings: string[];
  eligibility_policy_version: number; statuses_overridden: boolean;   // D-02
  /** REP-2: the filters the server applied (absent on older servers). */
  filters?: ReportFilterEcho;
}
/** REP-2: Zone / PBS / Grid / Feeder ids and the hour filter a report was computed for. */
export interface ReportFilterEcho {
  zone_id: number | null; pbs_id: number | null; grid_id: number | null; feeder_id: number | null;
  hour_from: number | null; hour_to: number | null;
}
export interface ReportPage<T> { meta: ReportMeta; items: T[]; total: number; limit: number; offset: number }
export interface EntityRef { entity_id: number; entity_code: string; entity_name: string }
/** Task 10: one Asia/Dhaka CLOCK hour (`entry_date` + `entry_hour` = `hour_start_at`); for periods shorter than 60 minutes a feeder's
 * hour is the mean of its periods, used only when all are present (`partial_feeder_hours` counts those left out). */
export interface HourlyRow extends EntityRef {
  entry_date: string; entry_hour: number; hour_start_at: string; partial_feeder_hours: number; received_from_grid_mw: string | null; local_generation_mw: string | null;
  loadshed_mw: string | null; loss_mw: string | null; entered_demand_mw: string | null; feeders_reporting: number; entries_count: number;
  /** Official demand = Gen + Grid + Load Shed + Loss; null when any entry of the hour lacks a component (never zero-filled). */
  official_demand_mw: string | null; official_demand_incomplete_entries: number;
}
export interface DailyRow extends EntityRef {
  entry_date: string; hours_reporting: number; entries_count: number;
  received_from_grid_avg_mw: string | null; received_from_grid_peak_mw: string | null;
  local_generation_avg_mw: string | null; local_generation_peak_mw: string | null;
  loadshed_avg_mw: string | null; loadshed_peak_mw: string | null; loss_avg_mw: string | null; loss_peak_mw: string | null;
  entered_demand_avg_mw: string | null; entered_demand_peak_mw: string | null;
  /** U-13: peak demand = the highest hourly official demand; hours without one are excluded and counted. */
  official_demand_avg_mw: string | null; peak_demand_mw: string | null; peak_demand_hour: number | null;
  demand_hours_complete: number; demand_hours_incomplete: number;
}
/** One calendar month (`month` = its first day). Per-measure values are averages and maxima of the hourly totals. */
export interface MonthlyRow extends EntityRef {
  month: string; days_reporting: number; hours_reporting: number; entries_count: number;
  received_from_grid_avg_mw: string | null; received_from_grid_max_mw: string | null;
  local_generation_avg_mw: string | null; local_generation_max_mw: string | null;
  loadshed_avg_mw: string | null; loadshed_max_mw: string | null; loss_avg_mw: string | null; loss_max_mw: string | null;
  entered_demand_avg_mw: string | null; entered_demand_max_mw: string | null;
  official_demand_avg_mw: string | null; peak_demand_mw: string | null; peak_demand_date: string | null; peak_demand_hour: number | null;
  demand_hours_complete: number; demand_hours_incomplete: number;
}
/** REP-2 whole period: one row per entity for the requested range (the monthly fields without the month). */
export type PeriodRow = Omit<MonthlyRow, "month">;
/** Task 8 TOU report: each entry classified by its own PBS's TOU schedule and the pinned national holiday calendar. */
export interface TouMeta {
  entity: string; grain: string; statuses: string[]; eligibility_policy_version: number; statuses_overridden: boolean;
  date_from: string; date_to: string; holiday_calendar_revision: number; holiday_calendar_is_current: boolean;
  tou_schedule_version_ids: number[]; buckets: string[]; warnings: string[];
  filters?: ReportFilterEcho;   // REP-2
}
export interface TouRow extends EntityRef {
  period_date: string | null; hour_of_day: number | null; day_type: string; bucket: string;
  hours_count: number; entries_count: number; holiday_fallback_hours: number;
  received_from_grid_avg_mw: string | null; received_from_grid_max_mw: string | null;
  local_generation_avg_mw: string | null; local_generation_max_mw: string | null;
  loadshed_avg_mw: string | null; loadshed_max_mw: string | null; loss_avg_mw: string | null; loss_max_mw: string | null;
  entered_demand_avg_mw: string | null; entered_demand_max_mw: string | null;
  official_demand_avg_mw: string | null; peak_demand_mw: string | null; peak_demand_date: string | null; peak_demand_hour: number | null;
  demand_hours_complete: number; demand_hours_incomplete: number;
}
export interface TouReportPage { meta: TouMeta; items: TouRow[]; total: number; limit: number; offset: number }
/** Task 10: counted in periods of each feeder-day's own schedule (24 a day on the 00:00/60-minute grid). */
export interface CompletenessRow extends EntityRef {
  expected_periods: number; present_periods: number; any_status_periods: number; completeness_pct: string | null;
}
/** GET /entries/summary (HE-1). Counts are null when the PBS has no operational schedule on the date (never zero). */
export interface EntrySummaryCounts {
  feeders: number; cells: number; not_entered: number; late: number; not_open: number;
  draft: number; submitted: number; approved: number; corrected: number; locked: number;
}
export interface EntrySummaryPeriod {
  period_number: number; label: string; start_at: string; end_at: string; deadline_at: string;
  state: "NOT_ENDED" | "ENDED_ON_TIME_WINDOW" | "ENDED_LATE" | "SUPERSEDED";
}
export interface EntrySummaryFeeder { feeder_id: number; feeder_code: string; assignment_id: number }
export interface EntrySummaryGrid {
  grid_id: number; grid_code: string; grid_name: string; feeders: EntrySummaryFeeder[]; counts: EntrySummaryCounts | null;
}
export interface EntrySummaryPbs {
  pbs_id: number; pbs_code: string; pbs_name: string; zone_id: number; schedule_missing: boolean;
  schedule_version_id: number | null; period_minutes: number | null; periods: EntrySummaryPeriod[];
  counts: EntrySummaryCounts | null; grids: EntrySummaryGrid[];
}
export interface EntrySummary {
  /** The operational date and the server clock the period states were judged at. */
  on: string; server_time: string; zone_id: number | null; hour_from: number | null; hour_to: number | null;
  pbs: EntrySummaryPbs[];
}

/** REP-2 R-7: late writes of one PBS on one operational date (reports:read AND entries:read). */
export interface LateRow {
  entry_date: string; pbs_id: number; pbs_code: string; pbs_name: string; entries: number;
  /** Recorded before lateness was tracked (backfilled legacy rows): neither late nor on time, left out of `late_pct`. */
  entries_not_judged: number; late_first_recordings: number;
  /** Late first recordings as a % of the judged entries; null when none were judged (never 0). */
  late_pct: string | null; late_edits: number; latest_late_at: string | null;
  /** The most recent distinct late reasons (operator free text), newest first. */
  late_reasons: string[];
}

export interface MissingRow {
  entry_date: string; pbs_id: number; pbs_code: string; grid_id: number; grid_code: string; feeder_id: number;
  feeder_code: string; period_minutes: number; periods_expected: number; periods_present: number; periods_missing: number;
  /** 1-based period numbers of the operational day; `missing_periods_compact` gives them as wall-clock ranges ("00:00-03:00"). */
  missing_periods: number[]; missing_periods_compact: string; periods_in_other_statuses: number;
}

export interface TargetDefinition {
  id: number; name: string; version: number; description: string; source_semantics: string;
  spec: Record<string, unknown>; feeder_aggregation: string; eligible_statuses: string[];
  hour_convention: string | null; timezone: string; status: string; created_by: number;
  approved_by: number | null; approved_at: string | null; approval_note: string | null; retired_at: string | null;
  created_at: string; updated_at: string;
}
export interface DataQualityResponse {
  target: { id: number; name: string; version: number; status: string };
  official: boolean; experimental: boolean; hour_convention_used: string; hour_convention_source: string;
  as_of: string; date_from: string; date_to: string; partial_policy: string; dataset_hash: string; rows: number;
  entries_considered: number; pbs: Record<string, unknown>[]; warnings: string[];
}

export interface ModelBrief {
  id: number; algorithm: string; status: string; target_definition_id: number; target_name: string;
  target_version: number; promoted_at: string | null; dataset_hash: string;
}
/** GF revision 2 (GF-10..GF-15): every forecast level is a sum of FEEDER forecasts. MW values are decimal strings as sent. */
export type AggStatus = "COMPLETE" | "PARTIAL" | "MISSING";
export type ZoneHourStatus = AggStatus;
/** One stored feeder forecast that went into a sum, with the PBS the feeder was assigned to in that hour (traceability). */
export interface AggSource {
  forecast_id: number; feeder_id: number; feeder_code: string; grid_id: number; pbs_id: number; pbs_code: string;
  predicted_mw: string; model_version_id: number; horizon_hours: number; forecast_origin: string; generated_at: string;
  data_quality_status: string;
}
export interface AggMissingFeeder { feeder_id: number; feeder_code: string; pbs_id: number; pbs_code: string; is_active: boolean }
/** GF-9a: a forecast of a feeder with no PBS assignment in that hour: listed, never summed. */
export interface AggExcluded { forecast_id: number; feeder_id: number; feeder_code: string; predicted_mw: string; model_version_id: number; reason: "NO_PBS_ASSIGNMENT" }
/** A child group's own hour (a PBS inside a Zone, a Zone inside BREB), computed from its own feeders. */
export interface AggGroupHour {
  kind: "PBS" | "ZONE"; id: number; code: string; status: AggStatus; forecast_mw: string | null;
  available_feeder_count: number; total_feeder_count: number;
}
export interface AggHour {
  hour_start_at: string; local_hour: number; status: AggStatus;
  /** COMPLETE: the total; PARTIAL: the sum of the available feeders ONLY (not a total); MISSING: null (never zero). */
  forecast_mw: string | null;
  available_feeder_count: number; total_feeder_count: number;
  missing_feeders: AggMissingFeeder[]; sources: AggSource[];
  excluded_unassigned: AggExcluded[]; breakdown: AggGroupHour[];
}
export interface AggSummary { complete_hours: number; partial_hours: number; missing_hours: number }
export interface TargetBrief { id: number; name: string; version: number; status: string }
/** One hour of a PBS forecast = the sum of the feeders assigned to the PBS in that hour (GF-11). Never carries bounds (GF-15). */
export interface ForecastPoint {
  horizon_hours: number; target_ts: string; status: AggStatus;
  /** COMPLETE: the PBS total; PARTIAL: the available feeders only (not a PBS total); MISSING: null. */
  predicted_mw: string | null;
  lower_mw: string | null; upper_mw: string | null;
  data_quality_status: string | null;
  available_feeder_count: number; total_feeder_count: number;
  missing_feeders: AggMissingFeeder[]; sources: AggSource[];
}
export type Availability = "OK" | "NO_ACTIVE_MODEL" | "NO_FORECAST_YET";
export interface PbsForecast {
  pbs_id: number; availability: Availability;
  /** The target the forecast is for (the target of the most recently promoted ACTIVE feeder model, unless one was chosen). */
  target: TargetBrief | null;
  /** ACTIVE models of this PBS's feeders for the target; further targets with ACTIVE feeder models. */
  active_feeder_models: number; other_active_targets: number;
  forecast_origin: string | null; generated_at: string | null; input_cutoff: string | null;
  data_quality_status: string | null; stale: boolean | null; points: ForecastPoint[];
  /** Always false since GF-15: summed feeder intervals are not a valid PBS interval. */
  intervals_available: boolean; notes: string[];
  interval_level?: string | null;
}
/** C6 Zone forecast (ZF-1..ZF-4), computed from feeder forecasts since GF revision 2; `breakdown` = each PBS's own hour. */
export interface ZoneRef { id: number; code: string; name: string }
export interface ZonePbs { id: number; code: string; name: string; is_active: boolean }
export type ZoneForecastHour = AggHour;
export interface ZoneForecast {
  zone_id: number; zone_code: string; zone_name: string; forecast_date: string; timezone: string;
  target: TargetBrief; horizon_hours: number; unit: "MW";
  pbs: ZonePbs[]; hours: AggHour[]; summary: AggSummary;
  daily: { available: false; reason: string }; generated_at: string | null; notes: string[];
}
/** GF-12 BREB forecast: every counted feeder forecast once; `breakdown` = each Zone's own hour. Hourly only. */
export interface BrebForecast {
  forecast_date: string; timezone: string; target: TargetBrief; horizon_hours: number; unit: "MW";
  zones: ZoneRef[]; hours: AggHour[]; summary: AggSummary; generated_at: string | null; notes: string[];
}
/** GF Grid forecast: sum of the Grid's FEEDER forecasts per hour (GF-9a: only assigned feeder-hours count). Hourly only. */
export interface GridRef { id: number; code: string; name: string; is_active: boolean }
export interface GridFeeder { id: number; code: string; name: string; is_active: boolean; grid_id: number }
export type GridForecastHour = AggHour;
export interface GridForecast {
  grid_id: number; grid_code: string; grid_name: string; grid_is_active: boolean; forecast_date: string; timezone: string;
  target: TargetBrief; horizon_hours: number; unit: "MW";
  feeders: GridFeeder[]; hours: AggHour[]; summary: AggSummary;
  generated_at: string | null; notes: string[];
}
export interface ActualPoint { ts: string; value_mw: number | null; status: string; feeders_expected: number; feeders_reporting: number }
/** G2: the whole dashboard in one response. actuals/accuracy are null when not applicable or when that section failed (see errors). */
export interface ForecastOverview {
  pbs_id: number; as_of: string; forecast: PbsForecast; actuals: Actuals | null; accuracy: Accuracy | null;
  errors: Record<string, string>;
}

/** B7: one signed-in device/browser. `id` is opaque; no token is ever returned. */
export interface SessionInfo {
  id: string; signed_in_at: string; last_active_at: string; expires_at: string; ip_address: string | null; user_agent: string | null;
}

export interface Actuals {
  pbs_id: number; target_definition_id: number; target_status: string; official: boolean; hour_convention: string;
  as_of: string; date_from: string; date_to: string; points: ActualPoint[]; warnings: string[];
}
export interface AccuracyGroup {
  /** null = the PBS aggregate (sum of its feeders' forecasts, algorithm "feeder_sum"; GF-14). */
  model_version_id: number | null; algorithm: string; target_definition_id: number; horizon_hours: number | null;
  n_forecasts: number; n_matched: number; matched_pct: number | null; mae: number | null; rmse: number | null;
  wape: number | null; bias: number | null; bias_pct: number | null; small_sample: boolean;
  /** Live coverage of published bounds: scored forecasts that carried bounds, and the share whose actual fell inside them. */
  n_interval?: number; interval_coverage?: number | null; interval_small_sample?: boolean;
  /** GF-15: hours not COMPLETE (a feeder forecast missing) are never scored; counted here. */
  incomplete_hours_excluded?: number;
}
/** An advisory observation about a model's live behaviour (backend app/ml/drift.py). Only severity "warning" is a finding; "info" explains why nothing could be assessed. */
export interface DriftFinding {
  code: string; severity: string; model_version_id: number; message: string;
  observed?: number | null; expected?: number | null; n?: number | null;
}
export interface Accuracy {
  pbs_id: number; date_from: string; date_to: string; as_of: string; groups: AccuracyGroup[];
  forecasts_pending: number; warnings: string[];
  drift?: DriftFinding[];
}
export interface ModelOut {
  /** GF: exactly one of pbs_id / feeder_id names the subject (a feeder model is visible to all-PBS accounts only). */
  id: number; target_definition_id: number; pbs_id: number | null; feeder_id?: number | null; training_run_id: number; algorithm: string; status: string;
  dataset_hash: string; data_cutoff: string; evaluation_summary: EvaluationSummary | null;
  acceptance: Record<string, unknown> | null; supersedes_id: number | null; promoted_by: number | null;
  promoted_at: string | null; archived_at: string | null; archive_reason: string | null; created_at: string;
}
export interface EvaluationSummary {
  candidate: { n: number; mae: number | null; rmse: number | null; wape: number | null; bias: number | null; bias_pct: number | null };
  best_baseline: string | null; improvement_vs_best_baseline_pct: number | null; n_folds_used: number | null;
  test_rows: number | null; span_days: number | null; limitations: string[];
  horizon_1: HorizonSummary | null; horizon_24: HorizonSummary | null;
}
export interface HorizonSummary { horizon: number; n: number; wape: number | null; mae: number | null; improvement_vs_best_baseline_pct: number | null }
export interface ModelDetail extends ModelOut {
  evaluation: Record<string, unknown>; feature_spec: Record<string, unknown>; hyperparameters: Record<string, unknown>;
}
export interface TrainingRun {
  id: number; target_definition_id: number; pbs_id: number | null; feeder_id?: number | null; status: string; requested_by: number; job_id: number | null;
  date_from: string; date_to: string; model_name: string; data_cutoff: string | null; dataset_hash: string | null;
  dataset_policy: Record<string, unknown> | null;   // D-02: eligibility policy version, statuses used, exclusions per status
  metrics: Record<string, unknown> | null; error: string | null; model_version_id: number | null;
  created_at: string; started_at: string | null; finished_at: string | null;
}
export interface PromoteRequest {
  min_relative_wape_improvement_pct: number; max_abs_bias_pct: number; min_folds: number; min_test_rows: number;
  required_horizons: number[];
}
/** One model's latest scheduled drift check (backend model_drift_checks). `result_status` is an open vocabulary: unknown values are shown quietly. */
export interface DriftModelRow {
  model_version_id: number; pbs_id: number; result_status: string; n_forecasts: number; n_matched: number;
  findings: DriftFinding[]; error: string | null;
}
/** The scheduled drift monitoring section of GET /forecasting/status. `state` is about the CHECK (never run / ok / stale / failed), not the findings. */
export interface DriftMonitoring {
  state: string; interval_hours: number; stale_after_hours: number;
  last_success_at: string | null; last_attempt_at: string | null; last_job_status: string | null; last_job_error: string | null;
  check_date: string | null; window: { start: string; end: string } | null; advisory_note: string;
  models_checked: number; counts: Record<string, number>; models_shown: number; models: DriftModelRow[]; models_with_warnings: number;
}
export interface PipelineAlert { code: string; severity: "info" | "warning" | "critical"; message: string }
export interface PipelineStatus {
  as_of: string; active_models: number; last_forecast_success: string | null; last_train_success: string | null;
  /** Absent on a server that predates data-flag scans. */
  last_anomaly_scan_success?: string | null;
  /** Absent on a server that predates scheduled drift checks. */
  drift?: DriftMonitoring;
  queue: { queued_ready: number; oldest_ready_since: string | null; failed_last_24h: number };
  workers: { worker_id: string; job_types: string; last_seen_at: string; current_job_id: number | null }[];
  alerts: PipelineAlert[]; healthy: boolean;
}

export interface DataQualityRow extends EntityRef {
  expected_periods: number; present_periods: number; completeness_pct: string | null; total_entries: number;
  eligible_entries: number; status_counts: Record<string, number>; eligible_null_counts: Record<string, number>;
  revised_entries: number;
}

/** GET /meta: the non-secret policy flags the server exposes (backend app/features/meta/logic.py allowlist). */
export interface Meta {
  business_timezone: string;
  bulk_entry_max_items: number;
  target_approval_require_distinct_user: boolean;
  report_default_statuses: string[];   // D-02: the central eligibility policy in force
  eligibility_policy_version: number;
}

/** GET /help/manual: the caller's OWN user manual as structured data (never HTML). The server chooses it from the account's role. */
export interface ManualSpan { kind: "text" | "strong" | "code" | "link"; text: string; href?: string | null }
export type ManualBlock =
  | { kind: "paragraph"; spans: ManualSpan[] }
  | { kind: "note"; spans: ManualSpan[] }
  | { kind: "list"; ordered: boolean; items: ManualSpan[][] }
  | { kind: "table"; header: ManualSpan[][]; rows: ManualSpan[][][] };
export interface ManualSection { id: string; title: string; level: number; route: string | null; blocks: ManualBlock[] }
export interface ManualContent { role: string; title: string; description: ManualBlock[]; sections: ManualSection[] }
export interface HelpManual { manual: ManualContent | null; reason: "no_single_role" | "not_available" | null }

/** GET /users and friends. The password hash never leaves the server. */
/** D-04: one extra PBS for one report viewer (history: never deleted; a revocation is recorded once). */
/** D-07: the declared range the holiday calendar is complete for (forecasting relies on it). Both dates null = nothing declared. */
export interface HolidayCoverageVersion {
  id: number; version_no: number; covered_from: string | null; covered_to: string | null; effective_from: string; reason: string;
  created_by: number | null; current: boolean;
}
export interface HolidayCoverageOverview {
  current: HolidayCoverageVersion | null; versions: HolidayCoverageVersion[]; calendar_revision: number; holidays_in_coverage: number;
}

/** D-05: one cell of the delegation matrix (what PBS admins may do to accounts with this role). */
export interface DelegationGrant { role: string; action: string }
export interface DelegationCurrent { version_no: number; roles: string[]; actions: string[]; grants: DelegationGrant[] }
export interface DelegationVersion {
  id: number; version_no: number; grants: DelegationGrant[]; effective_from: string; reason: string; created_by: number | null; current: boolean;
}
export interface DelegationOverview { roles: string[]; actions: string[]; current: DelegationVersion; versions: DelegationVersion[] }

export interface ReportViewerGrant {
  id: number; user_id: number; user_email: string; pbs_id: number; pbs_code: string; pbs_name: string; valid_to: string | null;
  reason: string; granted_by: number | null; granted_at: string; revoked_at: string | null; revoked_by: number | null;
  revoke_reason: string | null; state: string;
}
export interface UserRecord {
  id: number;
  email: string;
  full_name: string;
  pbs_id: number | null;
  /** R2, read-only: BREB's id for REB accounts (assigned by the server); null for every other account. */
  organization_id?: number | null;
  roles: string[];
  is_active: boolean;
  created_at: string;
  /** Still holds an administrator-issued temporary password. */
  must_change_password?: boolean;
  /** Set only while a lockout is in force (the server omits expired locks). */
  locked_until?: string | null;
}
export interface UserCreateBody { email: string; full_name: string; role: string; pbs_id?: number | null }
/** Only the fields present are changed; the email is immutable. */
/** R2: no `role` (an existing account's role never changes) and no organization (always server-assigned). */
export interface UserPatchBody { full_name?: string; pbs_id?: number | null; is_active?: boolean }
/** Returned once, at creation: the temporary password is not retrievable afterwards. */
export interface UserCreatedRecord extends UserRecord { temporary_password: string }
export interface PasswordResetResult { user_id: number; temporary_password: string }

/** A statistical flag for human review; not a finding that a value is wrong. Decimals arrive as strings. */
export interface Anomaly {
  id: number;
  pbs_id: number;
  feeder_id: number | null;
  measure: string;
  rule: string;
  ts_start: string;
  ts_end: string;
  observed: string;
  expected: string | null;
  score: string;
  detector_version: string;
  parameters: Record<string, unknown>;
  detail: Record<string, unknown>;
  status: string;
  reviewed_by: number | null;
  reviewed_at: string | null;
  review_note: string | null;
  created_at: string;
}

export interface AuditLogEntry {
  id: number;
  occurred_at: string;
  actor_user_id: number | null;
  actor_email: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  old_values: Record<string, unknown> | null;
  new_values: Record<string, unknown> | null;
  ip_address: string | null;
  user_agent: string | null;
  request_id: string | null;
}

