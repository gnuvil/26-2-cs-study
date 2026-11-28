"""M5: web pages, the public-content policy, CSRF protection."""

from contextlib import nullcontext
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lym_gnuvil.db import connect
from lym_gnuvil.main import app
from lym_gnuvil.routers.collect import get_collector
from lym_gnuvil.routers.pages import _kst
from lym_gnuvil.services import collector as collector_service
from lym_gnuvil.services import documents as document_service
from lym_gnuvil.services.fetcher import get_fetcher
from lym_gnuvil.services.providers import wikipedia
from lym_gnuvil.services.registration import rewrite_url

from .conftest import ADMIN_AUTH
from .fakeweb import ARTICLE_HTML, FakeWeb
from .fakewiki import API_URL, QUANTUM_ARTICLES, FakeWikipedia

HTMX = {"HX-Request": "true"}


def add_doc(db_path: Path, title: str, content: str, source_type="manual", source_url=None) -> int:
    conn = connect(db_path)
    try:
        return document_service.create_document(conn, title, content, source_type, source_url).id
    finally:
        conn.close()


@pytest.fixture
def web(client: TestClient) -> FakeWeb:
    fake = FakeWeb()
    app.dependency_overrides[get_fetcher] = fake.fetcher
    return fake


# --- public search page ---------------------------------------------------


def test_home_shows_document_count(client: TestClient, db_path: Path):
    add_doc(db_path, "하나", "내용")
    page = client.get("/")
    assert page.status_code == 200
    assert "저장된 문서 1개" in page.text
    assert '<script src="/static/htmx.min.js"' in page.text


def test_search_without_javascript(client: TestClient, db_path: Path):
    add_doc(db_path, "검색엔진 만들기", "검색엔진은 재미있다")
    page = client.get("/", params={"q": "검색엔진"})
    assert "1건" in page.text
    assert "<mark>검색엔진</mark>" in page.text
    assert 'value="검색엔진"' in page.text  # the box keeps the query


def test_search_fragment_for_htmx(client: TestClient, db_path: Path):
    add_doc(db_path, "검색엔진 만들기", "검색엔진은 재미있다")
    response = client.get("/ui/search", params={"q": "검색엔진"}, headers=HTMX)
    assert "<html" not in response.text  # only the piece, not a whole page
    assert "<mark>검색엔진</mark>" in response.text
    assert response.headers["HX-Push-Url"] == "/?q=%EA%B2%80%EC%83%89%EC%97%94%EC%A7%84"


def test_more_button_pages_through_results(client: TestClient, db_path: Path):
    for i in range(12):
        add_doc(db_path, f"문서 {i}", "공통단어")
    first = client.get("/ui/search", params={"q": "공통단어"}).text
    assert first.count('class="hit"') == 10
    assert "offset=10" in first  # the "더 보기" button
    rest = client.get("/ui/search", params={"q": "공통단어", "offset": 10}).text
    assert rest.count('class="hit"') == 2
    assert "더 보기" not in rest
    assert "건</p>" not in rest  # no second "N건" header


def test_document_text_is_escaped_in_pages(client: TestClient, db_path: Path):
    doc_id = add_doc(db_path, "<script>alert(1)</script>", "<img src=x onerror=alert(2)> 공격문자열")
    for html in [
        client.get("/", params={"q": "공격문자열"}).text,
        client.get(f"/doc/{doc_id}").text,
        client.get("/admin/", auth=ADMIN_AUTH).text,
    ]:
        assert "<script>alert(1)" not in html
        assert "<img src=x" not in html


def test_unknown_document_page_is_404(client: TestClient):
    assert client.get("/doc/999").status_code == 404


def test_dates_are_shown_in_korea_time():
    assert _kst("2026-11-27 17:00:45") == "2026-11-28 02:00"


# --- public content policy ------------------------------------------------

LONG = "다른 사람이 쓴 블로그 글입니다. " * 50


def test_others_writing_is_excerpted_for_the_public(client: TestClient, db_path: Path):
    doc_id = add_doc(db_path, "남의 글", LONG, "url", "https://blog.example.com/post")
    public = client.get(f"/documents/{doc_id}").json()
    assert public["content_truncated"] is True
    assert len(public["content"]) <= document_service.EXCERPT_LENGTH + 1

    page = client.get(f"/doc/{doc_id}").text
    assert "앞부분만 보여 줍니다" in page
    assert "https://blog.example.com/post" in page

    as_admin = client.get(f"/documents/{doc_id}", auth=ADMIN_AUTH).json()
    assert as_admin["content_truncated"] is False
    assert as_admin["content"] == LONG
    assert "앞부분만" not in client.get(f"/admin/doc/{doc_id}", auth=ADMIN_AUTH).text


@pytest.mark.parametrize(
    ("source_type", "source_url"),
    [("manual", None), ("upload", None), ("collect", "https://ko.wikipedia.org/wiki/X")],
)
def test_own_and_wikipedia_writing_is_shown_in_full(client: TestClient, db_path: Path, source_type, source_url):
    doc_id = add_doc(db_path, "전문 공개", LONG, source_type, source_url)
    assert client.get(f"/documents/{doc_id}").json()["content_truncated"] is False
    assert "앞부분만" not in client.get(f"/doc/{doc_id}").text


