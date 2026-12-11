import pytest
from pydantic import ValidationError

from app.config import Settings

GOOD_SECRET = "x" * 40
GOOD_URL = "postgresql+psycopg://u:p@localhost/db"


def make(**kw: object) -> Settings:
    base = {"database_url": GOOD_URL, "secret_key": GOOD_SECRET}
    return Settings(_env_file=None, **{**base, **kw})  # type: ignore[arg-type]


def test_valid_settings() -> None:
    assert make().business_timezone == "Asia/Dhaka"


def test_missing_secrets_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("DATABASE_URL", "SECRET_KEY"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_short_secret_rejected() -> None:
    with pytest.raises(ValidationError):
        make(secret_key="short")


def test_placeholder_secret_rejected() -> None:
    with pytest.raises(ValidationError):
        make(secret_key="change-me-" + "a" * 30)


def test_wrong_driver_rejected() -> None:
    with pytest.raises(ValidationError):
        make(database_url="postgresql://u:p@localhost/db")


def test_cors_wildcard_rejected() -> None:
    with pytest.raises(ValidationError):
        make(cors_origins=["*"])


def test_metrics_endpoint_is_off_by_default_and_the_token_must_be_strong() -> None:
    assert make().metrics_token is None
    assert (
        make(metrics_token="").metrics_token is None
    )  # an empty env var means "disabled", not "empty password"
    assert make(metrics_token="Km9xQ2vR7pLw4NzB6cYd1HsJ0aEfUgXo").metrics_token is not None
    with pytest.raises(ValidationError):
        make(metrics_token="too-short")
    with pytest.raises(ValidationError):
        make(metrics_token="changeme" * 6)
