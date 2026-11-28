"""Collect pages from Wikipedia through its official API (MediaWiki Action API).

- collect(): ONE search request returns the top N articles with their intro
  text, which is enough for titles and summaries.
- fetch_content(): one request per article for its full plain text (the API
  returns full text for only one page per request). Called only for the
  pages the user picks.

Rate limits (Wikimedia, since 2026): 10 requests/minute for clients that
don't give contact details in their User-Agent, 200/minute for those that
do. Requests are therefore spaced out, much more so when unidentified.
"""

import time

from lym_gnuvil.schemas import MAX_CONTENT_LENGTH, MAX_TITLE_LENGTH
from lym_gnuvil.services.fetcher import Fetcher
from lym_gnuvil.services.providers.base import FoundPage
from lym_gnuvil.text import normalize, summarize

REQUEST_INTERVAL = 0.3  # seconds between requests with contact details (≤ 200/min)
UNIDENTIFIED_INTERVAL = 6.5  # without (≤ 10/min)


class WikipediaProvider:
    name = "wikipedia"

    def __init__(self, fetcher: Fetcher, language: str = "ko", interval: float | None = None):
        self.fetcher = fetcher
        self.api_url = f"https://{language}.wikipedia.org/w/api.php"
        # Read the module constants at call time (not as default arguments)
        # so tests can set them to 0.
        if interval is None:
            interval = REQUEST_INTERVAL if fetcher.identified else UNIDENTIFIED_INTERVAL
        self.interval = interval
        self._last_request: float | None = None

    def collect(self, keyword: str, max_results: int) -> list[FoundPage]:
        found: list[FoundPage] = []
        for page in self._search(keyword, max_results):
            intro = normalize(page.get("extract") or "").strip()
            found.append(
                FoundPage(
                    url=page["fullurl"],
                    title=normalize(page["title"])[:MAX_TITLE_LENGTH],
                    summary=summarize(intro) if intro else "(요약 없음)",
                    preview=intro[:MAX_CONTENT_LENGTH],
                )
            )
        return found

    def fetch_content(self, url: str, title: str) -> str:
        # Look the page up by its title (the API normalizes it the same way
        # the search results did), so we don't need to store page ids.
        data = self._call(
            {
                "action": "query",
                "format": "json",
                "formatversion": 2,
                "titles": title,
                "prop": "extracts",
                "explaintext": 1,
                "exsectionformat": "plain",  # section titles without "== ... =="
            }
        )
        pages = data.get("query", {}).get("pages", [])
        text = pages[0].get("extract", "") if pages else ""
        return normalize(text).strip()[:MAX_CONTENT_LENGTH]

    def _search(self, keyword: str, max_results: int) -> list[dict]:
        data = self._call(
            {
                "action": "query",
                "format": "json",
                "formatversion": 2,
                # generator=search: "use the search results as the pages to describe"
                "generator": "search",
                "gsrsearch": keyword,
                "gsrlimit": max_results,
                "gsrnamespace": 0,  # articles only (no talk/user/help pages)
                "prop": "extracts|info|pageprops",
                "exintro": 1,  # only the intro section, for the summary
                "explaintext": 1,  # plain text instead of HTML
                "exlimit": "max",
                "inprop": "url",  # include each page's full URL
                "ppprop": "disambiguation",
            }
        )
        # No matches -> the response has no "query" key at all.
        pages = data.get("query", {}).get("pages", [])
        # Skip disambiguation pages ("수성 (동음이의)"): just lists of links.
        articles = [p for p in pages if "disambiguation" not in p.get("pageprops", {})]
        # The API doesn't return pages in rank order; "index" is the rank.
        return sorted(articles, key=lambda p: p.get("index", 0))

    def _call(self, params: dict) -> dict:
        """One API request, at least `interval` seconds after the previous one."""
        if self._last_request is not None:
            wait = self.interval - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
        try:
            return self.fetcher.get_json(self.api_url, params)
        finally:
            self._last_request = time.monotonic()
