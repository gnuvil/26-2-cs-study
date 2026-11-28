"""HTTP layer for documents: parse the request, call the service, shape the response."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Response, UploadFile, status

from lym_gnuvil.db import DB
from lym_gnuvil.schemas import MAX_TITLE_LENGTH, Document, DocumentCreate, DocumentFromURL, DocumentPage
from lym_gnuvil.security import AdminOnly, IsAdmin
from lym_gnuvil.services import documents as service
from lym_gnuvil.services import registration
from lym_gnuvil.services.fetcher import Fetcher, get_fetcher
from lym_gnuvil.services.uploads import MAX_UPLOAD_BYTES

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
        return registration.register_upload(conn, file.filename or "", data, title)
    except registration.RegistrationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/from-url", status_code=status.HTTP_201_CREATED, dependencies=[AdminOnly])
def create_document_from_url(
    body: DocumentFromURL,
    conn: DB,
    fetcher: Annotated[Fetcher, Depends(get_fetcher)],
) -> Document:
    """Fetch a web page, keep only its main text, and register it.

    Private/local addresses are refused, and the site's robots.txt is respected.
    Naver Blog addresses are read through their mobile version.
    """
    try:
        return registration.register_url(conn, fetcher, str(body.url), body.title)
    except registration.RegistrationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("")
def list_documents(
    conn: DB,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentPage:
    """List stored documents, newest first."""
    return service.list_documents(conn, limit=limit, offset=offset)


@router.get("/{document_id}")
def get_document(document_id: int, conn: DB, admin: IsAdmin) -> Document:
    """One document. Pages fetched from other sites show only an excerpt
    (`content_truncated: true`) unless the admin password is sent."""
    document = service.get_document(conn, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="문서를 찾을 수 없습니다.")
    return document if admin else service.public_view(document)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[AdminOnly])
def delete_document(document_id: int, conn: DB) -> Response:
    """Delete a document. Requires the admin password."""
    if not service.delete_document(conn, document_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="문서를 찾을 수 없습니다.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
