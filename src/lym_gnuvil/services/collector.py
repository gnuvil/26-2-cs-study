"""Keyword collection: job -> background search -> candidates -> user picks.

    POST /collect          create_job()        status = running
      (background)         Collector.run()     candidates saved, status = done/failed
    GET  /collect/{id}     get_job_detail()    user reviews summaries
    POST /collect/{id}/accept  accept()        picked candidates become documents
"""

import logging
import sqlite3
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

from lym_gnuvil.db import connect
from lym_gnuvil.schemas import (
    AcceptedItem,
    AcceptResult,
    Candidate,
    CollectJob,
    CollectJobDetail,
    ProviderName,
    SkippedItem,
)
from lym_gnuvil.services import documents
from lym_gnuvil.services.fetcher import Fetcher, FetchError, RateLimitedError
from lym_gnuvil.services.providers import make_provider

logger = logging.getLogger(__name__)

FetcherFactory = Callable[[], AbstractContextManager[Fetcher]]

INTERRUPTED = "수집 중에 서버가 재시작되어 중단되었습니다."
UNEXPECTED = "수집 중 예상하지 못한 오류가 발생했습니다."


class JobAlreadyRunningError(Exception):
    def __init__(self, job_id: int):
        super().__init__(f"{job_id}번 수집 작업이 아직 진행 중입니다. 끝난 뒤에 다시 시도하세요.")
        self.job_id = job_id


class JobNotReadyError(Exception):
    """Candidates can only be accepted from a finished ('done') job."""


# --- jobs -----------------------------------------------------------------

_JOB_COLUMNS = """
    j.id, j.keyword, j.provider, j.max_results, j.status, j.error, j.created_at, j.finished_at,
    (SELECT COUNT(*) FROM candidates c WHERE c.job_id = j.id) AS candidate_count
"""


def create_job(conn: sqlite3.Connection, keyword: str, provider: ProviderName, max_results: int) -> CollectJob:
    """Create a job, unless another one is still running (one at a time is
    plenty for one admin, and keeps us gentle with the source sites)."""
    # BEGIN IMMEDIATE takes the write lock *before* the check, so two requests
    # arriving at the same moment can't both see "nothing running".
    conn.execute("BEGIN IMMEDIATE")
    try:
        running = conn.execute("SELECT id FROM collect_jobs WHERE status = 'running'").fetchone()
        if running:
            raise JobAlreadyRunningError(running["id"])
        cursor = conn.execute(
            "INSERT INTO collect_jobs (keyword, provider, max_results) VALUES (?, ?, ?)",
            (keyword, provider, max_results),
        )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    job = get_job(conn, cursor.lastrowid)
    assert job is not None
    return job


def get_job(conn: sqlite3.Connection, job_id: int) -> CollectJob | None:
    row = conn.execute(f"SELECT {_JOB_COLUMNS} FROM collect_jobs j WHERE j.id = ?", (job_id,)).fetchone()
    return CollectJob(**row) if row else None


def list_jobs(conn: sqlite3.Connection, limit: int = 20) -> list[CollectJob]:
    rows = conn.execute(f"SELECT {_JOB_COLUMNS} FROM collect_jobs j ORDER BY j.id DESC LIMIT ?", (limit,))
    return [CollectJob(**row) for row in rows]


def get_job_detail(conn: sqlite3.Connection, job_id: int) -> CollectJobDetail | None:
    job = get_job(conn, job_id)
    if job is None:
        return None
    rows = conn.execute(
        """
        SELECT c.id, c.rank, c.url, c.title, c.summary, c.status,
               COALESCE(c.document_id, d.id) AS saved_document_id
        FROM candidates c
        LEFT JOIN documents d ON d.source_url = c.url   -- "is this page already saved?"
        WHERE c.job_id = ?
        ORDER BY c.rank
        """,
        (job_id,),
    )
    return CollectJobDetail(**job.model_dump(), candidates=[Candidate(**row) for row in rows])


def fail_interrupted_jobs(conn: sqlite3.Connection) -> int:
    """At startup: a job still 'running' was cut off by a restart and will never finish."""
    with conn:
        cursor = conn.execute(
            "UPDATE collect_jobs SET status = 'failed', error = ?, finished_at = datetime('now') "
            "WHERE status = 'running'",
            (INTERRUPTED,),
        )
    return cursor.rowcount


# --- running a job (in the background) ------------------------------------


