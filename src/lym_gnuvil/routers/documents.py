"""HTTP layer for documents: parse the request, call the service, shape the response."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Response, UploadFile, status

from lym_gnuvil.db import DB
from lym_gnuvil.schemas import MAX_TITLE_LENGTH, Document, DocumentCreate, DocumentFromURL, DocumentPage
from lym_gnuvil.security import AdminOnly
from lym_gnuvil.services import documents as service
from lym_gnuvil.services.extractor import ExtractionError, extract
from lym_gnuvil.services.fetcher import Fetcher, FetchError, get_fetcher, strip_fragment
from lym_gnuvil.services.uploads import MAX_UPLOAD_BYTES, UploadError, parse_upload

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[AdminOnly])
def create_document(body: DocumentCreate, conn: DB) -> Document:
    """Register a document typed in by hand. Requires the admin password."""
    return service.create_document(conn, title=body.title, content=body.content)


@router.post("/upload", status_code=status.HTTP_201_CREATED, dependencies=[AdminOnly])
def upload_document(
    conn: DB,
    file: UploadFile,
    title: Annotated[str | None, Form(max_length=MAX_TITLE_LENGTH)] = None,
) -> Document:
    """Register a .txt or .md file (max 1 MB, UTF-8 or CP949).

    Title: the `title` field if given, else the first `# heading` of a
    Markdown file, else the file name.
    """
    # Read one byte more than allowed: if we get it, the file is too big.
    # Never call file.read() without a limit on user uploads.
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    try:
        doc_title, content = parse_upload(file.filename or "", data, title)
    except UploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return service.create_document(conn, title=doc_title, content=content, source_type="upload")


@router.post("/from-url", status_code=status.HTTP_201_CREATED, dependencies=[AdminOnly])
def create_document_from_url(
    body: DocumentFromURL,
    conn: DB,
    fetcher: Annotated[Fetcher, Depends(get_fetcher)],
) -> Document:
    """Fetch a web page, keep only its main text, and register it.

    Private/local addresses are refused, and the site's robots.txt is respected.
    """
    url = strip_fragment(str(body.url))
    _reject_duplicate(conn, url)  # check before spending time on the fetch
    try:
        page = fetcher.fetch_page(url)
        extracted = extract(page)
    except (FetchError, ExtractionError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    if page.url != url:
        _reject_duplicate(conn, page.url)  # redirected to a page we already have

    try:
        return service.create_document(
            conn,
            title=(body.title or "").strip() or extracted.title,
            content=extracted.text,
            source_type="url",
            source_url=page.url,
        )
    except service.DuplicateSourceURLError as exc:  # saved by someone else meanwhile
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This URL is already saved.") from exc


def _reject_duplicate(conn: DB, url: str) -> None:
    existing = service.find_by_source_url(conn, url)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This URL is already saved as document {existing}.",
        )


@router.get("")
def list_documents(
    conn: DB,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentPage:
    """List stored documents, newest first."""
    return service.list_documents(conn, limit=limit, offset=offset)


@router.get("/{document_id}")
def get_document(document_id: int, conn: DB) -> Document:
    document = service.get_document(conn, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    return document


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[AdminOnly])
def delete_document(document_id: int, conn: DB) -> Response:
    """Delete a document. Requires the admin password."""
    if not service.delete_document(conn, document_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
