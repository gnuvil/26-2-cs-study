from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lym_gnuvil.config import Settings, get_settings
from lym_gnuvil.db import connect, init_db
from lym_gnuvil.main import app
from lym_gnuvil.services import documents as service

from .conftest import ADMIN_AUTH


def create(client: TestClient, title: str = "제목", content: str = "본문") -> dict:
    response = client.post("/documents", json={"title": title, "content": content}, auth=ADMIN_AUTH)
    assert response.status_code == 201, response.text
    return response.json()


# --- create / read --------------------------------------------------------


def test_create_then_get(client: TestClient):
    created = create(client, "검색엔진 만들기", "FastAPI와 SQLite로 만든다.")
    assert created["id"] > 0
    assert created["source_type"] == "manual"
    assert created["source_url"] is None

    response = client.get(f"/documents/{created['id']}")
    assert response.status_code == 200
    assert response.json() == created


def test_get_missing_document_returns_404(client: TestClient):
    assert client.get("/documents/999").status_code == 404


def test_title_and_content_are_stripped(client: TestClient):
    created = create(client, "  제목  ", "\n본문\n")
    assert created["title"] == "제목"
    assert created["content"] == "본문"


@pytest.mark.parametrize(
    "body",
    [
        {"title": "", "content": "본문"},
        {"title": "   ", "content": "본문"},
        {"title": "제목", "content": ""},
        {"title": "x" * 201, "content": "본문"},
        {"content": "본문"},
    ],
)
def test_invalid_body_is_rejected(client: TestClient, body: dict):
    assert client.post("/documents", json=body, auth=ADMIN_AUTH).status_code == 422


# --- list -----------------------------------------------------------------


def test_list_is_newest_first_with_pagination(client: TestClient):
    ids = [create(client, f"문서 {i}")["id"] for i in range(3)]

    page = client.get("/documents", params={"limit": 2}).json()
    assert page["total"] == 3
    assert [item["id"] for item in page["items"]] == [ids[2], ids[1]]

    page = client.get("/documents", params={"limit": 2, "offset": 2}).json()
    assert [item["id"] for item in page["items"]] == [ids[0]]


def test_list_shows_preview_not_full_content(client: TestClient):
    create(client, content="가" * 500)
    item = client.get("/documents").json()["items"][0]
    assert "content" not in item
    assert item["preview"] == "가" * 200


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"offset": -1}])
def test_list_rejects_bad_pagination(client: TestClient, params: dict):
    assert client.get("/documents", params=params).status_code == 422


# --- delete ---------------------------------------------------------------


def test_delete(client: TestClient):
    doc_id = create(client)["id"]
    assert client.delete(f"/documents/{doc_id}", auth=ADMIN_AUTH).status_code == 204
    assert client.get(f"/documents/{doc_id}").status_code == 404
    assert client.delete(f"/documents/{doc_id}", auth=ADMIN_AUTH).status_code == 404


# --- admin protection -----------------------------------------------------


@pytest.mark.parametrize("auth", [None, ("admin", "wrong"), ("someone", "test-password")])
def test_writes_require_admin_password(client: TestClient, auth):
    response = client.post("/documents", json={"title": "t", "content": "c"}, auth=auth)
    assert response.status_code == 401

    doc_id = create(client)["id"]
    assert client.delete(f"/documents/{doc_id}", auth=auth).status_code == 401


def test_reads_are_public(client: TestClient):
    doc_id = create(client)["id"]
    assert client.get("/documents").status_code == 200
    assert client.get(f"/documents/{doc_id}").status_code == 200


@pytest.mark.parametrize("password", [None, "", "   "])
def test_writes_refused_when_password_not_configured(client: TestClient, db_path: Path, password):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, db_path=db_path, admin_password=password
    )
    for auth in [ADMIN_AUTH, ("admin", ""), ("admin", "   ")]:
        response = client.post("/documents", json={"title": "t", "content": "c"}, auth=auth)
        assert response.status_code == 503


# --- service level (no HTTP) ----------------------------------------------


def test_duplicate_source_url_is_rejected(tmp_path: Path):
    path = tmp_path / "svc.db"
    init_db(path)
    conn = connect(path)
    try:
        service.create_document(conn, "a", "b", source_type="url", source_url="https://example.com")
        with pytest.raises(service.DuplicateSourceURLError):
            service.create_document(conn, "c", "d", source_type="url", source_url="https://example.com")
        # Documents without a URL never collide (NULLs are not equal in UNIQUE).
        service.create_document(conn, "e", "f")
        service.create_document(conn, "g", "h")
    finally:
        conn.close()


def test_data_survives_reconnect(tmp_path: Path):
    """The point of a database: data is still there after the connection closes."""
    path = tmp_path / "persist.db"
    init_db(path)
    conn = connect(path)
    doc = service.create_document(conn, "남는다", "정말로")
    conn.close()

    init_db(path)  # running startup again must not wipe anything
    conn = connect(path)
    assert service.get_document(conn, doc.id) == doc
    conn.close()
