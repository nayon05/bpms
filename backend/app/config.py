"""Typed, explicit application settings. No secrets have defaults."""

from functools import lru_cache
from typing import Self

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.account_lockout import LockoutPolicy
from app.core.client_ip import parse_networks
from app.core.origins import is_loopback_http, normalize_origin
from app.jobs.retention import RetentionPolicy

_PLACEHOLDER_MARKERS = ("change-me", "changeme", "replace-me")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Required: no default, so a missing value fails at startup.
    database_url: str = Field(min_length=1)
    secret_key: str = Field(min_length=1)

    access_token_expire_minutes: int = Field(default=15, ge=1, le=120)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=60)
    jwt_issuer: str = "bpms-api"
    login_max_attempts: int = Field(default=5, ge=1)  # per (ip, email) per window
    login_ip_max_attempts: int = Field(default=30, ge=1)  # per ip per window
    login_window_seconds: int = Field(default=300, ge=10)
    # Refresh floods only (every call counts); far above sign-in because many users may share one address.
    refresh_ip_max_attempts: int = Field(default=300, ge=1)
    cors_origins: list[str] = Field(default_factory=list)
    # B4: the refresh token lives in an HttpOnly cookie (app/features/auth/cookies.py). Secure by default; false is
    # accepted ONLY when every CSRF_TRUSTED_ORIGINS entry is plain-HTTP loopback (development), so a production origin
    # can never be configured with an insecure cookie.
    refresh_cookie_secure: bool = True
    # B4: exact origins (scheme://host[:port]) the SPA is served from. The cookie endpoints (login, refresh, logout,
    # current session, revoke others) refuse any other Origin (app/features/auth/csrf.py). No wildcard. The API refuses
    # to start while this is empty (main.create_app); the worker does not need it.
    csrf_trusted_origins: list[str] = Field(default_factory=list)
    # Reverse proxies whose X-Forwarded-For header is believed (addresses or CIDR ranges). Empty = trust
    # no header: the TCP peer is the client. Set this when deployed behind a proxy (docs/deployment.md).
    trusted_proxies: list[str] = Field(default_factory=list)
    log_level: str = "INFO"
    business_timezone: str = "Asia/Dhaka"
    # D-03 (separation of duties) is unconditional and therefore NOT a setting; an old WORKFLOW_REQUIRE_DISTINCT_APPROVER in .env
    # is ignored (extra="ignore"). Workflow policy defaults awaiting business confirmation: see docs/business-rules.md.
    # DEM-1: demand_mw is derived by the database and never accepted from clients, so it is NOT a setting; an old
    # ALLOW_DEMAND_ENTRY in .env is ignored (extra="ignore").
    # D-02: which entry statuses count is the central, versioned policy in the database (migration 0030), NOT a setting; an old
    # REPORT_DEFAULT_STATUSES in .env is ignored (extra="ignore").
    # If true the approver of a target definition must differ from its creator (default off: small teams).
    target_approval_require_distinct_user: bool = False
    # Worker / forecasting operations
    worker_lease_seconds: int = Field(default=300, ge=30)
    worker_heartbeat_seconds: int = Field(default=30, ge=5)
    worker_poll_seconds: int = Field(default=5, ge=1)
    worker_cpu_threads: int = Field(default=2, ge=1, le=64)
    forecast_schedule_interval_minutes: int = Field(default=60, ge=5)
    forecast_max_input_age_hours: int = Field(default=6, ge=1)
    forecast_stale_after_minutes: int = Field(default=180, ge=10)
    anomaly_scan_interval_minutes: int = Field(default=360, ge=15)
    anomaly_scan_lookback_days: int = Field(default=3, ge=1, le=30)
    # Per-account lockout with exponential backoff (docs/security.md); see app/core/account_lockout.py.
    lockout_threshold: int = Field(
        default=5, ge=2, le=50
    )  # consecutive failures before the first lock
    lockout_base_seconds: int = Field(
        default=60, ge=1, le=86400
    )  # first lock; doubles with each further failure
    lockout_max_seconds: int = Field(default=900, ge=1, le=86400)  # cap on one lock
    lockout_reset_seconds: int = Field(
        default=3600, ge=1, le=604800
    )  # failures older than this are forgotten
    # Housekeeping (docs/deployment.md "Retention"). Forecasts are evidence for the accuracy history, so their
    # purge is OFF by default (0 = keep forever); when enabled the floor is 30 days.
    maintenance_interval_hours: int = Field(default=24, ge=24, le=168)
    retain_refresh_token_days: int = Field(default=30, ge=1, le=3650)  # after the token has expired
    retain_job_days: int = Field(default=30, ge=1, le=3650)
    retain_failed_job_days: int = Field(default=90, ge=1, le=3650)
    retain_worker_status_days: int = Field(default=7, ge=1, le=365)
    forecast_retention_days: int = Field(default=0, ge=0, le=3650)
    # Prediction intervals (app.ml.intervals). OFF by default: even when on, a forecast gets bounds only if its model's own evaluation
    # passed the publication rule (measured forward coverage, enough folds and points); otherwise they stay NULL.
    forecast_intervals_enabled: bool = False
    # Model drift monitoring (app.ml.drift): ADVISORY findings in the accuracy view comparing a live window with the model's own training-time
    # evaluation. They never change a model's status or block a forecast. Monitoring defaults, not business acceptance criteria.
    drift_min_matched: int = Field(
        default=168, ge=24, le=100000
    )  # scored forecasts needed before drift is judged
    drift_wape_margin: float = Field(
        default=0.25, ge=0, le=5
    )  # live WAPE above the worst training week by more than this share
    drift_min_training_folds: int = Field(
        default=3, ge=2, le=100
    )  # training weeks needed to know what a normal week looks like
    drift_bias_shift_points: float = Field(
        default=5.0, gt=0, le=100
    )  # live bias differs from training bias by more than this many points
    drift_coverage_tolerance: float = Field(
        default=0.10, ge=0, le=0.5
    )  # live interval coverage below nominal by more than this
    drift_min_interval_points: int = Field(
        default=100, ge=30, le=100000
    )  # bounded live forecasts needed before coverage is judged
    # Scheduled drift check (DRIFT_CHECK job): operational monitoring defaults, NOT business thresholds. Advisory only.
    drift_check_interval_hours: int = Field(
        default=24, ge=24, le=168
    )  # at most one scheduled check per UTC day
    drift_check_window_days: int = Field(
        default=14, ge=7, le=90
    )  # business days of scored forecasts each check looks at
    # How many hours late operators enter data (a business fact, NOT guessed: measure it from entry timestamps). Used when TRAINING; the
    # value is stored with each model and reused when forecasting. 0 = entries are available at once (the historical default).
    forecast_data_latency_hours: int = Field(default=0, ge=0, le=48)
    orphan_artifact_days: int = Field(
        default=0, ge=0, le=3650
    )  # 0 = only report orphaned model files; else >= 7
    training_default_window_days: int = Field(default=365, ge=35, le=730)
    bulk_entry_max_items: int = Field(default=200, ge=1, le=1000)
    # Must live outside any web root; checked again in the ML phases.
    artifact_dir: str = "./var/artifacts"
    # D-09: on a host where the API runs under its own account it must READ (hash, never load) model files before promotion.
    # True = the worker writes 0750 directories and 0640 files, so a group (bpms-artifacts) can read but not write. Default
    # False = owner-only (0700/0600), unchanged behaviour on single-account and Windows installations.
    artifact_group_readable: bool = False

    # F8: bearer token that protects GET /metrics. Unset = the endpoint does not exist (404). Never reuse another secret.
    metrics_token: str | None = None

    @field_validator("secret_key")
    @classmethod
    def _strong_secret(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters")
        if any(m in v.lower() for m in _PLACEHOLDER_MARKERS):
            raise ValueError("SECRET_KEY looks like a placeholder; generate a real one")
        return v

    @field_validator("metrics_token")
    @classmethod
    def _strong_metrics_token(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if len(v) < 32:
            raise ValueError(
                "METRICS_TOKEN must be at least 32 characters (or leave it unset to disable /metrics)"
            )
        if any(m in v.lower() for m in _PLACEHOLDER_MARKERS):
            raise ValueError("METRICS_TOKEN looks like a placeholder; generate a real one")
        return v

    @field_validator("database_url")
    @classmethod
    def _psycopg3_url(cls, v: str) -> str:
        if not v.startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL must use the postgresql+psycopg:// driver (psycopg 3)")
        return v

    @field_validator("trusted_proxies")
    @classmethod
    def _valid_proxies(cls, v: list[str]) -> list[str]:
        parse_networks(v)  # raises for garbage or for "trust everyone" ranges
        return [item.strip() for item in v]

    @field_validator("cors_origins")
    @classmethod
    def _no_wildcard(cls, v: list[str]) -> list[str]:
        if "*" in v:
            raise ValueError("CORS wildcard is not allowed; list explicit origins")
        return v

    @field_validator("csrf_trusted_origins")
    @classmethod
    def _exact_origins(cls, v: list[str]) -> list[str]:
        return [normalize_origin(item) for item in v]

    @model_validator(mode="after")
    def _cookie_security_is_consistent(self) -> Self:
        if not self.refresh_cookie_secure:
            if not self.csrf_trusted_origins or not all(
                is_loopback_http(o) for o in self.csrf_trusted_origins
            ):
                raise ValueError(
                    "REFRESH_COOKIE_SECURE=false is allowed only for development, when every CSRF_TRUSTED_ORIGINS entry is "
                    "http://localhost, http://127.0.0.1 or http://[::1] (any port). Production must use HTTPS and the default true."
                )
        return self

    @model_validator(mode="after")
    def _retention_is_consistent(self) -> Self:
        problems = RetentionPolicy(
            refresh_token_days=self.retain_refresh_token_days,
            job_days=self.retain_job_days,
            failed_job_days=self.retain_failed_job_days,
            worker_days=self.retain_worker_status_days,
            forecast_days=self.forecast_retention_days,
            orphan_artifact_days=self.orphan_artifact_days,
        ).problems()
        if problems:
            raise ValueError("invalid retention settings: " + "; ".join(problems))
        return self

    @model_validator(mode="after")
    def _lockout_is_consistent(self) -> Self:
        problems = LockoutPolicy(
            self.lockout_threshold,
            self.lockout_base_seconds,
            self.lockout_max_seconds,
            self.lockout_reset_seconds,
        ).problems()
        if problems:
            raise ValueError("invalid lockout settings: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
