from typing import Annotated, Literal

from pydantic import BaseModel, Field


class SpanOut(BaseModel):
    kind: Literal["text", "strong", "code", "link"]
    text: str
    href: str | None = None  # an application route ("/..."), only on links


class ParagraphOut(BaseModel):
    kind: Literal["paragraph"]
    spans: list[SpanOut]


class NoteOut(BaseModel):
    kind: Literal["note"]
    spans: list[SpanOut]


class ListOut(BaseModel):
    kind: Literal["list"]
    ordered: bool
    items: list[list[SpanOut]]


class TableOut(BaseModel):
    kind: Literal["table"]
    header: list[list[SpanOut]]
    rows: list[list[list[SpanOut]]]


BlockOut = Annotated[ParagraphOut | NoteOut | ListOut | TableOut, Field(discriminator="kind")]


class SectionOut(BaseModel):
    id: str
    title: str
    level: int
    route: str | None
    blocks: list[BlockOut]


class ManualContentOut(BaseModel):
    role: str
    title: str
    description: list[BlockOut]
    sections: list[SectionOut]


class ManualOut(BaseModel):
    """The caller's own manual, or null with the reason (never another role's manual, never a list of manuals)."""

    manual: ManualContentOut | None
    reason: Literal["no_single_role", "not_available"] | None
