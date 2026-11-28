import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

from fastapi import Depends

from lym_gnuvil.config import Settings, get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    content     TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('manual', 'upload', 'url', 'collect')),
    source_url  TEXT UNIQUE,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Full-text search index over documents.
-- content='documents': the index doesn't keep its own copy of the text; it
--   reads from the documents table (rowid = documents.id). Saves space, but
--   we must tell it about every change ourselves -> the triggers below.
-- tokenize='trigram': index every 3-character chunk ("검색엔진은" ->
--   "검색엔", "색엔진", "엔진은"), so any substring of 3+ characters matches,
--   regardless of Korean particles. Case-insensitive for English.
CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
    title, content,
    content='documents', content_rowid='id',
    tokenize='trigram'
);

-- Triggers: SQL that SQLite runs automatically after each change to
-- documents, keeping the index in sync without any Python code.
CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON documents BEGIN
    INSERT INTO documents_fts (rowid, title, content) VALUES (new.id, new.title, new.content);
END;

CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON documents BEGIN
    INSERT INTO documents_fts (documents_fts, rowid, title, content)
    VALUES ('delete', old.id, old.title, old.content);
END;

CREATE TRIGGER IF NOT EXISTS documents_au AFTER UPDATE ON documents BEGIN
    INSERT INTO documents_fts (documents_fts, rowid, title, content)
    VALUES ('delete', old.id, old.title, old.content);
    INSERT INTO documents_fts (rowid, title, content) VALUES (new.id, new.title, new.content);
END;

-- One row per "collect documents about <keyword>" request.
CREATE TABLE IF NOT EXISTS collect_jobs (
    id          INTEGER PRIMARY KEY,
    keyword     TEXT NOT NULL,
    provider    TEXT NOT NULL,
    max_results INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'done', 'failed')),
    error       TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at TEXT
);

-- Pages a job found, waiting for the user to pick. Kept apart from
-- documents so unpicked pages never show up in search results.
CREATE TABLE IF NOT EXISTS candidates (
    id          INTEGER PRIMARY KEY,
    job_id      INTEGER NOT NULL REFERENCES collect_jobs (id) ON DELETE CASCADE,
    rank        INTEGER NOT NULL,          -- 1 = best match according to the provider
    url         TEXT NOT NULL,
    title       TEXT NOT NULL,
    summary     TEXT NOT NULL,
    content     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted')),
    document_id INTEGER REFERENCES documents (id) ON DELETE SET NULL,
    UNIQUE (job_id, url)
);
CREATE INDEX IF NOT EXISTS candidates_job ON candidates (job_id, rank);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    """Open a connection with the settings every part of the app expects."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False: FastAPI may open the connection in one worker
    # thread and use it in another. Safe here because each request gets its
    # own connection and uses it one step at a time.
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row  # rows behave like dicts: row["title"]
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Path) -> None:
    """Create tables if missing. Called once at app startup."""
    conn = connect(db_path)
    try:
        # WAL lets readers (search) keep working while a writer (collector) writes.
        # It is stored in the DB file, so setting it once is enough.
        conn.execute("PRAGMA journal_mode = WAL")
        had_index = _table_exists(conn, "documents_fts")
        conn.executescript(SCHEMA)
        if not had_index:
            # A DB created before the index existed (M1) already has documents
            # that the triggers never saw. 'rebuild' re-reads them all.
            with conn:
                conn.execute("INSERT INTO documents_fts (documents_fts) VALUES ('rebuild')")
    finally:
        conn.close()


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone()
    return row is not None


def get_db(settings: Annotated[Settings, Depends(get_settings)]) -> Iterator[sqlite3.Connection]:
    """FastAPI dependency: one connection per request, always closed afterwards."""
    conn = connect(settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


DB = Annotated[sqlite3.Connection, Depends(get_db)]
