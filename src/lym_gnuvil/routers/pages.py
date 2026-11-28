"""Web pages (HTML) built with Jinja2 templates and htmx.

Two kinds of routes:
- pages:     full HTML documents, e.g. GET /, GET /admin/add
- fragments: small pieces of HTML that htmx swaps into an existing page,
             e.g. GET /ui/search returns only the result list

Everything for the admin lives under /admin/. That matters for HTTP Basic:
after the password prompt, the browser automatically re-sends the password
only for URLs under the path that asked for it.

Pages call the same services as the JSON API, so behaviour is identical.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Query, Request, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from lym_gnuvil.config import Settings, get_settings
from lym_gnuvil.db import DB
from lym_gnuvil.routers.collect import get_collector
from lym_gnuvil.schemas import MAX_COLLECT_RESULTS, DocumentCreate, DocumentFromURL
from lym_gnuvil.security import AdminOnly, IsAdmin
from lym_gnuvil.services import collector as collect_service
from lym_gnuvil.services import documents as document_service
from lym_gnuvil.services import registration
from lym_gnuvil.services import search as search_service
from lym_gnuvil.services.fetcher import Fetcher, get_fetcher
from lym_gnuvil.services.uploads import MAX_UPLOAD_BYTES

SEARCH_PAGE_SIZE = 10
ADMIN_PAGE_SIZE = 30
KST = ZoneInfo("Asia/Seoul")

templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")

SOURCE_LABELS = {"manual": "직접 입력", "upload": "업로드", "url": "웹 페이지", "collect": "키워드 수집"}


def _kst(value: str | None) -> str:
    """'2026-11-27 17:00:45' (UTC, as stored) -> '2026-11-28 02:00' (Korea time)."""
    if not value:
        return ""
    stored = datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    return stored.astimezone(KST).strftime("%Y-%m-%d %H:%M")


def _host(url: str | None) -> str:
    return urlsplit(url or "").hostname or ""


templates.env.filters["kst"] = _kst
templates.env.filters["host"] = _host
templates.env.globals["SOURCE_LABELS"] = SOURCE_LABELS
templates.env.globals["MAX_COLLECT_RESULTS"] = MAX_COLLECT_RESULTS


def render(request: Request, name: str, status_code: int = 200, **context) -> HTMLResponse:
    # Jinja2 escapes every {{ value }} by default, so text from documents
    # can't inject HTML. Only values marked `|safe` are inserted as-is.
    return templates.TemplateResponse(request, name, context, status_code=status_code)


def flash(request: Request, message: str, ok: bool, status_code: int = 200, **context) -> HTMLResponse:
    return render(request, "_flash.html", status_code=status_code, message=message, ok=ok, **context)


# --- public pages ---------------------------------------------------------

public = APIRouter(include_in_schema=False)


@public.get("/")
def home(request: Request, conn: DB, q: str = "") -> HTMLResponse:
    """Search page. Works without JavaScript too: the form submits to /?q=..."""
    q = q.strip()[:200]
    context = _search_context(conn, q, offset=0)
    return render(request, "search.html", **context)


@public.get("/ui/search")
def search_fragment(
    request: Request,
    conn: DB,
    q: str = "",
    offset: Annotated[int, Query(ge=0)] = 0,
) -> HTMLResponse:
    """Results list for htmx: typing in the box, or the "더 보기" button."""
    q = q.strip()[:200]
    response = render(request, "_results.html", more=offset > 0, **_search_context(conn, q, offset))
    if offset == 0:
        # Make the address bar show /?q=..., so reload and back/forward work.
        response.headers["HX-Push-Url"] = f"/?q={quote(q)}" if q else "/"
    return response


def _search_context(conn, q: str, offset: int) -> dict:
    if not q:
        total = document_service.list_documents(conn, limit=1, offset=0).total
        return {"q": "", "result": None, "document_count": total, "next_offset": None}
    result = search_service.search(conn, q, limit=SEARCH_PAGE_SIZE, offset=offset)
    end = offset + len(result.results)
    return {"q": q, "result": result, "document_count": None, "next_offset": end if end < result.total else None}


@public.get("/doc/{document_id}")
def document_page(request: Request, document_id: int, conn: DB, admin: IsAdmin) -> HTMLResponse:
    document = document_service.get_document(conn, document_id)
    if document is None:
        return render(request, "not_found.html", status_code=404)
    shown = document if admin else document_service.public_view(document)
    return render(request, "document.html", doc=shown, admin_view=False)


# --- admin pages ----------------------------------------------------------

admin = APIRouter(prefix="/admin", dependencies=[AdminOnly], include_in_schema=False)


@admin.get("/")
def admin_documents(request: Request, conn: DB, offset: Annotated[int, Query(ge=0)] = 0) -> HTMLResponse:
    page = document_service.list_documents(conn, limit=ADMIN_PAGE_SIZE, offset=offset)
    return render(request, "admin_documents.html", page=page, page_size=ADMIN_PAGE_SIZE, nav="documents")


@admin.get("/doc/{document_id}")
def admin_document(request: Request, document_id: int, conn: DB) -> HTMLResponse:
    document = document_service.get_document(conn, document_id)
    if document is None:
        return render(request, "not_found.html", status_code=404)
    return render(request, "document.html", doc=document, admin_view=True, nav="documents")


@admin.get("/add")
def admin_add(request: Request) -> HTMLResponse:
    return render(request, "admin_add.html", nav="add", max_upload_mb=MAX_UPLOAD_BYTES // (1024 * 1024))


@admin.get("/collect")
def admin_collect(request: Request, conn: DB, job: int | None = None) -> HTMLResponse:
    current = collect_service.get_job_detail(conn, job) if job else None
    return render(request, "admin_collect.html", nav="collect", jobs=collect_service.list_jobs(conn), job=current)


# --- admin fragments (htmx) -----------------------------------------------


@admin.post("/ui/documents")
def add_manual(
    request: Request, conn: DB, title: Annotated[str, Form()] = "", content: Annotated[str, Form()] = ""
) -> HTMLResponse:
    try:
        body = DocumentCreate(title=title, content=content)
    except ValidationError:
        return flash(request, "제목과 본문을 입력하세요 (제목은 200자 이하).", ok=False, status_code=422)
    document = document_service.create_document(conn, title=body.title, content=body.content)
    return flash(request, "저장했습니다.", ok=True, doc=document)


@admin.post("/ui/upload")
def add_upload(
    request: Request, conn: DB, file: UploadFile | None = None, title: Annotated[str, Form()] = ""
) -> HTMLResponse:
    if file is None or not file.filename:
        return flash(request, "파일을 선택하세요.", ok=False, status_code=422)
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    try:
        document = registration.register_upload(conn, file.filename, data, title)
    except registration.RegistrationError as exc:
        return flash(request, str(exc), ok=False, status_code=exc.status_code)
    return flash(request, "저장했습니다.", ok=True, doc=document)


@admin.post("/ui/from-url")
def add_from_url(
    request: Request,
    conn: DB,
    fetcher: Annotated[Fetcher, Depends(get_fetcher)],
    url: Annotated[str, Form()] = "",
    title: Annotated[str, Form()] = "",
) -> HTMLResponse:
    try:
        body = DocumentFromURL(url=url.strip(), title=title.strip() or None)
    except ValidationError:
        return flash(request, "올바른 주소를 입력하세요 (예: https://example.com/글).", ok=False, status_code=422)
    try:
        document = registration.register_url(conn, fetcher, str(body.url), body.title)
    except registration.RegistrationError as exc:
        existing = getattr(exc, "document_id", None)
        doc = document_service.get_document(conn, existing) if existing else None
        return flash(request, str(exc), ok=False, status_code=exc.status_code, doc=doc)
    return flash(request, "저장했습니다.", ok=True, doc=document)


@admin.delete("/ui/documents/{document_id}")
def delete_document(document_id: int, conn: DB) -> HTMLResponse:
    document_service.delete_document(conn, document_id)
    # An empty 200 response: htmx replaces the table row with nothing.
    return HTMLResponse("")


@admin.post("/ui/collect")
def start_collect(
    request: Request,
    conn: DB,
    background_tasks: BackgroundTasks,
    collector: Annotated[collect_service.Collector, Depends(get_collector)],
    keyword: Annotated[str, Form()] = "",
    max_results: Annotated[int, Form()] = 10,
) -> HTMLResponse:
    keyword = keyword.strip()
    if not keyword or len(keyword) > 100:
        return flash(request, "키워드를 입력하세요 (100자 이하).", ok=False, status_code=422)
    max_results = min(max(max_results, 1), MAX_COLLECT_RESULTS)
    try:
        job = collect_service.create_job(conn, keyword, "wikipedia", max_results)
    except collect_service.JobAlreadyRunningError as exc:
        return flash(request, str(exc), ok=False, status_code=409)
    background_tasks.add_task(collector.run, job.id)
    response = render(request, "_job.html", job=collect_service.get_job_detail(conn, job.id))
    response.headers["HX-Push-Url"] = f"/admin/collect?job={job.id}"
    return response


@admin.get("/ui/collect/{job_id}")
def job_fragment(request: Request, job_id: int, conn: DB) -> HTMLResponse:
    """Polled every second by the page while the job is running."""
    job = collect_service.get_job_detail(conn, job_id)
    if job is None:
        return flash(request, "수집 작업을 찾을 수 없습니다.", ok=False, status_code=404)
    return render(request, "_job.html", job=job)


@admin.post("/ui/collect/{job_id}/accept")
def accept_fragment(
    request: Request,
    job_id: int,
    conn: DB,
    fetcher: Annotated[Fetcher, Depends(get_fetcher)],
    settings: Annotated[Settings, Depends(get_settings)],
    candidate_ids: Annotated[list[int], Form()] = [],
) -> HTMLResponse:
    if not candidate_ids:
        job = collect_service.get_job_detail(conn, job_id)
        return render(request, "_job.html", job=job, message="저장할 문서를 하나 이상 고르세요.", ok=False)
    try:
        result = collect_service.accept(conn, job_id, candidate_ids, fetcher, settings.wikipedia_language)
    except collect_service.JobNotReadyError as exc:
        return flash(request, str(exc), ok=False, status_code=409)
    if result is None:
        return flash(request, "수집 작업을 찾을 수 없습니다.", ok=False, status_code=404)
    message, ok = _accept_message(result)
    return render(request, "_job.html", job=collect_service.get_job_detail(conn, job_id), message=message, ok=ok)


def _accept_message(result) -> tuple[str, bool]:
    """'2개 문서를 저장했습니다. 1개는 이미 저장되어 있습니다. ...'"""
    parts = [f"{len(result.accepted)}개 문서를 저장했습니다."]
    already = sum(s.reason in ("already_saved", "already_accepted") for s in result.skipped)
    if already:
        parts.append(f"{already}개는 이미 저장되어 있습니다.")
    failed = [s for s in result.skipped if s.reason == "fetch_failed"]
    if failed:
        parts.append(f"{len(failed)}개는 본문을 가져오지 못했습니다 ({failed[0].message}).")
    limited = [s for s in result.skipped if s.reason == "rate_limited"]
    if limited:
        parts.append(f"{len(limited)}개는 저장하지 못했습니다: {limited[0].message}")
    return " ".join(parts), not (failed or limited)
