"""M3: registering documents from uploaded files and from URLs."""

import unicodedata

import pytest
from fastapi.testclient import TestClient

from lym_gnuvil.main import app
from lym_gnuvil.services.fetcher import get_fetcher
from lym_gnuvil.services.uploads import MAX_UPLOAD_BYTES

from .conftest import ADMIN_AUTH
from .fakeweb import ARTICLE_HTML, FakeWeb

# --- file upload ----------------------------------------------------------


def upload(client: TestClient, filename: str, data: bytes, title: str | None = None, auth=ADMIN_AUTH):
    form = {"title": title} if title is not None else {}
    return client.post("/documents/upload", files={"file": (filename, data)}, data=form, auth=auth)


def test_upload_txt_uses_file_name_as_title(client: TestClient):
    response = upload(client, "메모.txt", "업로드한 메모 내용".encode())
    assert response.status_code == 201, response.text
    doc = response.json()
    assert doc["title"] == "메모"
    assert doc["content"] == "업로드한 메모 내용"
    assert doc["source_type"] == "upload"


def test_upload_markdown_uses_first_heading(client: TestClient):
    response = upload(client, "notes.md", "앞부분\n# 마크다운 제목\n본문".encode())
    assert response.json()["title"] == "마크다운 제목"


def test_upload_explicit_title_wins(client: TestClient):
    response = upload(client, "notes.md", "# 파일 제목\n본문".encode(), title="직접 입력한 제목")
    assert response.json()["title"] == "직접 입력한 제목"


@pytest.mark.parametrize(
    "data",
    [
        "윈도우 메모장 파일".encode("cp949"),  # Korean Windows encoding
        "﻿BOM 붙은 파일".encode("utf-8"),  # UTF-8 with BOM
    ],
)
def test_upload_common_encodings(client: TestClient, data: bytes):
    response = upload(client, "a.txt", data)
    assert response.status_code == 201
    assert not response.json()["content"].startswith("﻿")


def test_uploaded_file_is_searchable(client: TestClient):
    upload(client, "a.txt", "업로드된 파일도 검색된다".encode())
    assert client.get("/search", params={"q": "업로드된"}).json()["total"] == 1


def test_upload_nfd_file_name_and_text(client: TestClient):
    nfd = unicodedata.normalize("NFD", "맥북메모")
    response = upload(client, nfd + ".txt", nfd.encode())
    assert response.json()["title"] == "맥북메모"
    assert response.json()["content"] == "맥북메모"


@pytest.mark.parametrize(
    ("filename", "data", "status"),
    [
        ("photo.png", b"\x89PNG", 415),
        ("script.py", b"print(1)", 415),
        ("noext", b"text", 415),
        ("empty.txt", b"", 422),
        ("blank.txt", b"   \n  ", 422),
        ("binary.txt", bytes(range(128, 256)) * 4, 422),
        ("big.txt", b"a" * (MAX_UPLOAD_BYTES + 1), 413),
    ],
)
def test_upload_rejections(client: TestClient, filename: str, data: bytes, status: int):
    assert upload(client, filename, data).status_code == status


def test_upload_requires_admin(client: TestClient):
    assert upload(client, "a.txt", b"hello", auth=None).status_code == 401


# --- from URL -------------------------------------------------------------


@pytest.fixture
def web(client: TestClient) -> FakeWeb:
    fake = FakeWeb()
    app.dependency_overrides[get_fetcher] = fake.fetcher
    return fake


def from_url(client: TestClient, url: str, title: str | None = None, auth=ADMIN_AUTH):
    body = {"url": url} | ({"title": title} if title else {})
    return client.post("/documents/from-url", json=body, auth=auth)


def test_register_url_keeps_only_main_text(client: TestClient, web: FakeWeb):
    web.html("https://blog.example.com/post", ARTICLE_HTML)
    response = from_url(client, "https://blog.example.com/post")
    assert response.status_code == 201, response.text
    doc = response.json()
    assert doc["title"] == "검색엔진 만들기 기록"
    assert "trigram 색인은" in doc["content"]
    assert "메뉴항목" not in doc["content"]  # navigation dropped
    assert "푸터광고문구" not in doc["content"]  # footer dropped
    assert doc["source_type"] == "url"
    assert doc["source_url"] == "https://blog.example.com/post"
    assert client.get("/search", params={"q": "trigram"}).json()["total"] == 1


def test_register_euc_kr_page(client: TestClient, web: FakeWeb):
    web.html("https://old.example.com/page", ARTICLE_HTML, encoding="euc-kr")
    response = from_url(client, "https://old.example.com/page")
    assert response.status_code == 201
    assert "세 번째 문단입니다" in response.json()["content"]


def test_register_url_with_custom_title(client: TestClient, web: FakeWeb):
    web.html("https://blog.example.com/post", ARTICLE_HTML)
    assert from_url(client, "https://blog.example.com/post", title="내 제목").json()["title"] == "내 제목"


def test_same_url_twice_is_conflict(client: TestClient, web: FakeWeb):
    web.html("https://blog.example.com/post", ARTICLE_HTML)
    assert from_url(client, "https://blog.example.com/post").status_code == 201
    requests_before = len(web.requested)
    response = from_url(client, "https://blog.example.com/post#comments")  # same page
    assert response.status_code == 409
    assert len(web.requested) == requests_before  # refused without fetching again


def test_redirect_to_saved_page_is_conflict(client: TestClient, web: FakeWeb):
    web.html("https://blog.example.com/post", ARTICLE_HTML)
    web.redirect("https://blog.example.com/p/1", "https://blog.example.com/post")
    from_url(client, "https://blog.example.com/post")
    assert from_url(client, "https://blog.example.com/p/1").status_code == 409


@pytest.mark.parametrize(
    ("url", "status"),
    [
        ("http://127.0.0.1/admin", 400),  # SSRF
        ("http://192.168.0.1/", 400),
        ("not a url", 422),  # fails validation before anything runs
        ("https://blog.example.com/missing", 502),  # site answered 404
    ],
)
def test_register_url_errors(client: TestClient, web: FakeWeb, url: str, status: int):
    assert from_url(client, url).status_code == status


def test_page_without_text_is_rejected(client: TestClient, web: FakeWeb):
    web.html("https://blog.example.com/empty", "<html><body><nav>메뉴</nav></body></html>")
    assert from_url(client, "https://blog.example.com/empty").status_code == 422


def test_robots_disallowed_page_is_refused(client: TestClient, web: FakeWeb):
    web.robots("https://blog.example.com", "User-agent: *\nDisallow: /\n")
    web.html("https://blog.example.com/post", ARTICLE_HTML)
    assert from_url(client, "https://blog.example.com/post").status_code == 403


def test_register_url_requires_admin(client: TestClient, web: FakeWeb):
    web.html("https://blog.example.com/post", ARTICLE_HTML)
    assert from_url(client, "https://blog.example.com/post", auth=None).status_code == 401
    assert web.requested == []  # nothing fetched for an unauthenticated caller
