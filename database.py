import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "search.db"

def get_connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def initialize_database():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT UNIQUE,
                title TEXT NOT NULL,
                content TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS inverted_index (
                term TEXT NOT NULL,
                document_id INTEGER NOT NULL,
                frequency INTEGER NOT NULL,
                PRIMARY KEY (term, document_id),
                FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_inverted_term ON inverted_index(term)")

def save_document(url: str, title: str, content: str) -> int:
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO documents(url, title, content)
            VALUES (?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                title = excluded.title,
                content = excluded.content
        """, (url, title, content))
        row = conn.execute("SELECT id FROM documents WHERE url = ?", (url,)).fetchone()
        return int(row["id"])

def get_document(document_id: int):
    with get_connection() as conn:
        return conn.execute(
            "SELECT id, url, title, content FROM documents WHERE id = ?",
            (document_id,)
        ).fetchone()

def get_all_documents():
    with get_connection() as conn:
        return conn.execute(
            "SELECT id, url, title, content FROM documents ORDER BY id"
        ).fetchall()

def replace_document_index(document_id: int, frequencies: dict[str, int]):
    with get_connection() as conn:
        conn.execute("DELETE FROM inverted_index WHERE document_id = ?", (document_id,))
        conn.executemany(
            "INSERT INTO inverted_index(term, document_id, frequency) VALUES (?, ?, ?)",
            [(term, document_id, count) for term, count in frequencies.items()]
        )

def get_postings(term: str):
    with get_connection() as conn:
        return conn.execute("""
            SELECT i.document_id, i.frequency, d.url, d.title, d.content
            FROM inverted_index AS i
            JOIN documents AS d ON d.id = i.document_id
            WHERE i.term = ?
        """, (term,)).fetchall()

def count_documents() -> int:
    with get_connection() as conn:
        row = conn.execute("SELECT COUNT(*) AS total FROM documents").fetchone()
        return int(row["total"])
