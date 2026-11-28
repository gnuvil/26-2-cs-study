import sqlite3
import unicodedata
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lym_gnuvil.db import connect, init_db
from lym_gnuvil.services.search import make_snippet, search, split_terms

from .conftest import ADMIN_AUTH

# A small mixed Korean/English corpus, like the M2 completion criteria in PLAN.md.
CORPUS = [
    ("검색엔진 만들기", "FastAPI와 SQLite로 검색엔진을 만든다. 검색엔진은 재미있다."),
    ("Python 입문", "python은 배우기 쉬운 언어이다. 파이썬으로 웹 서버를 만든다."),
    ("AI 모델 이야기", "요즘 AI 모델은 검색에도 쓰인다."),
    ("데이터베이스", "SQLite는 파일 하나로 동작하는 DB이다."),
    ("요리 레시피", "김치찌개 끓이는 법. 검색과는 상관없는 글."),
]


def add(client: TestClient, title: str, content: str) -> int:
    response = client.post("/documents", json={"title": title, "content": content}, auth=ADMIN_AUTH)
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture
def corpus(client: TestClient) -> dict[str, int]:
    return {title: add(client, title, content) for title, content in CORPUS}


def titles(client: TestClient, q: str) -> list[str]:
    response = client.get("/search", params={"q": q})
    assert response.status_code == 200, response.text
    return [hit["title"] for hit in response.json()["results"]]


# --- the M2 completion criteria ------------------------------------------


def test_korean_word_with_particle_attached(client, corpus):
    # The document says "검색엔진은" / "검색엔진을"; the query has no particle.
    assert titles(client, "검색엔진") == ["검색엔진 만들기"]


def test_two_character_korean_word(client, corpus):
    # "검색" is too short for the trigram index -> LIKE fallback.
    found = titles(client, "검색")
    assert set(found) == {"검색엔진 만들기", "AI 모델 이야기", "요리 레시피"}
    assert found[0] == "검색엔진 만들기"  # title match ranks first


def test_two_character_english_word_any_case(client, corpus):
    assert titles(client, "AI") == ["AI 모델 이야기"]
    assert titles(client, "ai") == ["AI 모델 이야기"]


def test_english_word_is_case_insensitive(client, corpus):
    assert titles(client, "python") == ["Python 입문"]
    assert titles(client, "PYTHON") == ["Python 입문"]


# --- query behaviour ------------------------------------------------------


def test_all_terms_must_match(client, corpus):
    assert titles(client, "검색 SQLite") == ["검색엔진 만들기"]  # short + long term
    assert titles(client, "검색 모델") == ["AI 모델 이야기"]  # two short terms
    assert titles(client, "검색엔진 김치찌개") == []  # long + long, no doc has both


def test_title_match_ranks_above_body_match(client: TestClient):
    add(client, "그냥 글", "본문에만 trigram 이라는 단어가 있다")
    add(client, "trigram 설명", "제목에 단어가 있다")
    assert titles(client, "trigram") == ["trigram 설명", "그냥 글"]


def test_no_results(client, corpus):
    body = client.get("/search", params={"q": "존재하지않는단어"}).json()
    assert body["total"] == 0
    assert body["results"] == []


def test_pagination(client: TestClient):
    for i in range(5):
        add(client, f"페이지 {i}", "공통단어 포함")
    page = client.get("/search", params={"q": "공통단어", "limit": 2, "offset": 4}).json()
    assert page["total"] == 5
    assert len(page["results"]) == 1


@pytest.mark.parametrize("q", ["", "   "])
def test_blank_query_is_rejected(client: TestClient, q: str):
    assert client.get("/search", params={"q": q}).status_code == 422


def test_search_is_public(client, corpus):
    assert client.get("/search", params={"q": "검색"}).status_code == 200  # no auth


# --- index stays in sync (triggers) ----------------------------------------


def test_deleted_document_disappears_from_search(client, corpus):
    client.delete(f"/documents/{corpus['검색엔진 만들기']}", auth=ADMIN_AUTH)
    assert titles(client, "검색엔진") == []


def test_existing_m1_database_gets_indexed(tmp_path: Path):
    """A DB made before the FTS index existed must be searchable after startup."""
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(
        """
        CREATE TABLE documents (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, content TEXT NOT NULL,
            source_type TEXT NOT NULL, source_url TEXT UNIQUE,
            created_at TEXT NOT NULL DEFAULT (datetime('now')));
        INSERT INTO documents (title, content, source_type) VALUES ('옛날 문서', '마이그레이션 테스트', 'manual');
        """
    )
    old.commit()
    old.close()

    init_db(path)
    conn = connect(path)
    assert [h.title for h in search(conn, "마이그레이션", 10, 0).results] == ["옛날 문서"]
    conn.close()


# --- tricky input must not break or over-match -----------------------------


@pytest.mark.parametrize("q", ['"', '"검색엔진', "AND", "OR NOT", "검색*", "-검색엔진", "NEAR(a b)", "a:b"])
def test_fts_syntax_characters_are_literal(client, corpus, q):
    response = client.get("/search", params={"q": q})
    assert response.status_code == 200  # not a 500 from an FTS syntax error


@pytest.mark.parametrize("q", ["%", "_", "%%%", "___"])
def test_like_wildcards_are_literal(client, corpus, q):
    assert titles(client, q) == []  # would match everything if not escaped


def test_wildcard_characters_can_be_searched_for(client: TestClient):
    add(client, "할인", "오늘만 50% 할인")
    assert titles(client, "50%") == ["할인"]


def test_nfd_text_matches_nfc_query(client: TestClient):
    # Text as it often arrives from macOS: Hangul split into jamo.
    add(client, "맥에서 온 글", unicodedata.normalize("NFD", "한글 정규화 테스트"))
    assert titles(client, "정규화") == ["맥에서 온 글"]
    assert titles(client, unicodedata.normalize("NFD", "정규화")) == ["맥에서 온 글"]


# --- snippets -------------------------------------------------------------


def test_snippet_highlights_matches(client, corpus):
    hit = client.get("/search", params={"q": "검색엔진"}).json()["results"][0]
    assert "<mark>검색엔진</mark>" in hit["snippet"]


def test_snippet_escapes_html_from_documents(client: TestClient):
    add(client, "위험한 글", "<script>alert('xss')</script> 검색엔진 테스트")
    snippet = client.get("/search", params={"q": "검색엔진"}).json()["results"][0]["snippet"]
    assert "<script>" not in snippet
    assert "&lt;script&gt;" in snippet
    assert "<mark>검색엔진</mark>" in snippet


def test_snippet_is_cut_around_first_match():
    text = "가" * 500 + " 목표단어 " + "나" * 500
    snippet = make_snippet(text, ["목표단어"])
    assert snippet.startswith("…") and snippet.endswith("…")
    assert "<mark>목표단어</mark>" in snippet
    assert len(snippet) < 250


def test_snippet_prefers_longest_term():
    assert make_snippet("검색엔진", ["검색", "검색엔진"]) == "<mark>검색엔진</mark>"


def test_split_terms_dedupes_and_limits():
    assert split_terms("  검색  Python 검색 python ") == ["검색", "Python"]
    assert len(split_terms(" ".join(f"w{i}" for i in range(30)))) == 10
