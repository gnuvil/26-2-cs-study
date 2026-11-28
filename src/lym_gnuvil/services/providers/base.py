"""What every search provider must look like.

A provider turns a keyword into a list of pages (with their text). The
collector doesn't care where they come from: adding Naver later means writing
one new class with the same `collect` method, nothing else changes.
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass
class FoundPage:
    url: str
    title: str
    summary: str  # a few sentences, shown to the user when picking
    content: str  # full text, stored if the user picks this page


class Provider(Protocol):
    name: str

    def collect(self, keyword: str, max_results: int) -> list[FoundPage]:
        """Best matches first. Raise FetchError if the source can't be reached."""
        ...
