"""M4: keyword collection (job -> candidates -> accept)."""

from contextlib import nullcontext
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lym_gnuvil.db import connect, init_db
from lym_gnuvil.main import app
from lym_gnuvil.routers.collect import get_collector
from lym_gnuvil.services import collector as collector_service
from lym_gnuvil.services.fetcher import get_fetcher
from lym_gnuvil.services.providers import wikipedia
from lym_gnuvil.text import summarize

from .conftest import ADMIN_AUTH
from .fakeweb import FakeWeb
from .fakewiki import API_URL, QUANTUM_ARTICLES, FakeWikipedia


@pytest.fixture
def wiki(client: TestClient, db_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeWikipedia:
    """Route the collector to a fake Wikipedia, with no delay between requests."""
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


def start(client: TestClient, keyword: str = "양자", **extra) -> dict:
    response = client.post("/collect", json={"keyword": keyword, **extra}, auth=ADMIN_AUTH)
    assert response.status_code == 202, response.text
    return response.json()


def job_detail(client: TestClient, job_id: int) -> dict:
    response = client.get(f"/collect/{job_id}", auth=ADMIN_AUTH)
    assert response.status_code == 200, response.text
    return response.json()


def accept(client: TestClient, job_id: int, candidate_ids: list[int]) -> dict:
    response = client.post(f"/collect/{job_id}/accept", json={"candidate_ids": candidate_ids}, auth=ADMIN_AUTH)
    assert response.status_code == 200, response.text
    return response.json()


# --- the full flow --------------------------------------------------------


def test_collect_review_accept_search(client: TestClient, wiki: FakeWikipedia):
    # 1. start: answers immediately with a running job
    job = start(client, "양자")
    assert job["status"] == "running"

    # 2. (TestClient runs background tasks right after the response)
    detail = job_detail(client, job["id"])
    assert detail["status"] == "done"
    titles = [c["title"] for c in detail["candidates"]]
    assert titles == ["양자 컴퓨터", "양자정보과학", "위상 양자 컴퓨터"]  # rank order, no disambiguation
    assert [c["rank"] for c in detail["candidates"]] == [1, 2, 3]
    assert all(c["status"] == "pending" and c["saved_document_id"] is None for c in detail["candidates"])

    # nothing is searchable before accepting
    assert client.get("/search", params={"q": "큐비트"}).json()["total"] == 0

    # 3. accept the first one
    first = detail["candidates"][0]
    result = accept(client, job["id"], [first["id"]])
    assert result["skipped"] == []
    document_id = result["accepted"][0]["document_id"]

    # 4. it's now a normal document: full text stored, searchable
    document = client.get(f"/documents/{document_id}").json()
    assert document["source_type"] == "collect"
    assert document["source_url"] == first["url"]
    assert "1980년대" in document["content"]  # body, not only the intro
    assert client.get("/search", params={"q": "큐비트"}).json()["total"] == 1

    after = job_detail(client, job["id"])["candidates"][0]
    assert after["status"] == "accepted"
    assert after["saved_document_id"] == document_id


def test_candidate_summary_is_short(client: TestClient, wiki: FakeWikipedia):
    candidate = job_detail(client, start(client)["id"])["candidates"][0]
    assert candidate["summary"].startswith("양자 컴퓨터는")
    assert "네 번째 문장" not in candidate["summary"]  # at most three sentences


def test_max_results_is_passed_on(client: TestClient, wiki: FakeWikipedia):
    detail = job_detail(client, start(client, "양자", max_results=1)["id"])
    assert len(detail["candidates"]) == 1


def test_no_results(client: TestClient, wiki: FakeWikipedia):
    detail = job_detail(client, start(client, "없는키워드")["id"])
    assert detail["status"] == "done"
    assert detail["candidates"] == []


def test_source_outage_marks_job_failed(client: TestClient, wiki: FakeWikipedia):
    wiki.fail_with = 500
    detail = job_detail(client, start(client)["id"])
    assert detail["status"] == "failed"
    assert "500" in detail["error"]
    assert detail["finished_at"] is not None


def test_unexpected_crash_marks_job_failed(client: TestClient, wiki: FakeWikipedia, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("bug")

    monkeypatch.setattr(wikipedia.WikipediaProvider, "collect", boom)
    detail = job_detail(client, start(client)["id"])
    assert detail["status"] == "failed"
    assert detail["error"] == collector_service.UNEXPECTED  # no internals leaked


# --- accepting edge cases -------------------------------------------------


def test_accepting_twice_is_skipped(client: TestClient, wiki: FakeWikipedia):
    job = start(client)
    candidate_id = job_detail(client, job["id"])["candidates"][0]["id"]
    accept(client, job["id"], [candidate_id])
    result = accept(client, job["id"], [candidate_id, candidate_id])
    assert result["accepted"] == []
    assert result["skipped"] == [{"candidate_id": candidate_id, "reason": "already_accepted", "message": None}]


def test_page_saved_by_an_earlier_job_is_flagged_and_skipped(client: TestClient, wiki: FakeWikipedia):
    first_job = start(client)
    first = job_detail(client, first_job["id"])["candidates"][0]
    saved = accept(client, first_job["id"], [first["id"]])["accepted"][0]["document_id"]

    second_job = start(client)  # same keyword again
    again = job_detail(client, second_job["id"])["candidates"][0]
    assert again["url"] == first["url"]
    assert again["status"] == "pending"
    assert again["saved_document_id"] == saved  # the UI can show "already saved"

    result = accept(client, second_job["id"], [again["id"]])
    assert result["skipped"] == [{"candidate_id": again["id"], "reason": "already_saved", "message": None}]


def test_candidates_from_another_job_are_not_found(client: TestClient, wiki: FakeWikipedia):
    job_a = start(client)
    job_b = start(client)
    candidate_of_a = job_detail(client, job_a["id"])["candidates"][0]["id"]
    result = accept(client, job_b["id"], [candidate_of_a, 99999])
    assert [s["reason"] for s in result["skipped"]] == ["not_found", "not_found"]


def test_accept_partial_selection(client: TestClient, wiki: FakeWikipedia):
    job = start(client)
    ids = [c["id"] for c in job_detail(client, job["id"])["candidates"]]
    result = accept(client, job["id"], [ids[0], ids[2]])
    assert len(result["accepted"]) == 2
    statuses = [c["status"] for c in job_detail(client, job["id"])["candidates"]]
    assert statuses == ["accepted", "pending", "accepted"]


def test_accept_on_unfinished_job_is_conflict(client: TestClient, db_path: Path):
    conn = connect(db_path)
    job = collector_service.create_job(conn, "양자", "wikipedia", 5)  # no background run
    conn.close()
    response = client.post(f"/collect/{job.id}/accept", json={"candidate_ids": [1]}, auth=ADMIN_AUTH)
    assert response.status_code == 409


def test_unknown_job_is_404(client: TestClient):
    assert client.get("/collect/999", auth=ADMIN_AUTH).status_code == 404
    response = client.post("/collect/999/accept", json={"candidate_ids": [1]}, auth=ADMIN_AUTH)
    assert response.status_code == 404


# --- jobs -----------------------------------------------------------------


def test_only_one_job_runs_at_a_time(client: TestClient, db_path: Path, wiki: FakeWikipedia):
    conn = connect(db_path)
    collector_service.create_job(conn, "먼저", "wikipedia", 5)  # stays "running"
    conn.close()
    response = client.post("/collect", json={"keyword": "양자"}, auth=ADMIN_AUTH)
    assert response.status_code == 409


def test_restart_fails_interrupted_jobs(tmp_path: Path):
    path = tmp_path / "restart.db"
    init_db(path)
    conn = connect(path)
    job = collector_service.create_job(conn, "양자", "wikipedia", 5)
    assert collector_service.fail_interrupted_jobs(conn) == 1
    after = collector_service.get_job(conn, job.id)
    assert after.status == "failed"
    assert after.error == collector_service.INTERRUPTED
    conn.close()


def test_list_jobs_newest_first(client: TestClient, wiki: FakeWikipedia):
    ids = [start(client, k)["id"] for k in ["양자", "컴퓨터"]]
    jobs = client.get("/collect", auth=ADMIN_AUTH).json()
    assert [j["id"] for j in jobs] == ids[::-1]
    assert jobs[1]["candidate_count"] == 3


# --- validation and protection ---------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"keyword": ""},
        {"keyword": "   "},
        {"keyword": "x" * 101},
        {"keyword": "양자", "max_results": 0},
        {"keyword": "양자", "max_results": 21},
        {"keyword": "양자", "provider": "google"},
    ],
)
def test_invalid_collect_request(client: TestClient, body: dict):
    assert client.post("/collect", json=body, auth=ADMIN_AUTH).status_code == 422


