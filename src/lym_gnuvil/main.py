import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from lym_gnuvil.config import get_settings
from lym_gnuvil.csrf import CSRF_MESSAGE, is_cross_site_write
from lym_gnuvil.db import connect, init_db
from lym_gnuvil.routers import collect, documents, pages, search
from lym_gnuvil.services.collector import fail_interrupted_jobs

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Runs once when the server starts (before the first request).
    settings = get_settings()
    if not settings.contact:
        logger.warning(
            "GNUVIL_CONTACT is not set: Wikipedia allows only 10 requests/minute, so saving collected "
            "pages will be slow. Set it to an email address or URL (see .env.example)."
        )
    db_path = settings.db_path
    init_db(db_path)
    conn = connect(db_path)
    try:
        if count := fail_interrupted_jobs(conn):
            logger.warning("Marked %d interrupted collect job(s) as failed", count)
    finally:
        conn.close()
    yield


app = FastAPI(title="gnuvil", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def reject_cross_site_writes(request: Request, call_next):
    """Middleware runs for every request, before any route. See csrf.py."""
    if is_cross_site_write(request):
        return JSONResponse({"detail": CSRF_MESSAGE}, status_code=403)
    return await call_next(request)


# JSON API (also listed on /docs)
app.include_router(documents.router)
app.include_router(search.router)
app.include_router(collect.router)

# Web pages
app.include_router(pages.public)
app.include_router(pages.admin)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check used by Docker's HEALTHCHECK."""
    return {"status": "ok"}
