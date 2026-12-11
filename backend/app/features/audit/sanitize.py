"""Strip secrets and make values JSON-safe before they reach audit_logs (PURE)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

SENSITIVE_MARKERS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "api_key",
    "apikey",
    "hash",
    "cookie",
    "credential",
)
REDACTED = "[REDACTED]"
MAX_DEPTH = 6


def sanitize(value: Any, _depth: int = 0) -> Any:
    if _depth > MAX_DEPTH:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            key = str(k)
            if any(m in key.lower() for m in SENSITIVE_MARKERS):
                out[key] = REDACTED
            else:
                out[key] = sanitize(v, _depth + 1)
        return out
    if isinstance(value, (list, tuple, set, frozenset)):
        return [sanitize(v, _depth + 1) for v in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)
