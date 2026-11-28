"""Fetch web pages safely on behalf of the user.

The server makes HTTP requests to URLs that someone typed in. Without care,
that lets them point the server at things only *it* can reach (SSRF):
`http://localhost:...`, the home router, a cloud metadata service at
169.254.169.254, other containers... So before every request — including
each redirect hop — we resolve the host name and refuse anything that isn't
a public internet address.

Known limitation (fine for a prototype): the name is resolved once for the
check and again by httpx when connecting. A hostile DNS server could answer
differently the second time ("DNS rebinding"). Closing that gap means
connecting to the checked IP directly, which is more involved.
"""

import ipaddress
import json
import socket
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Any
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx
from fastapi import Depends

from lym_gnuvil.config import Settings, get_settings

USER_AGENT = "gnuvil/0.1 (personal learning project)"
ROBOTS_AGENT = "gnuvil"  # the name robots.txt rules are matched against
MAX_RETRY_WAIT = 5.0  # seconds: wait and retry once if asked to wait at most this long
TIMEOUT = httpx.Timeout(10.0)
MAX_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_REDIRECTS = 5
ALLOWED_PORTS = {80, 443}
PAGE_TYPES = ("text/html", "application/xhtml+xml", "text/plain")


class FetchError(Exception):
    """The page could not be fetched. `status_code` is what our API returns."""

    status_code = 502  # Bad Gateway: "the other server failed us"


class BlockedURLError(FetchError):
    """The URL is not allowed (bad scheme, private address, ...)."""

    status_code = 400


class RobotsDisallowedError(FetchError):
    """The site's robots.txt asks bots like us not to fetch this page."""

    status_code = 403


class RateLimitedError(FetchError):
    """The site said we sent too many requests (HTTP 429/503) and to wait."""

    status_code = 429

    def __init__(self, retry_after: float):
        seconds = max(1, round(retry_after))
        super().__init__(f"요청이 너무 많다며 사이트가 잠시 거절했습니다. {seconds}초 뒤에 다시 시도하세요.")
        self.retry_after = retry_after


def build_user_agent(contact: str | None) -> str:
    """Our name tag in every request.

    Wikimedia (and polite crawling in general) asks bots to include contact
    details, so site operators can reach you instead of just blocking you.
    Since 2026 Wikimedia allows only 10 API requests/minute without them,
    200/minute with them.
    """
    if not contact:
        return USER_AGENT
    return f"gnuvil/0.1 ({contact}; personal learning project) httpx/{httpx.__version__}"


@dataclass
class FetchedPage:
    url: str  # final URL, after redirects
    content_type: str  # e.g. "text/html"
    body: bytes


Resolver = Callable[[str, int], list[str]]


