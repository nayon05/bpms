// Typed endpoint functions over Http. No React here, so the whole layer is type-checked and unit-tested without a browser.
import type { Http } from "./http.ts";
import type { QueryValue } from "../lib/query.ts";
import type {
  Accuracy, Actuals, Anomaly, AssignMissingResult, Assignment, BulkResponse, EffectiveSchedule, EligibilityOverview, ReportViewerGrant, HolidayCoverageOverview, HolidayCoverageVersion, DelegationCurrent, DelegationGrant, DelegationOverview, DelegationVersion, EligibilityVersion, FlatRunOverview, FlatRunVersion, GraceOverview, GraceVersion, ScheduleCoverage, OperationalSchedule, OperationalVersion, OperationalVersionCreate, PbsScheduleAssignment, TouAssignment, TouAssignmentHistory, TouBandIn, TouHoliday, TouHolidayRevision, TouSchedule, TouValidation, TouVersion, CompletenessRow, CurrentUser, DailyRow, MonthlyRow, TouReportPage, DataQualityResponse, DataQualityRow, Entry,
  ForecastOverview,
  AuditLogEntry, EntryRevision, EntrySummary, Feeder, Grid, HelpManual, HourlyRow, LateRow, MissingRow, Meta, ModelDetail, ModelOut, Page, PasswordResetResult, Pbs, PbsForecast, PipelineStatus,
  PromoteRequest, ReportPage, TargetDefinition, TokenResponse, TrainingRun, UserCreateBody, UserCreatedRecord, UserPatchBody,
  UserRecord, Zone, SessionInfo, ZoneForecast, ZoneRef, GridForecast, GridRef, BrebForecast,
} from "./types.ts";
import type { BulkWireItem } from "../lib/entryValidation.ts";
import { buildBulkBody } from "../lib/operationalTime.ts";

type Q = Record<string, QueryValue>;
export interface ListParams { limit?: number; offset?: number }

