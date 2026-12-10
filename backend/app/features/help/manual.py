"""Role user manuals: a STRICT parser for the restricted Markdown the manuals are written in, and the per-caller filter.

PURE Python (no FastAPI, no database). The output is structured data, never HTML, so nothing a manual contains can be
rendered as markup by the browser.

Format (anything else is a ManualFormatError, so a typo fails the tests instead of reaching a user):

    # Title                              exactly one, on the first non-blank line
    <!-- role: PBS_OPERATOR -->          right after the title; must match the file the role is mapped to
    paragraphs / lists / notes           the description, before the first `##`
    ## Section  /  ### Subsection        ids are slugs of the titles, unique per manual
    <!-- route: /entries/enter -->       optional, under a heading (blank lines allowed, no text between): the app page the section documents
    <!-- requires: entries:approve -->   optional, under a heading likewise: shown only to a caller holding ANY listed
                                         permission (comma-separated); a `###` is also hidden when its `##` is hidden
    - item / * item / 1. item            one line per item, no nesting
    | a | b |  +  |---|---|              table: header row, separator row, body rows
    > text                               a note
    blank line                           ends a paragraph, list, table or note

Inline: **bold**, `code`, [label](/app/route). Links must point inside the application (start with "/").
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from app.core.permissions import Perm, RoleName

ROLE_MANUAL_FILES: dict[RoleName, str] = {
    RoleName.SUPER_ADMIN: "super-admin.md",
    RoleName.REB_ADMIN: "reb-admin.md",
    RoleName.REB_OPERATOR: "reb-operator.md",
    RoleName.REB_REPORT_VIEWER: "reb-report-viewer.md",
    RoleName.PBS_ADMIN: "pbs-admin.md",
    RoleName.PBS_OPERATOR: "pbs-operator.md",
    RoleName.PBS_REPORT_VIEWER: "pbs-report-viewer.md",
}

SpanKind = Literal["text", "strong", "code", "link"]


class ManualFormatError(ValueError):
    def __init__(self, line_no: int, message: str) -> None:
        super().__init__(f"line {line_no}: {message}")
        self.line_no = line_no


@dataclass(frozen=True)
class Span:
    kind: SpanKind
    text: str
    href: str | None = None


@dataclass(frozen=True)
class Paragraph:
    spans: tuple[Span, ...]
    kind: Literal["paragraph"] = "paragraph"


@dataclass(frozen=True)
class Note:
    spans: tuple[Span, ...]
    kind: Literal["note"] = "note"


@dataclass(frozen=True)
class ListBlock:
    ordered: bool
    items: tuple[tuple[Span, ...], ...]
    kind: Literal["list"] = "list"


@dataclass(frozen=True)
class Table:
    header: tuple[tuple[Span, ...], ...]
    rows: tuple[tuple[tuple[Span, ...], ...], ...]
    kind: Literal["table"] = "table"


Block = Paragraph | Note | ListBlock | Table


@dataclass
class Section:
    id: str
    title: str
    level: int
    route: str | None = None
    requires: frozenset[str] = frozenset()
    blocks: list[Block] = field(default_factory=list)


@dataclass
class Manual:
    role: str
    title: str
    description: list[Block]
    sections: list[Section]


_MARKER = re.compile(r"^<!--\s*(role|route|requires)\s*:\s*(.*?)\s*-->$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_ORDERED = re.compile(r"^\d+\.\s+(.*\S)\s*$")
_UNORDERED = re.compile(r"^[-*]\s+(.*\S)\s*$")
_TABLE_SEP = re.compile(r"^\|(\s*:?-{3,}:?\s*\|)+$")
_ROUTE = re.compile(r"^/[a-z0-9\-/]*$")
_INLINE = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)")
_TAG = re.compile(r"<[A-Za-z/!]")
_PERMS = frozenset(p.value for p in Perm)


def slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return slug or "section"


def parse_inline(text: str, line_no: int) -> tuple[Span, ...]:
    spans: list[Span] = []
    pos = 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            spans.append(Span("text", text[pos : m.start()]))
        if m.group(1) is not None:
            spans.append(Span("strong", m.group(1)))
        elif m.group(2) is not None:
            spans.append(Span("code", m.group(2)))
        else:
            href = m.group(4)
            if not _ROUTE.match(href):
                raise ManualFormatError(
                    line_no, f"links must point to an application route, not {href!r}"
                )
            spans.append(Span("link", m.group(3), href))
        pos = m.end()
    if pos < len(text):
        spans.append(Span("text", text[pos:]))
    if any(_TAG.search(s.text) for s in spans if s.kind == "text"):
        raise ManualFormatError(line_no, "raw HTML is not allowed (write tags in `code` if needed)")
    return tuple(spans)


def _cells(line: str, line_no: int) -> tuple[tuple[Span, ...], ...]:
    if not line.endswith("|"):
        raise ManualFormatError(line_no, "a table row must start and end with |")
    return tuple(parse_inline(c.strip(), line_no) for c in line[1:-1].split("|"))


def parse_manual(source: str) -> Manual:
    lines = source.splitlines()
    title: str | None = None
    role: str | None = None
    description: list[Block] = []
    sections: list[Section] = []
    ids: set[str] = set()

    # Block being built: ("paragraph"|"note", [text lines]) or ("list", ordered, [items]) or ("table", [rows]).
    para: list[str] = []
    para_kind = "paragraph"
    items: list[tuple[Span, ...]] = []
    ordered = False
    table: list[tuple[tuple[Span, ...], ...]] = []
    table_start = 0
    after_heading = (
        False  # markers are allowed only directly under a heading (or the title for `role`)
    )

    def target() -> list[Block]:
        return sections[-1].blocks if sections else description

    def flush(line_no: int) -> None:
        nonlocal para, items, table, para_kind
        if para:
            spans = parse_inline(" ".join(para), line_no)
            target().append(Note(spans) if para_kind == "note" else Paragraph(spans))
            para = []
        if items:
            target().append(ListBlock(ordered, tuple(items)))
            items = []
        if table:
            if len(table) < 2:
                raise ManualFormatError(
                    table_start, "a table needs a header row and at least one body row"
                )
            header, *rows = table
            if any(len(r) != len(header) for r in rows):
                raise ManualFormatError(
                    table_start, "every table row needs as many cells as the header"
                )
            target().append(Table(header, tuple(rows)))
            table = []
        para_kind = "paragraph"

    expect_sep = False
    for n, raw in enumerate(lines, start=1):
        line = raw.rstrip()
        stripped = line.strip()
        if title is None:
            if not stripped:
                continue
            m = _HEADING.match(stripped)
            if not m or len(m.group(1)) != 1:
                raise ManualFormatError(n, "a manual starts with one '# Title' line")
            title = m.group(2)
            after_heading = True
            continue

        if stripped and line != stripped:
            raise ManualFormatError(
                n, "indented text is not supported (no nested lists or code blocks)"
            )
        if expect_sep:
            if not _TABLE_SEP.match(stripped):
                raise ManualFormatError(
                    n, "the row after a table header must be a separator like |---|---|"
                )
            expect_sep = False
            continue

        marker = _MARKER.match(stripped)
        if marker:
            key, value = marker.groups()
            if not after_heading:
                raise ManualFormatError(n, f"a {key} marker must directly follow a heading")
            if key == "role":
                if sections or role is not None:
                    raise ManualFormatError(
                        n, "the role marker belongs directly under the title, once"
                    )
                if value not in {r.value for r in RoleName}:
                    raise ManualFormatError(n, f"unknown role {value!r}")
                role = value
            elif not sections:
                raise ManualFormatError(n, f"a {key} marker belongs under a ## or ### heading")
            elif key == "route":
                if not _ROUTE.match(value) or sections[-1].route is not None:
                    raise ManualFormatError(n, f"bad or repeated route {value!r}")
                sections[-1].route = value
            else:
                perms = frozenset(p.strip() for p in value.split(",") if p.strip())
                unknown = sorted(perms - _PERMS)
                if not perms or unknown or sections[-1].requires:
                    raise ManualFormatError(
                        n, f"bad or repeated requires {value!r} (unknown: {unknown})"
                    )
                sections[-1].requires = perms
            continue
        if stripped.startswith("<!--") or stripped.startswith("<"):
            raise ManualFormatError(
                n, "only role/route/requires markers are allowed; no other HTML or comments"
            )

        heading = _HEADING.match(stripped)
        if heading:
            flush(n)
            level = len(heading.group(1))
            if level not in (2, 3):
                raise ManualFormatError(n, "only one # title, then ## and ### headings")
            if level == 3 and not any(s.level == 2 for s in sections):
                raise ManualFormatError(n, "a ### heading needs a ## heading before it")
            if role is None:
                raise ManualFormatError(n, "the role marker must come before the first section")
            sid = slugify(heading.group(2))
            if sid in ids:
                raise ManualFormatError(n, f"duplicate section id {sid!r}; reword the heading")
            ids.add(sid)
            sections.append(Section(sid, heading.group(2), level))
            after_heading = True
            continue
        if not stripped:  # blank lines may sit between a heading and its markers
            flush(n)
            continue
        after_heading = False
        if stripped.startswith("|"):
            if para or items:
                flush(n)
            if not table:
                table_start = n
                table.append(_cells(stripped, n))
                expect_sep = True
            else:
                table.append(_cells(stripped, n))
            continue
        if table:
            raise ManualFormatError(n, "leave a blank line after a table")
        om, um = _ORDERED.match(stripped), _UNORDERED.match(stripped)
        if om or um:
            this_ordered = om is not None
            if para or (items and ordered != this_ordered):
                flush(n)
            ordered = this_ordered
            items.append(parse_inline((om or um).group(1), n))  # type: ignore[union-attr]
            continue
        if items:
            raise ManualFormatError(
                n, "list items are one line each; leave a blank line after a list"
            )
        if stripped.startswith(">"):
            if para and para_kind != "note":
                flush(n)
            para_kind = "note"
            para.append(stripped[1:].strip())
            continue
        if para_kind == "note":
            raise ManualFormatError(n, "every line of a note starts with >")
        para.append(stripped)

    if expect_sep:
        raise ManualFormatError(len(lines), "a table header needs a separator row")
    flush(len(lines))
    if title is None:
        raise ManualFormatError(1, "the manual is empty")
    if role is None:
        raise ManualFormatError(1, "missing <!-- role: ... --> marker under the title")
    return Manual(role, title, description, sections)


def visible_sections(sections: list[Section], has: Callable[[str], bool]) -> list[Section]:
    """Sections the caller may see: each `requires` set needs ANY one permission; a hidden `##` hides its `###`."""
    out: list[Section] = []
    parent_visible = True
    for s in sections:
        allowed = not s.requires or any(has(p) for p in s.requires)
        if s.level == 2:
            parent_visible = allowed
            if allowed:
                out.append(s)
        elif parent_visible and allowed:
            out.append(s)
    return out
