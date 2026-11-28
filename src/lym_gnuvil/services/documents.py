"""Document storage logic. Knows SQL, knows nothing about HTTP.

Every function takes an open connection, so tests and future callers
(file upload, collector) can reuse them without going through FastAPI.
"""

import sqlite3
from urllib.parse import urlsplit

from lym_gnuvil.schemas import PREVIEW_LENGTH, Document, DocumentPage, DocumentSummary, SourceType
from lym_gnuvil.text import normalize


EXCERPT_LENGTH = 300


class DuplicateSourceURLError(Exception):
    """A document with the same source_url is already stored."""


def is_fully_public(document: Document) -> bool:
    """May anyone read this document in full?

    Yes for the admin's own writing (typed in or uploaded) and for Wikipedia
    (CC BY-SA: free to republish with attribution). Other pages fetched from
    the web belong to their authors: the public gets an excerpt and a link to
    the original, like a search engine, not a copy.
    """
    if document.source_type in ("manual", "upload"):
        return True
    host = urlsplit(document.source_url or "").hostname or ""
    return host.endswith(".wikipedia.org")


def public_view(document: Document) -> Document:
    """The document as a non-admin visitor may see it."""
    if is_fully_public(document) or len(document.content) <= EXCERPT_LENGTH:
        return document
    excerpt = document.content[:EXCERPT_LENGTH].rstrip() + "…"
    return document.model_copy(update={"content": excerpt, "content_truncated": True})


def create_document(
    conn: sqlite3.Connection,
    title: str,
    content: str,
    source_type: SourceType = "manual",
    source_url: str | None = None,
) -> Document:
    title, content = normalize(title), normalize(content)
    try:
        # `with conn:` wraps the block in a transaction: commit on success,
        # rollback if an exception escapes.
        with conn:
            cursor = conn.execute(
                "INSERT INTO documents (title, content, source_type, source_url) VALUES (?, ?, ?, ?)",
                # Always pass values as parameters (?), never with f-strings:
                # that is what prevents SQL injection.
                (title, content, source_type, source_url),
            )
    except sqlite3.IntegrityError as exc:
        if "documents.source_url" in str(exc):
            raise DuplicateSourceURLError(source_url) from exc
        raise
    document = get_document(conn, cursor.lastrowid)
    assert document is not None  # just inserted
    return document


def get_document(conn: sqlite3.Connection, document_id: int) -> Document | None:
    row = conn.execute(
        "SELECT id, title, content, source_type, source_url, created_at FROM documents WHERE id = ?",
        (document_id,),
    ).fetchone()
    return Document(**row) if row else None


def find_by_source_url(conn: sqlite3.Connection, source_url: str) -> int | None:
    """Return the id of the document saved from this URL, if any."""
    row = conn.execute("SELECT id FROM documents WHERE source_url = ?", (source_url,)).fetchone()
    return row["id"] if row else None


def list_documents(conn: sqlite3.Connection, limit: int, offset: int) -> DocumentPage:
    total = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    rows = conn.execute(
        """
        SELECT id, title, substr(content, 1, ?) AS preview, source_type, source_url, created_at
        FROM documents
        ORDER BY id DESC
        LIMIT ? OFFSET ?
        """,
        (PREVIEW_LENGTH, limit, offset),
    ).fetchall()
    return DocumentPage(
        items=[DocumentSummary(**row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def delete_document(conn: sqlite3.Connection, document_id: int) -> bool:
    """Return True if a document was deleted, False if it didn't exist."""
    with conn:
        cursor = conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
    return cursor.rowcount > 0