export function createApi(http: Http) {
  const get = <T>(path: string, query?: Q) => http.request<T>("GET", path, query ? { query } : {});
  const send = <T>(method: string, path: string, body?: unknown) => http.request<T>(method, path, body === undefined ? {} : { body });
  const crud = <T, C, U = Partial<C>>(base: string) => ({
    list: (q?: Q) => get<Page<T>>(base, q),
    get: (id: number) => get<T>(`${base}/${id}`),
    create: (body: C) => send<T>("POST", base, body),
    update: (id: number, body: U) => send<T>("PATCH", `${base}/${id}`, body),
    remove: (id: number) => send<void>("DELETE", `${base}/${id}`),
  });

  return {
    // B4: the refresh token is an HttpOnly cookie set and read by the server; these calls never see it. `cookie: true`
    // marks the endpoints that use it (CSRF header + same-origin credentials).
    auth: {
      async login(email: string, password: string): Promise<void> {
        const t = await http.request<TokenResponse>("POST", "/auth/login", { body: { email, password }, auth: false, cookie: true });
        http.setSession(t);
      },
      /** Ends the session on the server (revokes it, clears the cookie); local tokens are dropped even if that fails. */
      async logout(): Promise<void> {
        try {
          await http.request<void>("POST", "/auth/logout", { auth: false, cookie: true });
        } finally {
          http.clearSession();
        }
      },
      me: () => get<CurrentUser>("/auth/me"),
      sessions: () => get<SessionInfo[]>("/auth/sessions"),
      /** The id of this browser's own session (identified by the server from the cookie). */
      async currentSessionId(): Promise<string | null> {
        return (await http.request<{ id: string }>("POST", "/auth/sessions/current", { cookie: true })).id;
      },
      revokeSession: (id: string) => send<void>("DELETE", `/auth/sessions/${encodeURIComponent(id)}`),
      revokeOtherSessions: () => http.request<{ revoked: number }>("POST", "/auth/sessions/revoke-others", { cookie: true }),
      /** 204. The server ends every session afterwards (and clears this browser's cookie), so the caller must sign in again. */
      changePassword: (current_password: string, new_password: string) =>
        http.request<void>("POST", "/auth/change-password", { body: { current_password, new_password }, cookie: true }),
    },
    users: {
      list: (q?: Q) => get<Page<UserRecord>>("/users", q),
      get: (id: number) => get<UserRecord>(`/users/${id}`),
      create: (body: UserCreateBody) => send<UserCreatedRecord>("POST", "/users", body),
      update: (id: number, body: UserPatchBody) => send<UserRecord>("PATCH", `/users/${id}`, body),
      resetPassword: (id: number) => send<PasswordResetResult>("POST", `/users/${id}/reset-password`),
      unlock: (id: number) => send<UserRecord>("POST", `/users/${id}/unlock`),
    },
    auditLogs: {
      list: (q?: Q) => get<Page<AuditLogEntry>>("/audit-logs", q),
    },
    anomalies: {
      list: (q?: Q) => get<Page<Anomaly>>("/anomalies", q),
      get: (id: number) => get<Anomaly>(`/anomalies/${id}`),
      review: (id: number, body: { status: "DISMISSED" | "CONFIRMED"; note: string }) =>
        send<Anomaly>("POST", `/anomalies/${id}/review`, body),
      /** U-8: the global flat-run threshold. Super Admin only (permission AND role); changes are future-only and versioned. */
      flatRun: {
        get: () => get<FlatRunOverview>("/anomaly-settings/flat-run"),
        create: (body: { threshold_minutes: number; effective_from: string; reason: string }) => send<FlatRunVersion>("POST", "/anomaly-settings/flat-run/versions", body),
        cancel: (id: number) => send<void>("DELETE", `/anomaly-settings/flat-run/versions/${id}`),
      },
    },
    eligibility: {
      get: () => get<EligibilityOverview>("/eligibility-policy"),
      create: (body: { statuses: string[]; effective_from: string; reason: string }) => send<EligibilityVersion>("POST", "/eligibility-policy/versions", body),
      cancel: (id: number) => send<void>("DELETE", `/eligibility-policy/versions/${id}`),
    },
    reportAccess: {
      list: (q?: Q) => get<Page<ReportViewerGrant>>("/report-viewer-access", q),
      grant: (body: { user_id: number; pbs_id: number; valid_to: string | null; reason: string }) => send<ReportViewerGrant>("POST", "/report-viewer-access", body),
      revoke: (id: number, reason: string) => send<ReportViewerGrant>("POST", `/report-viewer-access/${id}/revoke`, { reason }),
    },
    holidayCoverage: {
      overview: () => get<HolidayCoverageOverview>("/holiday-coverage"),
      change: (body: { covered_from: string | null; covered_to: string | null; reason: string }) =>
        send<HolidayCoverageVersion>("POST", "/holiday-coverage/versions", body),
    },
    adminDelegation: {
      current: () => get<DelegationCurrent>("/admin-delegation/current"),
      overview: () => get<DelegationOverview>("/admin-delegation"),
      change: (body: { grants: DelegationGrant[]; reason: string }) => send<DelegationVersion>("POST", "/admin-delegation/versions", body),
    },
    meta: () => get<Meta>("/meta"),
    help: {
      /** No parameters on purpose: the server decides which manual the caller may read. */
      manual: () => get<HelpManual>("/help/manual"),
    },
    zones: crud<Zone, { code: string; name: string }>("/zones"),
    pbs: crud<Pbs, Record<string, unknown>>("/pbs"),
    grids: crud<Grid, Record<string, unknown>>("/grids"),
    feeders: crud<Feeder, { grid_id: number; code: string; name: string }>("/feeders"),
    assignments: {
      ...crud<Assignment, { feeder_id: number; pbs_id: number; effective_from: string; effective_to?: string | null }>("/network-assignments"),
      reassign: (body: { feeder_id: number; pbs_id: number; effective_from: string; effective_to?: string | null; reason: string }) =>
        send<Assignment>("POST", "/network-assignments/reassign", body),
    },
    entries: {
      list: (q?: Q) => get<Page<Entry>>("/entries", q),
      summary: (q: Q) => get<EntrySummary>("/entries/summary", q),
      create: (body: BulkWireItem) => send<Entry>("POST", "/entries", body),
      /** `lateReason` is request-level: the server uses it only for the items that turn out to be late. */
      bulk: (items: readonly BulkWireItem[], lateReason?: string) => send<BulkResponse>("PUT", "/entries/bulk", buildBulkBody(items, lateReason)),
      update: (id: number, body: Record<string, unknown>) => send<Entry>("PATCH", `/entries/${id}`, body),
      transition: (id: number, body: { action: string; version: number; reason?: string; values?: Record<string, string | null> }) =>
        send<Entry>("POST", `/entries/${id}/transitions`, body),
      revisions: (id: number) => get<EntryRevision[]>(`/entries/${id}/revisions`),
    },
    /** The schedule in force for a PBS on a date and the state of each period at the server's clock. 404 `operational_schedule_missing` = none. */
    operationalTime: {
      effective: (q: Q) => get<EffectiveSchedule>("/operational-time/effective", q),
    },
    /** Schedule administration (SUPER_ADMIN; schedules:read / schedules:manage). */
    schedules: {
      list: (q?: Q) => get<Page<OperationalSchedule>>("/operational-schedules", q),
      create: (body: { schedule_key: string; description?: string | null }) => send<OperationalSchedule>("POST", "/operational-schedules", body),
      /** A new immutable version (GATE-1 profile). It applies to a PBS only through an assignment from a future day (U-5). */
      createVersion: (scheduleId: number, body: OperationalVersionCreate) =>
        send<OperationalVersion>("POST", `/operational-schedules/${scheduleId}/versions`, body),
      /** PBS without a schedule of one kind on a date (U-7), with the reason. Read-only: it never assigns anything. */
      coverage: (q?: Q) => get<ScheduleCoverage>("/schedule-coverage", q),
      /** The ONE global grace period (U-10): bounds, the version in force, scheduled changes. Changes are future-only. */
      grace: {
        get: () => get<GraceOverview>("/operational-grace"),
        create: (body: { grace_minutes: number; effective_from: string; reason: string }) => send<GraceVersion>("POST", "/operational-grace/versions", body),
        cancel: (id: number) => send<void>("DELETE", `/operational-grace/versions/${id}`),
      },
      assignments: {
        list: (q?: Q) => get<Page<PbsScheduleAssignment>>("/pbs-operational-assignments", q),
        create: (body: { pbs_id: number; schedule_version_id: number; effective_from: string; effective_to?: string | null }) =>
          send<PbsScheduleAssignment>("POST", "/pbs-operational-assignments", body),
        change: (body: { pbs_id: number; schedule_version_id: number; effective_from: string; reason: string }) =>
          send<PbsScheduleAssignment>("POST", "/pbs-operational-assignments/change", body),
        assignMissing: (body: { schedule_version_id: number; effective_from: string }) =>
          send<AssignMissingResult[]>("POST", "/pbs-operational-assignments/assign-missing", body),
        remove: (id: number) => send<void>("DELETE", `/pbs-operational-assignments/${id}`),
      },
      /** TOU schedules (DRAFT -> ACTIVE -> RETIRED), the national holiday calendar and PBS TOU assignments. */
      tou: {
        list: (q?: Q) => get<Page<TouSchedule>>("/tou-schedules", q),
        /** A new schedule with its first version, a DRAFT (bands optional; no default ranges exist). */
        create: (body: { schedule_key: string; description?: string | null; bands?: TouBandIn[] }) => send<TouVersion>("POST", "/tou-schedules", body),
        createVersion: (scheduleId: number, body: { description?: string | null; bands?: TouBandIn[] | null }) =>
          send<TouVersion>("POST", `/tou-schedules/${scheduleId}/versions`, body),
        version: (id: number) => get<TouVersion>(`/tou-schedule-versions/${id}`),
        replaceBands: (id: number, bands: TouBandIn[]) => send<TouVersion>("PUT", `/tou-schedule-versions/${id}/bands`, { bands }),
        validate: (id: number) => send<TouValidation>("POST", `/tou-schedule-versions/${id}/validate`),
        activate: (id: number) => send<TouVersion>("POST", `/tou-schedule-versions/${id}/activate`),
        retire: (id: number) => send<TouVersion>("POST", `/tou-schedule-versions/${id}/retire`),
        holidays: {
          list: (q?: Q) => get<Page<TouHoliday>>("/tou-holidays", q),
          revisions: (q?: Q) => get<Page<TouHolidayRevision>>("/tou-holidays/revisions", q),
          add: (body: { holiday_date: string; name: string; reason: string | null }) => send<TouHoliday>("POST", "/tou-holidays", body),
          revoke: (id: number, reason: string) => send<TouHoliday>("POST", `/tou-holidays/${id}/revoke`, { reason }),
        },
        assignments: {
          list: (q?: Q) => get<Page<TouAssignment>>("/pbs-tou-assignments", q),
          history: (q?: Q) => get<Page<TouAssignmentHistory>>("/pbs-tou-assignments/history", q),
          create: (body: { pbs_id: number; tou_schedule_version_id: number; effective_from: string; effective_to?: string | null; reason?: string | null }) =>
            send<TouAssignment>("POST", "/pbs-tou-assignments", body),
          change: (body: { pbs_id: number; tou_schedule_version_id: number; effective_from: string; reason: string }) =>
            send<TouAssignment>("POST", "/pbs-tou-assignments/change", body),
          assignMissing: (body: { tou_schedule_version_id: number; effective_from: string; reason?: string | null }) =>
            send<AssignMissingResult[]>("POST", "/pbs-tou-assignments/assign-missing", body),
          /** Cancels an assignment that has not started; the reason is required and kept in the assignment history. */
          remove: (id: number, reason: string) => http.request<void>("DELETE", `/pbs-tou-assignments/${id}`, { query: { reason } }),
        },
      },
    },
    reports: {
      pbs: (q: Q) => get<ReportPage<HourlyRow | DailyRow | MonthlyRow>>("/reports/pbs", q),
      grids: (q: Q) => get<ReportPage<HourlyRow | DailyRow | MonthlyRow>>("/reports/grids", q),
      zones: (q: Q) => get<ReportPage<HourlyRow | DailyRow | MonthlyRow>>("/reports/zones", q),
      /** REP-2: per feeder (only the hours attributed to a PBS the account may read). */
      feeders: (q: Q) => get<ReportPage<HourlyRow | DailyRow | MonthlyRow>>("/reports/feeders", q),
      completeness: (q: Q) => get<ReportPage<CompletenessRow>>("/reports/completeness", q),
      missing: (q: Q) => get<ReportPage<MissingRow>>("/reports/missing-data", q),
      late: (q: Q) => get<ReportPage<LateRow>>("/reports/late-entries", q),
      dataQuality: (q: Q) => get<ReportPage<DataQualityRow>>("/reports/data-quality", q),
      /** Task 8: time-of-use breakdown (entity pbs|grid|zone, grain SUMMARY|DAILY|MONTHLY|HOUR_OF_DAY). */
      tou: (q: Q) => get<TouReportPage>("/reports/tou", q),
      /** G1: the whole entity report as a file. `format` is xlsx or pdf; the server enforces scope and a row limit. */
      exportFile: (q: Q) => http.download("/reports/export", { query: q }),
    },
    forecasting: {
      targets: {
        ...crud<TargetDefinition, Record<string, unknown>>("/forecasting/target-definitions"),
        approve: (id: number, body: { approval_note: string; hour_convention: string }) =>
          send<TargetDefinition>("POST", `/forecasting/target-definitions/${id}/approve`, body),
        retire: (id: number, reason: string) => send<TargetDefinition>("POST", `/forecasting/target-definitions/${id}/retire`, { reason }),
      },
      dataQuality: (q: Q) => get<DataQualityResponse>("/forecasting/data-quality", q),
      pbsForecast: (pbsId: number, q?: Q) => get<PbsForecast>(`/forecasting/pbs/${pbsId}`, q),
      overview: (pbsId: number, q?: Q) => get<ForecastOverview>(`/forecasting/pbs/${pbsId}/overview`, q),
      actuals: (pbsId: number, q: Q) => get<Actuals>(`/forecasting/pbs/${pbsId}/actuals`, q),
      accuracy: (pbsId: number, q: Q) => get<Accuracy>(`/forecasting/pbs/${pbsId}/accuracy`, q),
      zones: (q?: Q) => get<Page<ZoneRef>>("/forecasting/zones", q),
      zoneForecast: (zoneId: number, q: Q) => get<ZoneForecast>(`/forecasting/zones/${zoneId}`, q),
      grids: (q?: Q) => get<Page<GridRef>>("/forecasting/grids", q),
      gridForecast: (gridId: number, q: Q) => get<GridForecast>(`/forecasting/grids/${gridId}`, q),
      breb: (q: Q) => get<BrebForecast>("/forecasting/breb", q),
      models: {
        list: (q?: Q) => get<Page<ModelOut>>("/forecasting/models", q),
        get: (id: number) => get<ModelDetail>(`/forecasting/models/${id}`),
        promote: (id: number, body: PromoteRequest) => send<ModelOut>("POST", `/forecasting/models/${id}/promote`, body),
        rollback: (id: number) => send<ModelOut>("POST", `/forecasting/models/${id}/rollback`),
        reject: (id: number, reason: string) => send<ModelOut>("POST", `/forecasting/models/${id}/reject`, { reason }),
      },
      trainingRuns: {
        list: (q?: Q) => get<Page<TrainingRun>>("/forecasting/training-runs", q),
        get: (id: number) => get<TrainingRun>(`/forecasting/training-runs/${id}`),
        request: (body: Record<string, unknown>) => send<TrainingRun>("POST", "/forecasting/training-runs", body),
      },
      status: () => get<PipelineStatus>("/forecasting/status"),
    },
  };
}

export type Api = ReturnType<typeof createApi>;
