"""Shared test fixtures. pytest loads this file automatically."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lym_gnuvil.config import get_settings
from lym_gnuvil.main import app

ADMIN_PASSWORD = "test-password"
ADMIN_AUTH = ("admin", ADMIN_PASSWORD)


@pytest.fixture
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Point the app at a fresh, empty database file for each test."""
    path = tmp_path / "test.db"
    monkeypatch.setenv("GNUVIL_DB_PATH", str(path))
    monkeypatch.setenv("GNUVIL_ADMIN_PASSWORD", ADMIN_PASSWORD)
    get_settings.cache_clear()  # make get_settings() re-read the env vars above
    yield path
    get_settings.cache_clear()
    app.dependency_overrides.clear()


@pytest.fixture
def client(db_path: Path) -> Iterator[TestClient]:
    # `with` runs the app's startup (lifespan), which creates the tables.
    with TestClient(app) as test_client:
        yield test_client
