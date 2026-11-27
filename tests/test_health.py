import sqlite3

from fastapi.testclient import TestClient

from lym_gnuvil.main import app

client = TestClient(app)


def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_sqlite_supports_fts5_trigram():
    """M2 relies on FTS5's trigram tokenizer (SQLite >= 3.34)."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE VIRTUAL TABLE t USING fts5(body, tokenize='trigram')")
    conn.execute("INSERT INTO t VALUES ('검색엔진은 재미있다'), ('Python search')")
    korean = conn.execute("SELECT body FROM t WHERE t MATCH '검색엔진'").fetchall()
    english = conn.execute("SELECT body FROM t WHERE t MATCH 'PYTHON'").fetchall()
    assert korean == [("검색엔진은 재미있다",)]
    assert english == [("Python search",)]
