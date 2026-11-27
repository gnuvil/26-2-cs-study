"""HTTP layer for documents: parse the request, call the service, shape the response."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status

from lym_gnuvil.db import DB
from lym_gnuvil.schemas import Document, DocumentCreate, DocumentPage
from lym_gnuvil.security import AdminOnly
from lym_gnuvil.services import documents as service

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[AdminOnly])
def create_document(body: DocumentCreate, conn: DB) -> Document:
    """Register a document typed in by hand. Requires the admin password."""
    return service.create_document(conn, title=body.title, content=body.content)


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
