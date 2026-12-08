from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo


def business_today(tz_name: str, now: datetime | None = None) -> date:
    """Current calendar date in the business timezone (default Asia/Dhaka)."""
    return (now or datetime.now(UTC)).astimezone(ZoneInfo(tz_name)).date()
