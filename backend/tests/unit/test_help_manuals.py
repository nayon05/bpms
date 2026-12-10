"""User manuals (help feature): the strict parser, the shipped manual files, and which manual/sections a caller receives."""

from pathlib import Path

import pytest

from app.core.permissions import ROLE_PERMISSIONS, Principal, RoleName, Scope, ScopeKind
from app.features.help import service
from app.features.help.manual import (
    ROLE_MANUAL_FILES,
    ListBlock,
    ManualFormatError,
    Note,
    Paragraph,
    Span,
    Table,
    parse_manual,
    visible_sections,
)

GOOD = """# Example manual
<!-- role: PBS_OPERATOR -->

Intro with **bold**, `code` and a [link](/entries/enter).

## Page one
<!-- route: /entries/enter -->
<!-- requires: entries:write -->

1. First step
2. Second step

### Only for approvers
<!-- requires: entries:approve -->

- an item
- another item

## Table and note

| A | B |
|---|---|
| 1 | **2** |

> A note that
> spans two lines.
"""


def _principal(role: str, perms: frozenset[str] | None = None) -> Principal:
    perm_codes = (
        frozenset(p.value for p in ROLE_PERMISSIONS[RoleName(role)]) if perms is None else perms
    )
    if role == "SUPER_ADMIN":
        return Principal(1, "s@x.test", None, frozenset({role}), perm_codes, Scope(ScopeKind.ALL))
    return Principal(1, "u@x.test", 7, frozenset({role}), perm_codes, Scope(ScopeKind.PBS, 7))


# ---- parser -------------------------------------------------------------------------------------------------------------


def test_parses_every_supported_construct() -> None:
    m = parse_manual(GOOD)
    assert (m.title, m.role) == ("Example manual", "PBS_OPERATOR")
    assert m.description == [
        Paragraph(
            (
                Span("text", "Intro with "),
                Span("strong", "bold"),
                Span("text", ", "),
                Span("code", "code"),
                Span("text", " and a "),
                Span("link", "link", "/entries/enter"),
                Span("text", "."),
            )
        )
    ]
    one, approvers, table = m.sections
    assert (one.id, one.level, one.route, one.requires) == (
        "page-one",
        2,
        "/entries/enter",
        frozenset({"entries:write"}),
    )
    assert one.blocks == [
        ListBlock(True, ((Span("text", "First step"),), (Span("text", "Second step"),)))
    ]
    assert (approvers.level, approvers.requires) == (3, frozenset({"entries:approve"}))
    assert isinstance(approvers.blocks[0], ListBlock) and not approvers.blocks[0].ordered
    assert table.route is None and table.requires == frozenset()
    t, note = table.blocks
    assert isinstance(t, Table) and len(t.header) == 2 and t.rows[0][1] == (Span("strong", "2"),)
    assert note == Note((Span("text", "A note that spans two lines."),))


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("no title", "starts with one '# Title'"),
        ("# T\n\n## S\n", "role marker must come before"),
        ("# T\n<!-- role: NOBODY -->\n", "unknown role"),
        (
            "# T\n<!-- role: PBS_OPERATOR -->\n## S\ntext\n<!-- route: /x -->\n",
            "must directly follow a heading",
        ),
        ("# T\n<!-- role: PBS_OPERATOR -->\n## S\n<!-- requires: entries:fly -->\n", "unknown"),
        (
            "# T\n<!-- role: PBS_OPERATOR -->\n## S\n<!-- route: https://evil.test -->\n",
            "bad or repeated route",
        ),
        ("# T\n<!-- role: PBS_OPERATOR -->\n## S\n[x](https://evil.test)\n", "application route"),
        ("# T\n<!-- role: PBS_OPERATOR -->\n## S\n<script>alert(1)</script>\n", "no other HTML"),
        ("# T\n<!-- role: PBS_OPERATOR -->\n## S\ntext with <b>tag</b>\n", "raw HTML"),
        ("# T\n<!-- role: PBS_OPERATOR -->\n## S\n<!-- comment -->\n", "no other HTML"),
        ("# T\n<!-- role: PBS_OPERATOR -->\n## S\n## S\n", "duplicate section id"),
        ("# T\n<!-- role: PBS_OPERATOR -->\n### S\n", "needs a ## heading"),
        ("# T\n<!-- role: PBS_OPERATOR -->\n## S\n#### deep\n", "only one # title"),
        ("# T\n<!-- role: PBS_OPERATOR -->\n## S\n- a\n  - nested\n", "indented text"),
        ("# T\n<!-- role: PBS_OPERATOR -->\n## S\n- a\nwrapped item text\n", "one line each"),
        ("# T\n<!-- role: PBS_OPERATOR -->\n## S\n| a | b |\n| 1 | 2 |\n", "separator"),
        ("# T\n<!-- role: PBS_OPERATOR -->\n## S\n| a | b |\n|---|---|\n| 1 |\n", "as many cells"),
        ("# T\n<!-- role: PBS_OPERATOR -->\n## S\n    indented code\n", "indented text"),
    ],
)
def test_refuses_anything_outside_the_format(source: str, message: str) -> None:
    with pytest.raises(ManualFormatError, match=message):
        parse_manual(source)


