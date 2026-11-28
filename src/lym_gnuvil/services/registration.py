"""Registering documents from files and URLs.

Shared by the JSON API (routers/documents.py) and the web pages
(routers/pages.py), so both behave exactly the same.
"""

import sqlite3
from urllib.parse import urlsplit, urlunsplit

from lym_gnuvil.schemas import Document
from lym_gnuvil.services import documents
from lym_gnuvil.services.extractor import ExtractionError, extract
from lym_gnuvil.services.fetcher import Fetcher, FetchError, strip_fragment
from lym_gnuvil.services.uploads import UploadError, parse_upload


class AlreadySavedError(Exception):
    status_code = 409

    def __init__(self, document_id: int):
        super().__init__(f"이미 저장된 주소입니다 ({document_id}번 문서).")
        self.document_id = document_id


# Every error a user can cause while registering. Each has `.status_code`,
# and its message (str(error)) is written to be shown to the user.
RegistrationError = (FetchError, ExtractionError, UploadError, AlreadySavedError)


def rewrite_url(url: str) -> str:
    """Swap URLs we know can't be read for an equivalent that can.

    Naver Blog's desktop page (blog.naver.com) is an empty frame that loads
    the post inside an <iframe>; the mobile page (m.blog.naver.com) has the
    post right in the HTML, at the same path.
    """
    parts = urlsplit(url)
    if parts.hostname == "blog.naver.com":
        return urlunsplit(parts._replace(netloc="m.blog.naver.com"))
    return url


def register_url(conn: sqlite3.Connection, fetcher: Fetcher, url: str, title: str | None = None) -> Document:
    url = rewrite_url(strip_fragment(url))
    _reject_duplicate(conn, url)  # check before spending time on the fetch
    page = fetcher.fetch_page(url)
    extracted = extract(page)
    if page.url != url:
        _reject_duplicate(conn, page.url)  # redirected to a page we already have
    try:
        return documents.create_document(
            conn,
            title=(title or "").strip() or extracted.title,
            content=extracted.text,
            source_type="url",
            source_url=page.url,
        )
    except documents.DuplicateSourceURLError:  # saved by another request meanwhile
        raise AlreadySavedError(documents.find_by_source_url(conn, page.url) or 0) from None


def register_upload(conn: sqlite3.Connection, filename: str, data: bytes, title: str | None = None) -> Document:
    doc_title, content = parse_upload(filename, data, title)
    return documents.create_document(conn, title=doc_title, content=content, source_type="upload")


def _reject_duplicate(conn: sqlite3.Connection, url: str) -> None:
    existing = documents.find_by_source_url(conn, url)
    if existing is not None:
        raise AlreadySavedError(existing)
