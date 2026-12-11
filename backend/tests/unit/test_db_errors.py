from app.core.db_errors import map_db_error
from app.core.exceptions import Conflict, Invalid


class Diag:
    def __init__(self, constraint: str | None = None, message: str = "") -> None:
        self.constraint_name, self.message_primary = constraint, message


class Orig(Exception):
    def __init__(self, sqlstate: str, constraint: str | None = None, message: str = "") -> None:
        self.sqlstate, self.diag = sqlstate, Diag(constraint, message)


class Wrapper(Exception):
    def __init__(self, orig: Exception) -> None:
        self.orig = orig


def m(state: str, constraint: str | None = None, message: str = ""):  # type: ignore[no-untyped-def]
    return map_db_error(Wrapper(Orig(state, constraint, message)))


def test_known_mappings() -> None:
    assert isinstance(m("23P01"), Conflict) and "overlaps" in m("23P01").message
    assert m("23505", "uq_pbs_code").message == "A PBS with this code already exists"
    assert isinstance(m("23503"), Conflict)
    assert isinstance(m("23502"), Invalid)
    assert m("23514", "ck_entry_hour").message == "entry_hour must be between 0 and 23"


def test_trigger_messages_pass_through_and_unknown_is_none() -> None:
    assert m("23001", None, "assignment has measurements and cannot be deleted").message.startswith(
        "assignment has"
    )
    assert m("23514", None, "entry_date is outside the effective range of the feeder assignment")
    assert m("40001") is None
    assert isinstance(m("22P02"), Invalid)
    assert isinstance(m("XX000", None, "invalid GeoJSON representation"), Invalid)
    assert m("XX000", None, "something else") is None