def test_wikipedia_page_shows_license(client: TestClient, db_path: Path):
    doc_id = add_doc(db_path, "양자 컴퓨터", "내용", "collect", "https://ko.wikipedia.org/wiki/X")
    assert "CC BY-SA 4.0</a> 라이선스를 따릅니다" in client.get(f"/doc/{doc_id}").text


def test_wrong_password_just_means_public_view(client: TestClient, db_path: Path):
    doc_id = add_doc(db_path, "남의 글", LONG, "url", "https://blog.example.com/post")
    response = client.get(f"/documents/{doc_id}", auth=("admin", "wrong"))
    assert response.status_code == 200  # not a 401: the page is public
    assert response.json()["content_truncated"] is True


# --- admin pages ----------------------------------------------------------


@pytest.mark.parametrize("path", ["/admin/", "/admin/add", "/admin/collect", "/admin/doc/1"])
def test_admin_pages_ask_for_password(client: TestClient, path: str):
    response = client.get(path)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"].startswith("Basic")  # browser shows its login box


def test_admin_document_list_and_delete(client: TestClient, db_path: Path):
    doc_id = add_doc(db_path, "지울 문서", "내용")
    listing = client.get("/admin/", auth=ADMIN_AUTH).text
    assert "문서 1개" in listing and "지울 문서" in listing

    response = client.delete(f"/admin/ui/documents/{doc_id}", auth=ADMIN_AUTH, headers=HTMX)
    assert response.status_code == 200 and response.text == ""
    assert client.get(f"/documents/{doc_id}").status_code == 404


def test_add_by_typing(client: TestClient):
    response = client.post("/admin/ui/documents", data={"title": "폼 제목", "content": "폼 본문"}, auth=ADMIN_AUTH)
    assert response.status_code == 200
    assert "저장했습니다" in response.text and "폼 제목" in response.text


def test_add_by_typing_validation(client: TestClient):
    response = client.post("/admin/ui/documents", data={"title": " ", "content": "본문"}, auth=ADMIN_AUTH)
    assert response.status_code == 422
    assert "제목과 본문을 입력하세요" in response.text


def test_add_by_upload(client: TestClient):
    response = client.post(
        "/admin/ui/upload", files={"file": ("메모.txt", "메모 내용".encode())}, data={"title": ""}, auth=ADMIN_AUTH
    )
    assert response.status_code == 200 and "「메모」" in response.text


def test_upload_error_is_shown_in_korean(client: TestClient):
    response = client.post("/admin/ui/upload", files={"file": ("사진.png", b"\x89PNG")}, auth=ADMIN_AUTH)
    assert response.status_code == 415
    assert "파일만 올릴 수 있습니다" in response.text


def test_add_by_url(client: TestClient, web: FakeWeb):
    web.html("https://blog.example.com/post", ARTICLE_HTML)
    response = client.post("/admin/ui/from-url", data={"url": "https://blog.example.com/post"}, auth=ADMIN_AUTH)
    assert response.status_code == 200
    assert "검색엔진 만들기 기록" in response.text


def test_add_by_url_errors(client: TestClient, web: FakeWeb):
    bad = client.post("/admin/ui/from-url", data={"url": "주소 아님"}, auth=ADMIN_AUTH)
    assert bad.status_code == 422 and "올바른 주소" in bad.text

    blocked = client.post("/admin/ui/from-url", data={"url": "http://127.0.0.1/"}, auth=ADMIN_AUTH)
    assert blocked.status_code == 400 and "내부망" in blocked.text

    refused = client.post("/admin/ui/from-url", data={"url": "https://blog.example.com/nope"}, auth=ADMIN_AUTH)
    assert "페이지가 없습니다" in refused.text  # 404 explained in words


def test_duplicate_url_links_to_existing_document(client: TestClient, web: FakeWeb):
    web.html("https://blog.example.com/post", ARTICLE_HTML)
    client.post("/admin/ui/from-url", data={"url": "https://blog.example.com/post"}, auth=ADMIN_AUTH)
    again = client.post("/admin/ui/from-url", data={"url": "https://blog.example.com/post"}, auth=ADMIN_AUTH)
    assert again.status_code == 409
    assert "이미 저장된 주소입니다" in again.text
    assert 'href="/admin/doc/' in again.text


# --- Naver Blog -----------------------------------------------------------


