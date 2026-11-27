"""Pydantic models: the shapes of request and response bodies.

FastAPI validates incoming JSON against these (bad input -> 422 error)
and uses them to build the /docs page.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

SourceType = Literal["manual", "upload", "url", "collect"]

MAX_TITLE_LENGTH = 200
MAX_CONTENT_LENGTH = 1_000_000  # characters, roughly 1-3 MB of text
PREVIEW_LENGTH = 200


class DocumentCreate(BaseModel):
    # Strip surrounding spaces first, so "   " counts as empty and is rejected.
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=MAX_TITLE_LENGTH, examples=["검색엔진 만들기"])
    content: str = Field(
        min_length=1, max_length=MAX_CONTENT_LENGTH, examples=["FastAPI와 SQLite로 검색엔진을 만든다."]
    )


class DocumentFromURL(BaseModel):
    # HttpUrl rejects non-URLs and normalizes the rest (e.g. Korean domain
    # names are converted to their ASCII "punycode" form).
    url: HttpUrl = Field(examples=["https://ko.wikipedia.org/wiki/검색_엔진"])
    title: str | None = Field(
        default=None, max_length=MAX_TITLE_LENGTH, description="비워 두면 페이지 제목을 사용합니다."
    )


class Document(BaseModel):
    id: int
    title: str
    content: str
    source_type: SourceType
    source_url: str | None
    created_at: str  # UTC, "YYYY-MM-DD HH:MM:SS"


class DocumentSummary(BaseModel):
    """List item: a short preview instead of the full content."""

    id: int
    title: str
    preview: str
    source_type: SourceType
    source_url: str | None
    created_at: str


class DocumentPage(BaseModel):
    items: list[DocumentSummary]
    total: int
    limit: int
    offset: int


class SearchHit(BaseModel):
    id: int
    title: str
    # Short excerpt around the first match, as *already-escaped* HTML with
    # matches wrapped in <mark>. Safe to insert into a page as-is.
    snippet: str
    source_type: SourceType
    source_url: str | None
    created_at: str


class SearchResult(BaseModel):
    query: str
    total: int
    limit: int
    offset: int
    results: list[SearchHit]
