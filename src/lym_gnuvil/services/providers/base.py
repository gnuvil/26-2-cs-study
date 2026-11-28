"""What every search provider must look like.

A provider turns a keyword into a list of pages, and can fetch the full text
of one page later. The collector doesn't care where pages come from: adding
Naver means writing one new class with the same two methods.

Why two steps: showing candidates needs only titles and short summaries,
which one search request usually returns. Full text is fetched only for the
pages the user actually picks — far fewer requests, which matters because
sites limit how many requests a client may send per minute.
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass
class FoundPage:
    url: str
    title: str
    summary: str  # a few sentences, shown to the user when picking
    preview: str  # text available without another request (fallback content)


class Provider(Protocol):
    name: str

    def collect(self, keyword: str, max_results: int) -> list[FoundPage]:
        """Best matches first. Raise FetchError if the source can't be reached."""
        ...

    def fetch_content(self, url: str, title: str) -> str:
        """Full text of one page found earlier ("" if none). May raise FetchError."""
        ...
