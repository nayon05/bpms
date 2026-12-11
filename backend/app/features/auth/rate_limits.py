"""Wires the pure throttling policy to the settings. Per process (see core/rate_limit.py)."""

from functools import lru_cache

from app.config import get_settings
from app.core.exceptions import RateLimited
from app.core.login_throttle import LoginThrottle
from app.core.rate_limit import SlidingWindowLimiter


@lru_cache
def _throttle() -> LoginThrottle:
    s = get_settings()
    return LoginThrottle(
        SlidingWindowLimiter(s.login_max_attempts, s.login_window_seconds),
        SlidingWindowLimiter(s.login_ip_max_attempts, s.login_window_seconds),
    )


@lru_cache
def _refresh_limiter() -> SlidingWindowLimiter:
    s = get_settings()
    return SlidingWindowLimiter(s.refresh_ip_max_attempts, s.login_window_seconds)


def reset_all() -> None:
    _throttle.cache_clear()
    _refresh_limiter.cache_clear()


def check_login_limits(ip: str | None, email: str) -> None:
    """Refuse (429) while too many FAILED attempts are on record. Records nothing itself."""
    wait = _throttle().blocked_for(ip, email)
    if wait is not None:
        raise RateLimited(wait)


def record_login_failure(ip: str | None, email: str) -> None:
    _throttle().record_failure(ip, email)


def record_login_success(ip: str | None, email: str) -> None:
    _throttle().record_success(ip, email)


def enforce_refresh_limits(ip: str | None) -> None:
    """Every refresh counts, but the limit is far higher than for sign-in: refresh tokens are long
    random values (guessing is infeasible), so this only stops floods, and a whole office behind
    one address refreshes legitimately all day."""
    ok, retry = _refresh_limiter().allow(ip or "unknown")
    if not ok:
        raise RateLimited(retry)