class Collector:
    """Runs jobs. Created per request, but `run` executes *after* the response.

    By then the request's DB connection and HTTP client are already closed,
    so `run` opens its own. That's why this class holds a DB *path* and a
    *factory* for fetchers rather than open objects.
    """

    def __init__(self, db_path: Path, fetcher_factory: FetcherFactory, wikipedia_language: str = "ko"):
        self.db_path = db_path
        self.fetcher_factory = fetcher_factory
        self.wikipedia_language = wikipedia_language

    def run(self, job_id: int) -> None:
        conn = connect(self.db_path)
        try:
            self._run(conn, job_id)
        except FetchError as exc:
            _finish(conn, job_id, "failed", error=str(exc))
        except Exception:
            # A background task has nobody to report an error to: log it,
            # and record a failure so the job doesn't stay "running" forever.
            logger.exception("Collect job %s crashed", job_id)
            _finish(conn, job_id, "failed", error=UNEXPECTED)
        finally:
            conn.close()

    def _run(self, conn: sqlite3.Connection, job_id: int) -> None:
        job = get_job(conn, job_id)
        if job is None or job.status != "running":
            return
        with self.fetcher_factory() as fetcher:
            provider = make_provider(job.provider, fetcher, wikipedia_language=self.wikipedia_language)
            pages = provider.collect(job.keyword, job.max_results)
        with conn:
            for rank, page in enumerate(pages, start=1):
                conn.execute(
                    # OR IGNORE: skip a URL the provider returned twice.
                    # `content` holds the preview for now; the full text is
                    # fetched in accept(), only for the pages the user picks.
                    "INSERT OR IGNORE INTO candidates (job_id, rank, url, title, summary, content) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (job_id, rank, page.url, page.title, page.summary, page.preview),
                )
        _finish(conn, job_id, "done")


def _finish(conn: sqlite3.Connection, job_id: int, status: str, error: str | None = None) -> None:
    with conn:
        conn.execute(
            "UPDATE collect_jobs SET status = ?, error = ?, finished_at = datetime('now') WHERE id = ?",
            (status, error, job_id),
        )


# --- accepting candidates -------------------------------------------------


def accept(
    conn: sqlite3.Connection,
    job_id: int,
    candidate_ids: list[int],
    fetcher: Fetcher,
    wikipedia_language: str = "ko",
) -> AcceptResult | None:
    """Fetch the full text of the picked candidates and save them as documents.

    Returns None if the job doesn't exist. If the source starts refusing
    requests (rate limit), stops there: what was saved stays saved, and the
    rest are reported as skipped so the user can retry them later.
    """
    job = get_job(conn, job_id)
    if job is None:
        return None
    if job.status != "done":
        raise JobNotReadyError(f"{job_id}번 수집 작업이 아직 끝나지 않았습니다 ({job.status}).")
    provider = make_provider(job.provider, fetcher, wikipedia_language=wikipedia_language)

    accepted: list[AcceptedItem] = []
    skipped: list[SkippedItem] = []
    rate_limited: RateLimitedError | None = None
    for candidate_id in dict.fromkeys(candidate_ids):  # drop repeats, keep order
        row = conn.execute(
            "SELECT url, title, content, status FROM candidates WHERE id = ? AND job_id = ?",
            (candidate_id, job_id),
        ).fetchone()
        if row is None:
            skipped.append(SkippedItem(candidate_id=candidate_id, reason="not_found"))
            continue
        if row["status"] == "accepted":
            skipped.append(SkippedItem(candidate_id=candidate_id, reason="already_accepted"))
            continue
        if documents.find_by_source_url(conn, row["url"]) is not None:
            # Checked before fetching: don't spend a request on a page we have.
            skipped.append(SkippedItem(candidate_id=candidate_id, reason="already_saved"))
            continue
        if rate_limited:
            skipped.append(SkippedItem(candidate_id=candidate_id, reason="rate_limited", message=str(rate_limited)))
            continue
        try:
            content = provider.fetch_content(row["url"], row["title"]) or row["content"]
        except RateLimitedError as exc:
            rate_limited = exc
            skipped.append(SkippedItem(candidate_id=candidate_id, reason="rate_limited", message=str(exc)))
            continue
        except FetchError as exc:
            skipped.append(SkippedItem(candidate_id=candidate_id, reason="fetch_failed", message=str(exc)))
            continue
        if not content.strip():
            skipped.append(SkippedItem(candidate_id=candidate_id, reason="fetch_failed", message="본문이 비어 있습니다."))
            continue
        try:
            document = documents.create_document(
                conn, title=row["title"], content=content, source_type="collect", source_url=row["url"]
            )
        except documents.DuplicateSourceURLError:  # saved by another request meanwhile
            skipped.append(SkippedItem(candidate_id=candidate_id, reason="already_saved"))
            continue
        with conn:
            conn.execute(
                "UPDATE candidates SET status = 'accepted', document_id = ? WHERE id = ?",
                (document.id, candidate_id),
            )
        accepted.append(AcceptedItem(candidate_id=candidate_id, document_id=document.id))
    return AcceptResult(accepted=accepted, skipped=skipped)
