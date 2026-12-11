"""Validation of audit-log query filters (PURE: no framework or database imports)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

# actions, entity types and ids look like user.create / pbs / 42
_TOKEN = re.compile(r"^[A-Za-z0-9_.:\-]+$")
_MAX = {"entity_type": 100, "entity_id": 100, "action_prefix": 100, "request_id": 64}


class FilterError(ValueError):
    """The filters are unusable; the message is safe to show to the caller."""


@dataclass(frozen=True)
class AuditFilters:
    entity_type: str | None = None
    entity_id: str | None = None
    actor_user_id: int | None = None
    action_prefix: str | None = None
    request_id: str | None = None
    occurred_from: datetime | None = None  # inclusive
    occurred_to: datetime | None = None  # exclusive


def _clean(name: str, value: str | None) -> str | None:
    if value is None:
        return None
    v = value.strip()
    if v == "":
        return None
    if len(v) > _MAX[name]:
        raise FilterError(f"{name} is too long (at most {_MAX[name]} characters)")
    if not _TOKEN.match(v):
        raise FilterError(f"{name} may only contain letters, digits and _ . : -")
    return v


def normalize(
    *,
    entity_type: str | None = None,
    entity_id: str | None = None,
    actor_user_id: int | None = None,
    action_prefix: str | None = None,
    request_id: str | None = None,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
) -> AuditFilters:
    """Trim and validate. Blank text means 'no filter'; timestamps must carry a UTC offset."""
    for label, ts in (("occurred_from", occurred_from), ("occurred_to", occurred_to)):
        if ts is not None and ts.tzinfo is None:
            raise FilterError(f"{label} must include a timezone offset (for example +06:00 or Z)")
    if occurred_from is not None and occurred_to is not None and occurred_from >= occurred_to:
        raise FilterError("occurred_from must be earlier than occurred_to")
    if actor_user_id is not None and actor_user_id < 1:
        raise FilterError("actor_user_id must be a positive number")
    return AuditFilters(
        entity_type=_clean("entity_type", entity_type),
        entity_id=_clean("entity_id", entity_id),
        actor_user_id=actor_user_id,
        action_prefix=_clean("action_prefix", action_prefix),
        request_id=_clean("request_id", request_id),
        occurred_from=occurred_from,
        occurred_to=occurred_to,
    )