def test_arrows_and_comparison_signs_in_text_are_fine() -> None:
    m = parse_manual("# T\n<!-- role: PBS_OPERATOR -->\n## S\nDRAFT -> SUBMITTED when a > b\n")
    assert m.sections[0].blocks == [Paragraph((Span("text", "DRAFT -> SUBMITTED when a > b"),))]


def test_a_hidden_section_hides_its_subsections() -> None:
    sections = parse_manual(GOOD).sections
    assert [s.id for s in visible_sections(sections, lambda p: p == "entries:write")] == [
        "page-one",
        "table-and-note",
    ]
    assert [s.id for s in visible_sections(sections, lambda p: p == "entries:approve")] == [
        "table-and-note"
    ]
    assert len(visible_sections(sections, lambda p: True)) == 3


# ---- shipped manual files -----------------------------------------------------------------------------------------------


def test_every_role_has_a_conventional_file_name() -> None:
    assert set(ROLE_MANUAL_FILES) == set(RoleName)
    for role, name in ROLE_MANUAL_FILES.items():
        assert (
            name == role.value.lower().replace("_", "-") + ".md"
        )  # the frontend check:manuals relies on this convention


def test_every_shipped_manual_parses_and_declares_its_own_role() -> None:
    shipped = sorted(service.MANUALS_DIR.glob("*.md"))
    assert shipped, "no manuals shipped"
    by_file = {name: role for role, name in ROLE_MANUAL_FILES.items()}
    for path in shipped:
        assert path.name in by_file, f"{path.name} is not mapped to a role"
        manual = parse_manual(path.read_text(encoding="utf-8"))
        assert manual.role == by_file[path.name].value, path.name
        for s in manual.sections:  # a manual never names a permission its role does not hold
            assert s.requires <= {p.value for p in ROLE_PERMISSIONS[by_file[path.name]]}, (
                path.name,
                s.id,
            )


# ---- which manual a caller gets -----------------------------------------------------------------------------------------


def test_a_pbs_operator_gets_the_pbs_operator_manual() -> None:
    manual, reason = service.manual_for(_principal("PBS_OPERATOR"))
    assert reason is None and manual is not None
    assert manual.role == "PBS_OPERATOR" and manual.title == "PBS Operator manual"


def test_sections_follow_the_permissions_held_now_not_the_role_seed() -> None:
    full, _ = service.manual_for(_principal("PBS_OPERATOR"))
    perms = frozenset(p.value for p in ROLE_PERMISSIONS[RoleName.PBS_OPERATOR]) - {"entries:submit"}
    cut, _ = service.manual_for(_principal("PBS_OPERATOR", perms))
    assert full is not None and cut is not None
    full_ids = {s.id for s in full.sections}
    cut_ids = {s.id for s in cut.sections}
    assert (
        "submitting-the-day-for-approval" in full_ids
        and "submitting-the-day-for-approval" not in cut_ids
    )
    assert cut_ids < full_ids


def test_an_account_without_exactly_one_known_role_gets_no_manual() -> None:
    two = Principal(
        1,
        "u@x.test",
        7,
        frozenset({"PBS_OPERATOR", "PBS_ADMIN"}),
        frozenset(),
        Scope(ScopeKind.PBS, 7),
    )
    none = Principal(1, "u@x.test", 7, frozenset(), frozenset(), Scope(ScopeKind.PBS, 7))
    custom = Principal(
        1, "u@x.test", 7, frozenset({"CUSTOM"}), frozenset(), Scope(ScopeKind.PBS, 7)
    )
    for p in (two, none, custom):
        assert service.manual_for(p) == (None, "no_single_role")


def test_a_role_whose_manual_is_not_written_gets_the_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(service, "MANUALS_DIR", tmp_path)
    service.load_manual.cache_clear()
    try:
        assert service.manual_for(_principal("PBS_OPERATOR")) == (None, "not_available")
    finally:
        service.load_manual.cache_clear()


def test_a_file_declaring_another_role_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "pbs-operator.md").write_text(
        "# T\n<!-- role: SUPER_ADMIN -->\n## S\ntext\n", encoding="utf-8"
    )
    monkeypatch.setattr(service, "MANUALS_DIR", tmp_path)
    service.load_manual.cache_clear()
    try:
        with pytest.raises(ValueError, match="declares role SUPER_ADMIN"):
            service.manual_for(_principal("PBS_OPERATOR"))
    finally:
        service.load_manual.cache_clear()
