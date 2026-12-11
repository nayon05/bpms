"""G3: the pure near-a-point parsing (the SQL is covered by the PostGIS integration tests)."""

import pytest


# ---- G3: near-point filter parsing (pure) ---------------------------------------------------------------------
def test_near_filter_needs_all_three_values_or_none() -> None:
    from app.shared.near import parse_near

    assert parse_near(None, None, None) is None
    for partial in ((23.8, None, None), (None, 90.4, 5.0), (23.8, 90.4, None), (None, None, 5.0)):
        with pytest.raises(ValueError, match="together"):
            parse_near(*partial)


def test_near_filter_validates_ranges_and_converts_to_metres() -> None:
    from app.shared.near import MAX_RADIUS_KM, parse_near

    near = parse_near(23.8103, 90.4125, 12.5)
    assert near is not None and near.meters == 12500.0
    for bad in (
        (91, 0, 1),
        (-91, 0, 1),
        (0, 181, 1),
        (0, -181, 1),
        (0, 0, 0),
        (0, 0, -1),
        (0, 0, MAX_RADIUS_KM + 1),
    ):
        with pytest.raises(ValueError):
            parse_near(*bad)
    assert parse_near(-90, -180, MAX_RADIUS_KM) is not None  # the limits themselves are valid
