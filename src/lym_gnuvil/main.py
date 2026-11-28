import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from lym_gnuvil.config import get_settings
from lym_gnuvil.db import connect, init_db
from lym_gnuvil.routers import collect, documents, search
from lym_gnuvil.services.collector import fail_interrupted_jobs

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Runs once when the server starts (before the first request).
    db_path = get_settings().db_path
    init_db(db_path)
    conn = connect(db_path)
    try:
        if count := fail_interrupted_jobs(conn):
            logger.warning("Marked %d interrupted collect job(s) as failed", count)
    finally:
        conn.close()
    yield


app = FastAPI(title="gnuvil", version="0.1.0", lifespan=lifespan)
app.include_router(documents.router)
app.include_router(search.router)
app.include_router(collect.router)


@app.get("/")
def root() -> dict[str, str]:
    """Placeholder landing endpoint until the HTML pages exist (M5)."""
    return {"name": "gnuvil", "docs": "/docs"}


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check used by Docker's HEALTHCHECK."""
    return {"status": "ok"}