def test_naver_blog_is_read_through_mobile_page(client: TestClient, web: FakeWeb):
    web.html("https://m.blog.naver.com/someone/223000000000", ARTICLE_HTML)
    response = client.post(
        "/documents/from-url", json={"url": "https://blog.naver.com/someone/223000000000"}, auth=ADMIN_AUTH
    )
    assert response.status_code == 201, response.text
    assert response.json()["source_url"] == "https://m.blog.naver.com/someone/223000000000"
    assert not any(u.startswith("https://blog.naver.com/someone") for u in web.requested)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://blog.naver.com/a/1", "https://m.blog.naver.com/a/1"),
        ("https://blog.naver.com/PostView.naver?blogId=a&logNo=1", "https://m.blog.naver.com/PostView.naver?blogId=a&logNo=1"),
        ("https://m.blog.naver.com/a/1", "https://m.blog.naver.com/a/1"),
        ("https://example.com/blog.naver.com", "https://example.com/blog.naver.com"),
    ],
)
def test_rewrite_url(url: str, expected: str):
    assert rewrite_url(url) == expected


# --- collecting through the page ------------------------------------------


@pytest.fixture
def wiki(client: TestClient, db_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeWikipedia:
    monkeypatch.setattr(wikipedia, "REQUEST_INTERVAL", 0)
    monkeypatch.setattr(wikipedia, "UNIDENTIFIED_INTERVAL", 0)
    fake_wiki = FakeWikipedia(list(QUANTUM_ARTICLES))
    fake_web = FakeWeb()
    fake_web.api(API_URL, fake_wiki)
    # accept() fetches full text with the request's fetcher -> same fake web
    app.dependency_overrides[get_fetcher] = fake_web.fetcher
    app.dependency_overrides[get_collector] = lambda: collector_service.Collector(
        db_path, lambda: nullcontext(fake_web.fetcher())
    )
    return fake_wiki


def test_collect_through_the_page(client: TestClient, wiki: FakeWikipedia):
    started = client.post("/admin/ui/collect", data={"keyword": "양자", "max_results": "5"}, auth=ADMIN_AUTH)
    assert started.status_code == 200
    assert 'hx-trigger="every 1s"' in started.text  # still running when the response was made
    job_id = int(started.headers["HX-Push-Url"].split("=")[-1])

    done = client.get(f"/admin/ui/collect/{job_id}", auth=ADMIN_AUTH).text
    assert "hx-trigger" not in done  # finished: polling stops
    assert "양자 컴퓨터" in done and 'name="candidate_ids"' in done

    conn_ids = [int(part.split('"')[0]) for part in done.split('name="candidate_ids" value="')[1:]]
    accepted = client.post(
        f"/admin/ui/collect/{job_id}/accept", data={"candidate_ids": conn_ids[:2]}, auth=ADMIN_AUTH
    ).text
    assert "2개 문서를 저장했습니다" in accepted
    assert accepted.count("저장됨") == 2


def test_accept_with_nothing_picked(client: TestClient, wiki: FakeWikipedia):
    started = client.post("/admin/ui/collect", data={"keyword": "양자"}, auth=ADMIN_AUTH)
    job_id = int(started.headers["HX-Push-Url"].split("=")[-1])
    response = client.post(f"/admin/ui/collect/{job_id}/accept", data={}, auth=ADMIN_AUTH)
    assert "하나 이상 고르세요" in response.text


def test_collect_page_lists_recent_jobs(client: TestClient, wiki: FakeWikipedia):
    client.post("/admin/ui/collect", data={"keyword": "양자"}, auth=ADMIN_AUTH)
    page = client.get("/admin/collect", auth=ADMIN_AUTH).text
    assert "최근 수집" in page and "‘양자’" in page


def test_collect_form_validation(client: TestClient, wiki: FakeWikipedia):
    response = client.post("/admin/ui/collect", data={"keyword": "  "}, auth=ADMIN_AUTH)
    assert response.status_code == 422 and "키워드를 입력하세요" in response.text


# --- CSRF -----------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},  # a sibling subdomain is still another site
        {"Origin": "https://evil.example"},
        {"Origin": "null"},  # sandboxed iframes, data: URLs
    ],
)
def test_cross_site_writes_are_refused(client: TestClient, db_path: Path, headers: dict):
    doc_id = add_doc(db_path, "남아야 할 문서", "내용")
    # Even with the right password (the browser would attach it automatically).
    assert client.delete(f"/admin/ui/documents/{doc_id}", auth=ADMIN_AUTH, headers=headers).status_code == 403
    response = client.post("/documents", json={"title": "t", "content": "c"}, auth=ADMIN_AUTH, headers=headers)
    assert response.status_code == 403
    assert "CSRF" in response.json()["detail"]
    assert client.get(f"/documents/{doc_id}").status_code == 200  # untouched


@pytest.mark.parametrize(
    "headers",
    [
        {},  # not a browser (curl, scripts)
        {"Sec-Fetch-Site": "same-origin"},  # our own page
        {"Sec-Fetch-Site": "none"},  # typed by the user
        {"Origin": "http://testserver"},  # older browser, our own page
    ],
)
def test_same_site_writes_are_allowed(client: TestClient, headers: dict):
    response = client.post("/documents", json={"title": "t", "content": "c"}, auth=ADMIN_AUTH, headers=headers)
    assert response.status_code == 201


def test_cross_site_reads_are_allowed(client: TestClient):
    # Links from other sites to our pages must keep working.
    assert client.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200
