"""HTTP layer for keyword collection. Every endpoint requires the admin password."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status

from lym_gnuvil.config import Settings, get_settings
from lym_gnuvil.db import DB
from lym_gnuvil.schemas import AcceptRequest, AcceptResult, CollectJob, CollectJobDetail, CollectRequest
from lym_gnuvil.security import AdminOnly
from lym_gnuvil.services import collector as service
from lym_gnuvil.services.fetcher import Fetcher, build_user_agent, get_fetcher, open_fetcher

router = APIRouter(prefix="/collect", tags=["collect"], dependencies=[AdminOnly])


def get_collector(settings: Annotated[Settings, Depends(get_settings)]) -> service.Collector:
    """Dependency, so tests can swap in a collector that uses a fake web."""
    user_agent = build_user_agent(settings.contact)
    return service.Collector(
        settings.db_path, lambda: open_fetcher(user_agent), wikipedia_language=settings.wikipedia_language
    )


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def start_collect(
    body: CollectRequest,
    conn: DB,
    background_tasks: BackgroundTasks,
    collector: Annotated[service.Collector, Depends(get_collector)],
) -> CollectJob:
    """Start collecting pages about a keyword. Returns at once with status "running".

    Poll `GET /collect/{id}` until the status is "done" (or "failed"),
    then pick candidates with `POST /collect/{id}/accept`.
    """
    try:
        job = service.create_job(conn, body.keyword, body.provider, body.max_results)
    except service.JobAlreadyRunningError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    # Runs after the response has been sent. 202 Accepted = "got it, working on it".
    background_tasks.add_task(collector.run, job.id)
    return job


@router.get("")
def list_jobs(conn: DB) -> list[CollectJob]:
    """The 20 most recent jobs, newest first."""
    return service.list_jobs(conn)


@router.get("/{job_id}")
def get_job(job_id: int, conn: DB) -> CollectJobDetail:
    """Job status, plus its candidates (title, summary, URL) once it's done."""
    job = service.get_job_detail(conn, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="수집 작업을 찾을 수 없습니다.")
    return job


@router.post("/{job_id}/accept")
def accept_candidates(
    job_id: int,
    body: AcceptRequest,
    conn: DB,
    fetcher: Annotated[Fetcher, Depends(get_fetcher)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AcceptResult:
    """Fetch the full text of the picked candidates and save them as documents.

    Candidates that can't be saved are listed in `skipped` with a reason
    (e.g. `rate_limited`: the source asked us to slow down; retry later).
    """
    try:
        result = service.accept(conn, job_id, body.candidate_ids, fetcher, settings.wikipedia_language)
    except service.JobNotReadyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="수집 작업을 찾을 수 없습니다.")
    return result
