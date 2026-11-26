from collections import deque
from urllib.parse import urljoin, urlparse, urldefrag

import requests
from bs4 import BeautifulSoup

USER_AGENT = "StudentSearchEngine/1.0"

def crawl(start_url: str, max_pages: int = 10) -> list[dict]:
    """Crawl up to max_pages HTML pages on the starting host."""
    parsed_start = urlparse(start_url)
    if parsed_start.scheme not in ("http", "https") or not parsed_start.netloc:
        raise ValueError("http 또는 https로 시작하는 올바른 URL을 입력하세요.")

    allowed_host = parsed_start.netloc.lower()
    queue = deque([start_url])
    visited = set()
    documents = []

    while queue and len(documents) < max_pages:
        url = urldefrag(queue.popleft())[0]
        if url in visited:
            continue
        visited.add(url)

        try:
            response = requests.get(
                url,
                headers={"User-Agent": USER_AGENT},
                timeout=8
            )
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            if "text/html" not in content_type:
                continue
            response.encoding = response.apparent_encoding
            soup = BeautifulSoup(response.text, "html.parser")

            for tag in soup(["script", "style", "noscript", "header", "footer"]):
                tag.decompose()

            title = soup.title.get_text(" ", strip=True) if soup.title else url
            content = soup.get_text(" ", strip=True)
            if content:
                documents.append({
                    "url": response.url,
                    "title": title[:500],
                    "content": content[:50000]
                })

            for link in soup.find_all("a", href=True):
                next_url = urldefrag(urljoin(response.url, link["href"]))[0]
                parsed = urlparse(next_url)
                if parsed.scheme in ("http", "https") and parsed.netloc.lower() == allowed_host:
                    if next_url not in visited:
                        queue.append(next_url)

        except requests.RequestException:
            continue

    return documents
