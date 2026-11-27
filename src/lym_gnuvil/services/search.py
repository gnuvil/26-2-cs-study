"""Full-text search over stored documents.

How a query is handled:

1. Split on whitespace into terms. Every term must appear (AND).
2. Terms of 3+ characters go to the FTS5 trigram index (fast, ranked by BM25).
3. Terms of 1-2 characters can't use a trigram index (a trigram *is* 3
   characters), so they fall back to LIKE '%term%' — a full scan, which is
   fine at prototype scale. Korean has many 2-syllable words ("검색", "모델"),
   and English has short ones ("AI", "DB"), so this path matters.
"""

import html
import re
import sqlite3

from lym_gnuvil.schemas import SearchHit, SearchResult
from lym_gnuvil.text import normalize

TRIGRAM = 3
MAX_TERMS = 10
SNIPPET_LENGTH = 160
TITLE_WEIGHT = 5.0  # a match in the title counts 5x more than one in the body


def split_terms(query: str) -> list[str]:
    """'  검색  Python 검색 ' -> ['검색', 'Python'] (deduplicated, order kept)."""
    terms: list[str] = []
    keys: set[str] = set()
    for term in normalize(query).split():
        key = term.casefold()
        if key not in keys:
            keys.add(key)
            terms.append(term)
    return terms[:MAX_TERMS]


def _fts_phrase(term: str) -> str:
    # Wrapping in double quotes makes FTS5 treat the term as literal text,
    # so input like `AND`, `-x` or `foo*` isn't parsed as search syntax.
    # A double quote inside is escaped by doubling it.
    return '"' + term.replace('"', '""') + '"'


def _like_pattern(term: str) -> str:
    # In LIKE, % and _ are wildcards. Escape them (and the escape char itself)
    # so searching for "100%" means the literal text "100%".
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def search(conn: sqlite3.Connection, query: str, limit: int, offset: int) -> SearchResult:
    terms = split_terms(query)
    empty = SearchResult(query=query, total=0, limit=limit, offset=offset, results=[])
    if not terms:
        return empty

    long_terms = [t for t in terms if len(t) >= TRIGRAM]
    short_terms = [t for t in terms if len(t) < TRIGRAM]

    # Build the SQL from fixed pieces. User input never goes into the SQL
    # string itself — only into `params`, bound to the ? placeholders.
    where: list[str] = []
    where_params: list[str] = []

    if long_terms:
        source = "documents_fts JOIN documents d ON d.id = documents_fts.rowid"
        where.append("documents_fts MATCH ?")
        where_params.append(" AND ".join(_fts_phrase(t) for t in long_terms))
        # bm25(): relevance score; *lower* is better. Args are column weights.
        order_by = f"bm25(documents_fts, {TITLE_WEIGHT}, 1.0), d.id DESC"
        order_params: list[str] = []
    else:
        source = "documents d"
        # No BM25 without the index: rank documents whose title contains
        # more of the terms first, then newest first.
        title_hits = " + ".join("(d.title LIKE ? ESCAPE '\\')" for _ in short_terms)
        order_by = f"({title_hits}) DESC, d.id DESC"
        order_params = [_like_pattern(t) for t in short_terms]

    for term in short_terms:
        where.append("(d.title LIKE ? ESCAPE '\\' OR d.content LIKE ? ESCAPE '\\')")
        pattern = _like_pattern(term)
        where_params += [pattern, pattern]

    where_sql = " AND ".join(where)

    total = conn.execute(f"SELECT COUNT(*) FROM {source} WHERE {where_sql}", where_params).fetchone()[0]
    if total == 0:
        return empty

    rows = conn.execute(
        f"""
        SELECT d.id, d.title, d.content, d.source_type, d.source_url, d.created_at
        FROM {source}
        WHERE {where_sql}
        ORDER BY {order_by}
        LIMIT ? OFFSET ?
        """,
        [*where_params, *order_params, limit, offset],
    ).fetchall()

    results = [
        SearchHit(
            id=row["id"],
            title=row["title"],
            snippet=make_snippet(row["content"], terms),
            source_type=row["source_type"],
            source_url=row["source_url"],
            created_at=row["created_at"],
        )
        for row in rows
    ]
    return SearchResult(query=query, total=total, limit=limit, offset=offset, results=results)


def make_snippet(text: str, terms: list[str], length: int = SNIPPET_LENGTH) -> str:
    """Cut a window of `length` characters around the first match and mark matches.

    Returns HTML. Everything taken from the document is escaped first, so a
    document containing "<script>" shows up as text instead of running.
    Only the <mark> tags we add ourselves are real HTML.
    """
    # Longest first, so "검색엔진" is preferred over "검색" when both match.
    pattern = re.compile(
        "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)),
        re.IGNORECASE,
    )
    first = pattern.search(text)
    start = max(0, first.start() - length // 3) if first else 0
    end = min(len(text), start + length)
    window = " ".join(text[start:end].split())  # collapse newlines/tabs

    parts: list[str] = []
    last = 0
    for match in pattern.finditer(window):
        parts.append(html.escape(window[last : match.start()]))
        parts.append(f"<mark>{html.escape(match.group())}</mark>")
        last = match.end()
    parts.append(html.escape(window[last:]))

    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return prefix + "".join(parts) + suffix
