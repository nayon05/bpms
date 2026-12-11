"""Model-version lifecycle (PURE). The DB trigger in migration 0011 enforces the same pairs."""

from enum import StrEnum


class ModelStatus(StrEnum):
    CANDIDATE = "CANDIDATE"
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"
    REJECTED = "REJECTED"


ALLOWED_MODEL_TRANSITIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("CANDIDATE", "ACTIVE"),  # promotion (criteria must pass)
        ("CANDIDATE", "REJECTED"),
        ("ACTIVE", "ARCHIVED"),  # superseded or rolled back
        ("ARCHIVED", "ACTIVE"),  # rollback restores the superseded version
    }
)

ARTIFACT_FORMATS = {"hist_gbr": "joblib_sklearn", "xgboost": "xgboost_json"}
