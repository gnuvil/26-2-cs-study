"""Turn a fetched page into a title and clean body text."""

import warnings
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from lym_gnuvil.schemas import MAX_CONTENT_LENGTH, MAX_TITLE_LENGTH
from lym_gnuvil.services.fetcher import FetchedPage
from lym_gnuvil.text import decode_bytes, normalize

with warnings.catch_warnings():
    # trafilatura imports urllib3's optional SOCKS module, which warns
    # about a dependency we don't use.
    warnings.simplefilter("ignore")
    import trafilatura


MIN_HTML_TEXT_LENGTH = 50  # characters; less than this is a menu, not an article


class ExtractionError(Exception):
    """No readable text was found in the page."""

    status_code = 422


@dataclass
class ExtractedPage:
    title: str
    text: str
    description: str | None  # the page's own summary (<meta name="description">), if any


def extract(page: FetchedPage) -> ExtractedPage:
    if page.content_type == "text/plain":
        try:
            text = decode_bytes(page.body)
        except UnicodeDecodeError as exc:
            raise ExtractionError("Could not read the text encoding.") from exc
        first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
        return _finish(title=first_line, text=text, description=None, url=page.url)

    # trafilatura finds the main article and drops menus, sidebars, ads and
    # footers. It also detects the page's encoding (UTF-8, EUC-KR, ...) itself,
    # which is why we hand it raw bytes rather than decoded text.
    doc = trafilatura.bare_extraction(
        page.body,
        url=page.url,
        with_metadata=True,
        include_comments=False,
        include_tables=True,
    )
    text = (doc.text or "").strip() if doc else ""
    if len(text) < MIN_HTML_TEXT_LENGTH:
        # Often a site that builds its page with JavaScript: the HTML we get
        # is an empty shell, and only a real browser would see the content.
        raise ExtractionError(
            "Could not find the main text of this page (it may need JavaScript to show its content)."
        )
    return _finish(title=doc.title or "", text=doc.text, description=doc.description, url=page.url)


def _finish(title: str, text: str, description: str | None, url: str) -> ExtractedPage:
    title = normalize(title).strip() or title_from_url(url)
    text = normalize(text).strip()
    if not text:
        raise ExtractionError("The page has no text.")
    return ExtractedPage(
        title=title[:MAX_TITLE_LENGTH],
        text=text[:MAX_CONTENT_LENGTH],
        description=normalize(description).strip() if description else None,
    )


def title_from_url(url: str) -> str:
    """'https://blog.example.com/posts/%EA%B2%80%EC%83%89' -> 'blog.example.com/posts/검색'."""
    parts = urlsplit(url)
    return (parts.hostname or "") + unquote(parts.path).rstrip("/")
