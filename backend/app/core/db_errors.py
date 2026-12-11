"""Translate PostgreSQL error codes into API errors (PURE: duck-typed on exc.orig, no driver import)."""

from app.core.exceptions import AppError, Conflict, Invalid

_CONSTRAINT_MESSAGES = {
    "uq_users_email_lower": "A user with this email address already exists",
    "ck_pbs_area_valid": "service_area is not a valid geometry",
    "ck_grids_boundary_valid": "site_boundary is not a valid geometry",
    "ck_pbs_point_range": "latitude/longitude out of range",
    "ck_grids_point_range": "latitude/longitude out of range",
    "ck_assignment_dates": "effective_to must not be before effective_from",
    "ck_entry_hour": "entry_hour must be between 0 and 23",
    "ck_entry_nonneg": "MW values must not be negative",
    "uq_zones_code": "A zone with this code already exists",
    "uq_zones_name": "A zone with this name already exists",
    "uq_pbs_code": "A PBS with this code already exists",
    "uq_pbs_name": "A PBS with this name already exists",
    "uq_grids_code": "A grid with this code already exists",
    "uq_grids_name": "A grid with this name already exists",
    "uq_entry_assignment_date_hour": "An entry already exists for this feeder, date and hour",
    "uq_entry_assignment_period": "An entry already exists for this feeder and period",
    "uq_target_name_version": "A target definition with this name and version already exists",
    "ck_target_approved_fields": "Approval requires an hour convention, an approver and a sign-off note (min 10 characters)",
    "ck_target_eligible": "eligible_statuses must be a non-empty list of valid entry statuses",
    "uq_one_open_run": "A training run for this target and PBS is already queued or running",
    "uq_one_active_model": "Another model version is already ACTIVE for this target and PBS",
    "uq_forecast_idempotent": "A forecast for this model, origin and horizon already exists",
    "ck_forecast_interval_valid": "Interval bounds must come together with their level, with 0 <= lower <= predicted <= upper and 0.5 <= level < 1",
    "ck_forecast_target": "target_ts must equal forecast_origin plus the horizon",
    "uq_feeders_grid_code": "This grid already has a feeder with this code",
    "uq_operational_schedule_key": "An operational schedule with this key already exists",
    "uq_operational_schedule_version": "This operational schedule already has a version with that number",
    "ck_schedule_profile_gate": "Only the approved initial operational profile is supported",
    "ck_schedule_profile_values": "Unsupported operational profile: periods of 15, 30 or 60 minutes, a day start that is a multiple of the period length, BEGINNING or ENDING",
    "ck_pbs_schedule_assignment_dates": "effective_to must not be before effective_from",
    "uq_tou_schedule_key": "A TOU schedule with this key already exists",
    "uq_tou_schedule_version": "This TOU schedule already has a version with that number",
    "uq_tou_band_start": "Two bands of the same day type cannot start at the same minute",
    "uq_tou_holiday_active_date": "A holiday is already registered for this date",
    "ck_pbs_tou_assignment_dates": "effective_to must not be before effective_from",
}


def map_db_error(exc: BaseException) -> AppError | None:
    """Return the AppError for a known integrity failure, or None if it is not one we handle."""
    orig = getattr(exc, "orig", exc)
    state = getattr(orig, "sqlstate", None)
    diag = getattr(orig, "diag", None)
    constraint = getattr(diag, "constraint_name", None)
    primary = getattr(diag, "message_primary", None) or ""
    if state == "23P01":
        if constraint in (
            "ex_pbs_schedule_assignment_no_overlap",
            "ex_pbs_tou_assignment_no_overlap",
        ):
            return Conflict("Date range overlaps an existing schedule assignment for this PBS")
        return Conflict("Date range overlaps an existing assignment for this feeder")
    if state == "23505":
        return Conflict(
            _CONSTRAINT_MESSAGES.get(
                constraint or "", "A record with the same unique value already exists"
            )
        )
    if state == "23503":
        return Conflict("Record is still referenced by other data (or refers to a missing record)")
    if state == "23502":
        return Invalid("A required value is missing")
    if state in ("23514", "23001"):
        if constraint:
            return Conflict(
                _CONSTRAINT_MESSAGES.get(constraint, f"Value violates constraint {constraint}")
            )
        return Conflict(
            primary or "Operation violates a data-integrity rule"
        )  # message authored by our triggers
    if state and (state.startswith("22") or (state == "XX000" and "geo" in primary.lower())):
        return Invalid("Invalid value or geometry")
    return None
