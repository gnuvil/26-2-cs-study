from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from lym_gnuvil.db import DB
from lym_gnuvil.schemas import SearchResult
from lym_gnuvil.services import search as service

router = APIRouter(tags=["search"])


@router.get("/search")
def search(
    conn: DB,
    q: Annotated[str, Query(min_length=1, max_length=200, description="검색어. 띄어쓰기로 나눈 단어가 모두 들어간 문서를 찾습니다.")],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SearchResult:
    """Search stored documents. Public (no password needed)."""
    if not q.strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Query is blank.")
    return service.search(conn, q, limit=limit, offset=offset)
