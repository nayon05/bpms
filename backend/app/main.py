import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.core.exceptions import AppError
from app.features.auth.csrf import CSRF_HEADER
from app.core.logging import configure_logging, request_id_var
from app.core.metrics import route_template
from app.features.anomalies.router import router as anomalies_router
from app.features.anomalies.router_flat_run import router as anomalies_flat_run_router
from app.features.eligibility.router import router as eligibility_router
from app.features.report_access.router import router as report_access_router
from app.features.admin_delegation.router import router as admin_delegation_router
from app.features.holiday_coverage.router import router as holiday_coverage_router
from app.features.auth.router import router as auth_router
from app.features.data_entry.router import router as entries_router
from app.features.forecasting.router import router as forecasting_router
from app.features.forecasting.router_forecasts import router as forecast_read_router
from app.features.forecasting.router_models import router as forecast_models_router
from app.features.feeders.router import router as feeders_router
from app.features.grids.router import router as grids_router
from app.features.audit.router import router as audit_router
from app.features.health.router import router as health_router
from app.features.help.router import router as help_router
from app.features.meta.router import router as meta_router
from app.features.metrics.router import RECORDER
from app.features.metrics.router import router as metrics_router
from app.features.users.router import router as users_router
from app.features.network_assignments.router import router as assignments_router
from app.features.operational_time.router import router as operational_time_router
from app.features.reports.router import router as reports_router
from app.features.schedules.router import router as schedules_router
from app.features.schedules.router_grace import router as schedules_grace_router
from app.features.schedules.router_tou import router as schedules_tou_router
from app.features.pbs.router import router as pbs_router
from app.features.zones.router import router as zones_router

log = logging.getLogger("bpms")
_SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    if not settings.csrf_trusted_origins:
        # B4: without an allow-list every sign-in would be refused; fail at startup with the fix, not at the first login.
        raise RuntimeError(
            "CSRF_TRUSTED_ORIGINS is empty: set it to the exact origin(s) the web app is served from, "
            'e.g. CSRF_TRUSTED_ORIGINS=["https://bpms.example.org"] (docs/deployment.md)'
        )
    app = FastAPI(title="Bangladesh Power Monitoring System", version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", CSRF_HEADER],
    )

    @app.middleware("http")
    async def request_id_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        supplied = request.headers.get("X-Request-ID", "")
        rid = supplied if _SAFE_REQUEST_ID.fullmatch(supplied) else uuid.uuid4().hex
        token = request_id_var.set(rid)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        route = request.scope.get("route")
        RECORDER.observe(
            request.method,
            route_template(request.url.path, getattr(route, "path", None)),
            response.status_code,
            time.perf_counter() - started,
        )
        response.headers["X-Request-ID"] = rid
        return response

    def envelope(
        status_code: int,
        code: str,
        message: str,
        headers: dict[str, str] | None = None,
        details: object | None = None,
    ) -> JSONResponse:
        body: dict[str, object] = {
            "code": code,
            "message": message,
            "request_id": request_id_var.get(),
        }
        if details is not None:
            body["details"] = details
        return JSONResponse({"error": body}, status_code=status_code, headers=headers)

    @app.exception_handler(AppError)
    async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
        return envelope(exc.status_code, exc.code, exc.message, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Only location and message: never echo submitted values (they may contain passwords).
        details = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
        return envelope(422, "validation_error", "Invalid request", details=details)

    app.include_router(health_router)
    app.include_router(
        metrics_router
    )  # no /api/v1 prefix: scraped by a monitoring server, bearer-token protected
    app.include_router(auth_router, prefix="/api/v1")
    for r in (
        zones_router,
        pbs_router,
        grids_router,
        feeders_router,
        assignments_router,
        entries_router,
        reports_router,
        forecasting_router,
        forecast_read_router,
        forecast_models_router,
        meta_router,
        help_router,
        users_router,
        audit_router,
        anomalies_router,
        anomalies_flat_run_router,
        eligibility_router,
        report_access_router,
        admin_delegation_router,
        holiday_coverage_router,
        schedules_router,
        schedules_grace_router,
        schedules_tou_router,
        operational_time_router,
    ):
        app.include_router(r, prefix="/api/v1")
    return app


app = create_app()