def test_accept_needs_at_least_one_id(client: TestClient, wiki: FakeWikipedia):
    job = start(client)
    response = client.post(f"/collect/{job['id']}/accept", json={"candidate_ids": []}, auth=ADMIN_AUTH)
    assert response.status_code == 422


def test_collect_endpoints_require_admin(client: TestClient, wiki: FakeWikipedia):
    job = start(client)
    assert client.post("/collect", json={"keyword": "양자"}).status_code == 401
    assert client.get("/collect").status_code == 401
    assert client.get(f"/collect/{job['id']}").status_code == 401
    assert client.post(f"/collect/{job['id']}/accept", json={"candidate_ids": [1]}).status_code == 401


# --- summarize ------------------------------------------------------------


def test_summarize_takes_first_sentences():
    assert summarize("첫 문장이다. 둘째 문장이다. 셋째다. 넷째다.") == "첫 문장이다. 둘째 문장이다. 셋째다."


def test_summarize_respects_max_chars():
    text = "가" * 500 + "."
    summary = summarize(text, max_chars=100)
    assert len(summary) == 100 and summary.endswith("…")


def test_summarize_flattens_whitespace():
    assert summarize("줄\n바꿈이   있는\n글.") == "줄 바꿈이 있는 글."


# --- rate limits (regression: HTTP 429 from Wikipedia, 2026-11-28) ----------
# Wikimedia allows clients without contact details only 10 requests/minute.
# Collecting used to send 1 search + 1 request per candidate, and failed.


