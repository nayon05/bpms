"""The settings exposed to the browser are an explicit allowlist and never include a secret."""

from types import SimpleNamespace

import pytest

from app.features.meta.logic import PUBLIC_SETTINGS, build_meta

SECRETS = {
    "secret_key": "TOPSECRET-key-0123456789",
    "database_url": "postgresql+psycopg://user:DBPASSWORD@host/db",
    "artifact_dir": "/srv/private/models",
    "cors_origins": ["https://internal.example"],
    "jwt_issuer": "internal-issuer",
    "access_token_expire_minutes": 15,
    "refresh_token_expire_days": 7,
    "worker_cpu_threads": 2,
}


POLICY = ("APPROVED", "CORRECTED", "LOCKED")


def _settings(**over):
    base = {
        "business_timezone": "Asia/Dhaka",
        "bulk_entry_max_items": 200,
        "target_approval_require_distinct_user": False,
    }
    return SimpleNamespace(**{**base, **SECRETS, **over})


def test_exposes_exactly_the_allowlisted_settings_and_their_values():
    meta = build_meta(_settings(), POLICY, 1)
    assert set(meta) == set(PUBLIC_SETTINGS) | {
        "report_default_statuses",
        "eligibility_policy_version",
    }
    assert (
        "report_default_statuses" not in PUBLIC_SETTINGS
    )  # D-02: the policy is data, not a setting
    assert meta == {
        "business_timezone": "Asia/Dhaka",
        "bulk_entry_max_items": 200,
        "target_approval_require_distinct_user": False,
        "report_default_statuses": ["APPROVED", "CORRECTED", "LOCKED"],
        "eligibility_policy_version": 1,
    }


def test_no_secret_name_or_value_can_appear_in_the_output():
    meta = build_meta(_settings(), POLICY, 1)
    blob = repr(meta)
    for name, value in SECRETS.items():
        assert name not in meta
        if isinstance(value, str):  # short numbers are checked by name only
            assert value not in blob
    assert "DBPASSWORD" not in blob and "TOPSECRET" not in blob and "internal.example" not in blob


def test_a_setting_added_to_the_application_later_is_not_exposed_by_default():
    meta = build_meta(_settings(brand_new_internal_flag="surprise"), POLICY, 1)
    assert "brand_new_internal_flag" not in meta


def test_demand_entry_is_no_longer_a_setting():
    # DEM-1: demand is derived by the server; nothing about entering it is a policy the UI must follow.
    assert "allow_demand_entry" not in PUBLIC_SETTINGS
    assert "allow_demand_entry" not in build_meta(_settings(allow_demand_entry=True), POLICY, 1)


def test_the_allowlist_has_no_obviously_sensitive_names():
    for name in PUBLIC_SETTINGS:
        for bad in ("secret", "password", "token", "url", "dir", "key", "origin", "issuer"):
            assert bad not in name, name


def test_values_follow_the_settings_and_lists_are_copies():
    s = _settings(target_approval_require_distinct_user=True, bulk_entry_max_items=50)
    meta = build_meta(s, ("APPROVED",), 3)
    assert (
        meta["target_approval_require_distinct_user"] is True and meta["bulk_entry_max_items"] == 50
    )
    assert (
        meta["report_default_statuses"] == ["APPROVED"] and meta["eligibility_policy_version"] == 3
    )
    original = ["APPROVED", "LOCKED"]
    meta2 = build_meta(_settings(), original, 1)
    meta2["report_default_statuses"].append("DRAFT")  # type: ignore[union-attr]
    assert original == ["APPROVED", "LOCKED"]


def test_a_missing_allowlisted_setting_fails_loudly_instead_of_being_guessed():
    s = _settings()
    del s.bulk_entry_max_items
    with pytest.raises(AttributeError):
        build_meta(s, POLICY, 1)
