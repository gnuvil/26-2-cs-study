from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from lym_gnuvil.config import get_settings
from lym_gnuvil.db import init_db
from lym_gnuvil.routers import documents, search


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Runs once when the server starts (before the first request).
    init_db(get_settings().db_path)
    yield


app = FastAPI(title="gnuvil", version="0.1.0", lifespan=lifespan)
app.include_router(documents.router)
app.include_router(search.router)


@app.get("/")
def root() -> dict[str, str]:
    """Placeholder landing endpoint until the HTML pages exist (M5)."""
    return {"name": "gnuvil", "docs": "/docs"}


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check used by Docker's HEALTHCHECK."""
    return {"status": "ok"}
