"""A fake internet for tests: no real network or DNS is ever used."""

from collections.abc import Callable

import httpx

from lym_gnuvil.services.fetcher import Fetcher

PUBLIC_IP = "93.184.216.34"  # an ordinary public address


class FakeWeb:
    def __init__(self) -> None:
        # url -> response (or a function building one)
        self.pages: dict[str, httpx.Response | Callable[[httpx.Request], httpx.Response]] = {}
        # host -> addresses; hosts not listed resolve to PUBLIC_IP
        self.dns: dict[str, list[str]] = {}
        self.requested: list[str] = []
        self.slept: list[float] = []  # waits the fetcher asked for (no real waiting in tests)

    def html(self, url: str, body: str, status: int = 200, encoding: str = "utf-8") -> None:
        self.pages[url] = httpx.Response(
            status, content=body.encode(encoding), headers={"content-type": "text/html; charset=" + encoding}
        )

    def redirect(self, url: str, location: str, status: int = 302) -> None:
        self.pages[url] = httpx.Response(status, headers={"location": location})

    def robots(self, origin: str, rules: str) -> None:
        self.pages[origin + "/robots.txt"] = httpx.Response(200, text=rules, headers={"content-type": "text/plain"})

    def resolve(self, host: str, port: int) -> list[str]:
        return self.dns.get(host, [PUBLIC_IP])

    def api(self, url: str, handler: Callable[[httpx.Request], httpx.Response]) -> None:
        """Serve every request to `url` (any query string) with `handler`."""
        self.pages[url] = handler

    def _handle(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requested.append(url)
        page = self.pages.get(url) or self.pages.get(url.split("?")[0])
        if page is None:
            return httpx.Response(404, text="not found")
        return page(request) if callable(page) else page

    def fetcher(self) -> Fetcher:
        client = httpx.Client(transport=httpx.MockTransport(self._handle))
        return Fetcher(client, resolve=self.resolve, sleep=self.slept.append)


ARTICLE_HTML = """<html><head><title>블로그 | 검색엔진 만들기 기록</title>
<meta name="description" content="검색엔진을 만들며 배운 것"></head><body>
<nav><a href="/">홈</a> <a href="/about">소개</a> 메뉴항목</nav>
<article><h1>검색엔진 만들기 기록</h1>
<p>첫 번째 문단입니다. FastAPI와 SQLite로 검색엔진을 만드는 과정을 기록합니다. 이 글은 충분히 길어야 본문으로 인식됩니다.</p>
<p>두 번째 문단입니다. trigram 색인은 세 글자씩 잘라서 저장합니다. 그래서 조사가 붙어 있어도 찾을 수 있습니다.</p>
<p>세 번째 문단입니다. SSRF 공격을 막기 위해 사설 IP 주소는 거부합니다. 리다이렉트도 하나하나 검사합니다.</p>
</article>
<footer>푸터광고문구 저작권</footer></body></html>"""
