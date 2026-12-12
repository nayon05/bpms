"""The clock-hour window a request selects (Entry review, Hourly entry, Reports). Pure: no framework or database imports."""


def window_hours(hour_from: int | None, hour_to: int | None) -> frozenset[int] | None:
    """The Asia/Dhaka clock hours a request selects. None = the whole operational day. One bound alone = that hour (an operator
    picks "11:00"). from > to wraps past midnight, for a day that starts in the evening: 22..2 = {22, 23, 0, 1, 2}."""
    if hour_from is None and hour_to is None:
        return None
    a = hour_from if hour_from is not None else hour_to
    b = hour_to if hour_to is not None else hour_from
    assert a is not None and b is not None
    return frozenset((a + i) % 24 for i in range((b - a) % 24 + 1))
