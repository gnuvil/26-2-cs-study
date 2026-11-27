from fastapi import FastAPI

app = FastAPI(title="gnuvil", version="0.1.0")


@app.get("/")
def root() -> dict[str, str]:
    """Placeholder landing endpoint until the HTML pages exist (M5)."""
    return {"name": "gnuvil", "docs": "/docs"}


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check used by Docker's HEALTHCHECK."""
    return {"status": "ok"}
