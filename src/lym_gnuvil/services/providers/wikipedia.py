"""Collect pages from Wikipedia through its official API (MediaWiki Action API).

Two kinds of calls:
1. search: one request returns the top N articles with their intro text
2. full text: one request per article (the API gives full plain text for only
   one page per request), made one after another, never in parallel, as
   Wikipedia's API etiquette asks.
"""

import time

from lym_gnuvil.schemas import MAX_CONTENT_LENGTH, MAX_TITLE_LENGTH
from lym_gnuvil.services.fetcher import Fetcher
from lym_gnuvil.services.providers.base import FoundPage
from lym_gnuvil.text import normalize, summarize

REQUEST_INTERVAL = 0.2  # seconds between requests, to be gentle with the API


class WikipediaProvider:
    name = "wikipedia"

    def __init__(self, fetcher: Fetcher, language: str = "ko", interval: float | None = None):
        self.fetcher = fetcher
        self.api_url = f"https://{language}.wikipedia.org/w/api.php"
        # Read the module constant at call time (not as a default argument)
        # so tests can set it to 0.
        self.interval = REQUEST_INTERVAL if interval is None else interval

    def collect(self, keyword: str, max_results: int) -> list[FoundPage]:
        found: list[FoundPage] = []
        for page in self._search(keyword, max_results):
            time.sleep(self.interval)
            content = self._full_text(page["pageid"]) or page.get("extract", "")
            content = normalize(content).strip()
            if not content:
                continue
            intro = normalize(page.get("extract") or content)
            found.append(
                FoundPage(
                    url=page["fullurl"],
                    title=normalize(page["title"])[:MAX_TITLE_LENGTH],
                    summary=summarize(intro),
                    content=content[:MAX_CONTENT_LENGTH],
                )
            )
        return found

    def _search(self, keyword: str, max_results: int) -> list[dict]:
        data = self.fetcher.get_json(
            self.api_url,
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
            },
        )
        # No matches -> the response has no "query" key at all.
        pages = data.get("query", {}).get("pages", [])
        # Skip disambiguation pages ("수성 (동음이의)"): just lists of links.
        articles = [p for p in pages if "disambiguation" not in p.get("pageprops", {})]
        # The API doesn't return pages in rank order; "index" is the rank.
        return sorted(articles, key=lambda p: p.get("index", 0))

    def _full_text(self, page_id: int) -> str:
        data = self.fetcher.get_json(
            self.api_url,
            {
                "action": "query",
                "format": "json",
                "formatversion": 2,
                "pageids": page_id,
                "prop": "extracts",
                "explaintext": 1,
                "exsectionformat": "plain",  # section titles without "== ... =="
            },
        )
        pages = data.get("query", {}).get("pages", [])
        return pages[0].get("extract", "") if pages else ""