def test_collecting_sends_a_single_request(client: TestClient, wiki: FakeWikipedia):
    detail = job_detail(client, start(client, "양자", max_results=10)["id"])
    assert len(detail["candidates"]) == 3
    assert len(wiki.requests) == 1  # just the search; no full texts yet


def test_full_text_is_fetched_only_for_picked_candidates(client: TestClient, wiki: FakeWikipedia):
    job = start(client)
    first = job_detail(client, job["id"])["candidates"][0]
    accept(client, job["id"], [first["id"]])
    assert wiki.full_text_requests == ["양자 컴퓨터"]


def test_rate_limit_while_accepting_keeps_what_was_saved(client: TestClient, wiki: FakeWikipedia):
    job = start(client)  # request 1
    ids = [c["id"] for c in job_detail(client, job["id"])["candidates"]]
    wiki.limit_after = 2  # the search + one full text, then 429

    result = accept(client, job["id"], ids)
    assert len(result["accepted"]) == 1
    assert [s["reason"] for s in result["skipped"]] == ["rate_limited", "rate_limited"]
    assert "38초 뒤에 다시 시도하세요" in result["skipped"][0]["message"]
    assert len(wiki.requests) == 3  # stopped asking after the first refusal

    wiki.limit_after = None  # a minute later: the rest can be saved
    retry = accept(client, job["id"], ids)
    assert len(retry["accepted"]) == 2
    assert retry["skipped"][0]["reason"] == "already_accepted"


def test_already_saved_page_is_not_fetched_again(client: TestClient, wiki: FakeWikipedia):
    first_job = start(client)
    accept(client, first_job["id"], [job_detail(client, first_job["id"])["candidates"][0]["id"]])
    second_job = start(client)
    again = job_detail(client, second_job["id"])["candidates"][0]
    before = len(wiki.full_text_requests)
    accept(client, second_job["id"], [again["id"]])
    assert len(wiki.full_text_requests) == before


def test_rate_limit_on_search_fails_job_with_wait_time(client: TestClient, wiki: FakeWikipedia):
    wiki.limit_after = 0
    detail = job_detail(client, start(client)["id"])
    assert detail["status"] == "failed"
    assert "38초 뒤에 다시 시도하세요" in detail["error"]


def test_rate_limit_message_in_the_page(client: TestClient, wiki: FakeWikipedia):
    job = start(client)
    ids = [c["id"] for c in job_detail(client, job["id"])["candidates"]]
    wiki.limit_after = 1  # every full-text request is refused
    page = client.post(f"/admin/ui/collect/{job['id']}/accept", data={"candidate_ids": ids}, auth=ADMIN_AUTH).text
    assert "0개 문서를 저장했습니다" in page
    assert "3개는 저장하지 못했습니다" in page and "38초" in page
    assert "flash error" in page


def test_request_spacing_depends_on_contact_details(monkeypatch):
    import httpx

    from lym_gnuvil.services.fetcher import Fetcher, build_user_agent

    monkeypatch.setattr(wikipedia, "REQUEST_INTERVAL", 0.3)
    monkeypatch.setattr(wikipedia, "UNIDENTIFIED_INTERVAL", 6.5)
    client = httpx.Client()
    anonymous = wikipedia.WikipediaProvider(Fetcher(client))
    identified = wikipedia.WikipediaProvider(Fetcher(client, user_agent=build_user_agent("me@example.com")))
    assert anonymous.interval == 6.5  # stay under 10 requests/minute
    assert identified.interval == 0.3
    client.close()
