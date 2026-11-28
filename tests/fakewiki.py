"""A fake Wikipedia API that answers like the real one (checked 2026-11-27)."""

from dataclasses import dataclass
from urllib.parse import quote

import httpx

API_URL = "https://ko.wikipedia.org/w/api.php"


@dataclass
class Article:
    pageid: int
    title: str
    intro: str
    body: str = ""
    disambiguation: bool = False

    @property
    def url(self) -> str:
        return "https://ko.wikipedia.org/wiki/" + quote(self.title.replace(" ", "_"))

    @property
    def full_text(self) -> str:
        return f"{self.intro}\n{self.body}".strip()


class FakeWikipedia:
    def __init__(self, articles: list[Article]):
        self.articles = articles
        self.requests: list[httpx.Request] = []
        self.fail_with: int | None = None  # set to e.g. 500 to simulate an outage
        # Simulate Wikimedia's rate limit: after this many requests, answer 429.
        self.limit_after: int | None = None
        self.retry_after = "38"

    @property
    def full_text_requests(self) -> list[str]:
        return [r.url.params["titles"] for r in self.requests if "titles" in r.url.params]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.limit_after is not None and len(self.requests) > self.limit_after:
            return httpx.Response(
                429, text="You are making too many requests to the API.", headers={"retry-after": self.retry_after}
            )
        if self.fail_with:
            return httpx.Response(self.fail_with, text="error")
        params = request.url.params
        if params.get("generator") == "search":
            return self._search(params["gsrsearch"], int(params["gsrlimit"]))
        if "titles" in params:
            return self._page(params["titles"])
        return httpx.Response(400, json={"error": "unexpected request"})

    def _search(self, keyword: str, limit: int) -> httpx.Response:
        hits = [a for a in self.articles if keyword in a.title or keyword in a.full_text][:limit]
        if not hits:
            return httpx.Response(200, json={"batchcomplete": True})  # real API: no "query" key
        pages = []
        for rank, article in enumerate(hits, start=1):
            page = {
                "pageid": article.pageid,
                "ns": 0,
                "title": article.title,
                "index": rank,
                "extract": article.intro,
                "fullurl": article.url,
            }
            if article.disambiguation:
                page["pageprops"] = {"disambiguation": ""}
            pages.append(page)
        pages.reverse()  # the real API doesn't return pages in rank order either
        return httpx.Response(200, json={"batchcomplete": True, "query": {"pages": pages}})

    def _page(self, title: str) -> httpx.Response:
        article = next(a for a in self.articles if a.title == title)
        return httpx.Response(
            200,
            json={"query": {"pages": [{"pageid": article.pageid, "title": title, "extract": article.full_text}]}},
        )


QUANTUM_ARTICLES = [
    Article(
        1,
        "양자 컴퓨터",
        "양자 컴퓨터는 양자역학적인 현상을 활용하여 자료를 처리하는 계산 기계이다. "
        "고전 컴퓨터와 달리 큐비트를 쓴다. 중첩과 얽힘을 이용한다. 네 번째 문장은 요약에 안 들어간다.",
        "역사\n양자 컴퓨터의 개념은 1980년대에 제안되었다.",
    ),
    Article(2, "양자정보과학", "양자정보과학은 정보이론과 양자역학이 관련된 부분을 연구한다.", "본문 내용."),
    Article(3, "양자 (동음이의)", "양자는 다음을 가리킨다.", disambiguation=True),
    Article(4, "위상 양자 컴퓨터", "위상 양자 컴퓨터는 1997년에 제안된 양자 컴퓨터의 한 종류이다.", "자세한 설명."),
]
