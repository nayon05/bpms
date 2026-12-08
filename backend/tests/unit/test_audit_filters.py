from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.features.audit.logic import AuditFilters, FilterError, normalize

T0 = datetime(2026, 10, 1, tzinfo=UTC)


def test_no_filters_is_valid_and_empty():
    assert normalize() == AuditFilters()


def test_blank_text_means_no_filter_and_values_are_trimmed():
    f = normalize(entity_type="  user ", entity_id="  ", action_prefix="user.", request_id="")
    assert f.entity_type == "user" and f.entity_id is None
    assert f.action_prefix == "user." and f.request_id is None


@pytest.mark.parametrize("field", ["entity_type", "entity_id", "action_prefix", "request_id"])
@pytest.mark.parametrize("bad", ["a b", "x;drop", "a%b", "it's", "a/b", "ünï", "a*"])
def test_text_filters_reject_unexpected_characters(field, bad):
    with pytest.raises(FilterError):
        normalize(**{field: bad})


def test_text_filters_have_length_limits():
    assert normalize(entity_type="x" * 100).entity_type == "x" * 100
    with pytest.raises(FilterError):
        normalize(entity_type="x" * 101)
    with pytest.raises(FilterError):
        normalize(request_id="x" * 65)


def test_timestamps_must_carry_an_offset():
    with pytest.raises(FilterError):
        normalize(occurred_from=datetime(2026, 10, 1))
    with pytest.raises(FilterError):
        normalize(occurred_to=datetime(2026, 10, 1))
    dhaka = timezone(timedelta(hours=6))
    assert normalize(occurred_from=datetime(2026, 10, 1, tzinfo=dhaka)).occurred_from is not None


def test_the_range_must_be_non_empty():
    ok = normalize(occurred_from=T0, occurred_to=T0 + timedelta(seconds=1))
    assert ok.occurred_to is not None
    for to in (T0, T0 - timedelta(days=1)):
        with pytest.raises(FilterError):
            normalize(occurred_from=T0, occurred_to=to)
    assert normalize(occurred_from=T0).occurred_to is None            # open-ended is fine
    assert normalize(occurred_to=T0).occurred_from is None


def test_actor_must_be_a_positive_id():
    assert normalize(actor_user_id=5).actor_user_id == 5
    for bad in (0, -1):
        with pytest.raises(FilterError):
            normalize(actor_user_id=bad)