def resolve_host(host: str, port: int) -> list[str]:
    """Look up every IP address a host name points to."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchError(f"주소 {host!r}를 찾을 수 없습니다.") from exc
    return [info[4][0] for info in infos]


def is_public_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])  # drop IPv6 zone like "%eth0"
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped  # "::ffff:127.0.0.1" is really 127.0.0.1
    # is_global is False for loopback, private (10.x, 192.168.x, ...),
    # link-local (169.254.x), carrier-grade NAT, reserved and similar ranges.
    return ip.is_global and not ip.is_multicast


def strip_fragment(url: str) -> str:
    """'https://a.com/x#part' -> 'https://a.com/x' (the server never sees #...)."""
    return urlunsplit(urlsplit(url)._replace(fragment=""))


class Fetcher:
    def __init__(
        self,
        client: httpx.Client,
        resolve: Resolver = resolve_host,
        user_agent: str = USER_AGENT,
        sleep: Callable[[float], None] = time.sleep,
    ):
        # Passed in so tests can swap in a fake network, fake DNS and a fake clock.
        self.client = client
        self.resolve = resolve
        self.user_agent = user_agent
        self.sleep = sleep

    @property
    def identified(self) -> bool:
        """Does our User-Agent carry contact details? (sites may allow us more)"""
        return self.user_agent != USER_AGENT

    def check_url(self, url: str) -> None:
        """Raise BlockedURLError unless the URL points at a public web server."""
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            raise BlockedURLError("http:// 또는 https:// 주소만 등록할 수 있습니다.")
        if parts.username or parts.password:
            raise BlockedURLError("아이디나 비밀번호가 들어간 주소는 등록할 수 없습니다.")
        host = parts.hostname
        if not host:
            raise BlockedURLError("주소에 사이트 이름이 없습니다.")
        try:
            port = parts.port or (443 if parts.scheme == "https" else 80)
        except ValueError as exc:
            raise BlockedURLError("주소의 포트 번호가 잘못되었습니다.") from exc
        if port not in ALLOWED_PORTS:
            raise BlockedURLError("기본 포트(80, 443)만 허용됩니다.")

        try:
            # The host is an IP address itself ("127.0.0.1", "[::1]"): check it
            # directly. DNS has nothing to say about it.
            addresses = [str(ipaddress.ip_address(host))]
        except ValueError:
            addresses = self.resolve(host, port)
        if not addresses:
            raise FetchError(f"주소 {host!r}를 찾을 수 없습니다.")
        # *Every* address must be public: a name with one public and one
        # private address could otherwise be used to reach the private one.
        if not all(is_public_ip(a) for a in addresses):
            raise BlockedURLError("내부망 또는 로컬 주소는 등록할 수 없습니다.")

    def fetch_page(self, url: str) -> FetchedPage:
        """Fetch an HTML or plain-text page, obeying robots.txt."""
        url = strip_fragment(url)
        self.check_url(url)
        if not self.robots_allows(url):
            raise RobotsDisallowedError("이 사이트의 robots.txt가 이 페이지를 가져가지 말라고 요청하고 있습니다.")
        status, final_url, content_type, body = self._get(url, allowed_types=PAGE_TYPES)
        if status != 200:
            raise FetchError(_status_message(status))
        return FetchedPage(url=final_url, content_type=content_type, body=body)

    def get_json(self, url: str, params: dict[str, str | int]) -> Any:
        """Call a JSON API (e.g. Wikipedia's). Same safety checks, no robots.txt:
        robots.txt is meant for crawlers reading pages, and APIs publish their
        own usage rules (Wikipedia's even disallows /w/ in robots.txt while
        inviting API use)."""
        full_url = url + "?" + urlencode(params)
        for attempt in (1, 2):
            status, headers, body = self._get_with_headers(full_url, allowed_types=("application/json",))
            if status not in (429, 503):
                break
            # "Too many requests" / "overloaded": the site says how long to wait.
            wait = _retry_after_seconds(headers.get("retry-after"))
            if attempt == 2 or wait > MAX_RETRY_WAIT:
                raise RateLimitedError(wait)
            self.sleep(wait)  # short wait: be patient once, then try again
        if status != 200:
            raise FetchError(f"API가 오류로 응답했습니다 (HTTP {status}).")
        try:
            return json.loads(body)
        except ValueError as exc:
            raise FetchError("API 응답을 읽을 수 없습니다.") from exc

    def robots_allows(self, url: str) -> bool:
        """Follow RFC 9309: 4xx robots.txt -> allow all, 5xx or unreachable -> allow none."""
        parts = urlsplit(url)
        robots_url = urlunsplit((parts.scheme, parts.netloc, "/robots.txt", "", ""))
        try:
            status, _, _, body = self._get(robots_url, allowed_types=None)
        except BlockedURLError:
            raise
        except FetchError:
            return False
        if 400 <= status < 500:
            return True
        if status != 200:
            return False
        parser = RobotFileParser()
        parser.parse(body.decode("utf-8", errors="replace").splitlines())
        return parser.can_fetch(ROBOTS_AGENT, url)

    def _get(self, url: str, allowed_types: tuple[str, ...] | None) -> tuple[int, str, str, bytes]:
        """GET with manual redirects so each hop is checked. Returns (status, url, type, body)."""
        status, final_url, content_type, _, body = self._request(url, allowed_types)
        return status, final_url, content_type, body

    def _get_with_headers(
        self, url: str, allowed_types: tuple[str, ...] | None
    ) -> tuple[int, httpx.Headers, bytes]:
        status, _, _, headers, body = self._request(url, allowed_types)
        return status, headers, body

    def _request(
        self, url: str, allowed_types: tuple[str, ...] | None
    ) -> tuple[int, str, str, httpx.Headers, bytes]:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            self.check_url(current)
            try:
                with self.client.stream(
                    "GET", current, headers={"User-Agent": self.user_agent}, timeout=TIMEOUT, follow_redirects=False
                ) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise FetchError("사이트가 이동할 주소 없이 리다이렉트했습니다.")
                        current = strip_fragment(urljoin(current, location))
                        continue
                    content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                    if response.status_code == 200 and allowed_types and content_type not in allowed_types:
                        raise FetchError(f"웹 페이지가 아닙니다 (content type: {content_type or '알 수 없음'}).")
                    body = _read_limited(response.iter_bytes(), response.headers.get("content-length"))
                    return response.status_code, current, content_type, response.headers, body
            except httpx.TimeoutException as exc:
                raise FetchError("사이트가 너무 오래 응답하지 않습니다 (10초 초과).") from exc
            except httpx.HTTPError as exc:
                raise FetchError(f"사이트에 접속할 수 없습니다 ({type(exc).__name__}).") from exc
        raise FetchError("리다이렉트가 너무 많습니다.")


def _retry_after_seconds(value: str | None) -> float:
    """Retry-After is usually a number of seconds. If it's missing (or a date),
    Wikimedia's guidance is to wait at least five seconds."""
    if value and value.strip().isdigit():
        return float(value.strip())
    return 5.0


def _status_message(status: int) -> str:
    """Explain an HTTP error status in words a user can act on."""
    if status in (401, 403):
        return (
            f"사이트가 접근을 거부했습니다 (HTTP {status}). "
            "로그인이 필요한 페이지이거나, 프로그램의 접속을 막는 사이트일 수 있습니다."
        )
    if status == 404:
        return "페이지가 없습니다 (HTTP 404). 주소를 확인하세요."
    if status == 429:
        return "요청이 너무 많다며 사이트가 거부했습니다 (HTTP 429). 잠시 후 다시 시도하세요."
    if status >= 500:
        return f"사이트에 오류가 있습니다 (HTTP {status}). 잠시 후 다시 시도하세요."
    return f"사이트가 오류로 응답했습니다 (HTTP {status})."


def _read_limited(chunks: Iterator[bytes], content_length: str | None) -> bytes:
    if content_length and content_length.isdigit() and int(content_length) > MAX_BYTES:
        raise FetchError("페이지가 너무 큽니다 (5MB 초과).")
    # Content-Length can be missing or wrong, so also count while reading.
    received = bytearray()
    for chunk in chunks:
        received += chunk
        if len(received) > MAX_BYTES:
            raise FetchError("페이지가 너무 큽니다 (5MB 초과).")
    return bytes(received)


@contextmanager
def open_fetcher(user_agent: str = USER_AGENT) -> Iterator[Fetcher]:
    """`with open_fetcher(ua) as f:` — a Fetcher with a real HTTP client, closed afterwards."""
    with httpx.Client() as client:
        yield Fetcher(client, user_agent=user_agent)


def get_fetcher(settings: Annotated[Settings, Depends(get_settings)]) -> Iterator[Fetcher]:
    """FastAPI dependency: a Fetcher for the duration of one request."""
    with open_fetcher(build_user_agent(settings.contact)) as fetcher:
        yield fetcher
