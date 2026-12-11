from datetime import date
from decimal import Decimal

from app.features.audit.sanitize import REDACTED, sanitize


def test_redacts_sensitive_keys_recursively() -> None:
    out = sanitize(
        {
            "email": "a@b.c",
            "password": "x",
            "nested": {"refresh_token": "t", "ok": 1},
            "items": [{"Authorization": "Bearer z"}],
        }
    )
    assert out["password"] == REDACTED
    assert out["nested"] == {"refresh_token": REDACTED, "ok": 1}
    assert out["items"][0]["Authorization"] == REDACTED
    assert out["email"] == "a@b.c"


def test_json_safe_conversion() -> None:
    out = sanitize({"mw": Decimal("1.250"), "d": date(2026, 1, 2), "s": {3, 3}})
    assert out == {"mw": "1.250", "d": "2026-01-02", "s": [3]}


def test_depth_is_bounded() -> None:
    deep: dict = {}
    cur = deep
    for _ in range(20):
        cur["a"] = {}
        cur = cur["a"]
    assert "[TRUNCATED]" in str(sanitize(deep))
