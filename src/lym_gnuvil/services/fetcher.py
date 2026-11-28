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
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "gnuvil/0.1 (personal learning project)"
ROBOTS_AGENT = "gnuvil"  # the name robots.txt rules are matched against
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
        raise FetchError(f"Could not resolve host {host!r}.") from exc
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
    def __init__(self, client: httpx.Client, resolve: Resolver = resolve_host):
        # Both are passed in so tests can swap in a fake network and fake DNS.
        self.client = client
        self.resolve = resolve

    def check_url(self, url: str) -> None:
        """Raise BlockedURLError unless the URL points at a public web server."""
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            raise BlockedURLError("Only http:// and https:// URLs are allowed.")
        if parts.username or parts.password:
            raise BlockedURLError("URLs with a username or password are not allowed.")
        host = parts.hostname
        if not host:
            raise BlockedURLError("The URL has no host name.")
        try:
            port = parts.port or (443 if parts.scheme == "https" else 80)
        except ValueError as exc:
            raise BlockedURLError("The URL has an invalid port.") from exc
        if port not in ALLOWED_PORTS:
            raise BlockedURLError("Only the standard ports 80 and 443 are allowed.")

        try:
            # The host is an IP address itself ("127.0.0.1", "[::1]"): check it
            # directly. DNS has nothing to say about it.
            addresses = [str(ipaddress.ip_address(host))]
        except ValueError:
            addresses = self.resolve(host, port)
        if not addresses:
            raise FetchError(f"Could not resolve host {host!r}.")
        # *Every* address must be public: a name with one public and one
        # private address could otherwise be used to reach the private one.
        if not all(is_public_ip(a) for a in addresses):
            raise BlockedURLError("This URL points to a private or local network address.")

    def fetch_page(self, url: str) -> FetchedPage:
        """Fetch an HTML or plain-text page, obeying robots.txt."""
        url = strip_fragment(url)
        self.check_url(url)
        if not self.robots_allows(url):
            raise RobotsDisallowedError("The site's robots.txt does not allow fetching this page.")
        status, final_url, content_type, body = self._get(url, allowed_types=PAGE_TYPES)
        if status != 200:
            raise FetchError(f"The page answered with HTTP {status}.")
        return FetchedPage(url=final_url, content_type=content_type, body=body)

    def get_json(self, url: str, params: dict[str, str | int]) -> Any:
        """Call a JSON API (e.g. Wikipedia's). Same safety checks, no robots.txt:
        robots.txt is meant for crawlers reading pages, and APIs publish their
        own usage rules (Wikipedia's even disallows /w/ in robots.txt while
        inviting API use)."""
        full_url = url + "?" + urlencode(params)
        status, _, _, body = self._get(full_url, allowed_types=("application/json",))
        if status != 200:
            raise FetchError(f"The API answered with HTTP {status}.")
        try:
            return json.loads(body)
        except ValueError as exc:
            raise FetchError("The API returned invalid JSON.") from exc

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
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            self.check_url(current)
            try:
                with self.client.stream(
                    "GET", current, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT, follow_redirects=False
                ) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise FetchError("Redirect without a Location header.")
                        current = strip_fragment(urljoin(current, location))
                        continue
                    content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                    if response.status_code == 200 and allowed_types and content_type not in allowed_types:
                        raise FetchError(f"Unsupported content type {content_type or 'unknown'!r}; expected a web page.")
                    body = _read_limited(response.iter_bytes(), response.headers.get("content-length"))
                    return response.status_code, current, content_type, body
            except httpx.TimeoutException as exc:
                raise FetchError("The site took too long to answer.") from exc
            except httpx.HTTPError as exc:
                raise FetchError(f"Could not connect to the site ({type(exc).__name__}).") from exc
        raise FetchError("Too many redirects.")


def _read_limited(chunks: Iterator[bytes], content_length: str | None) -> bytes:
    if content_length and content_length.isdigit() and int(content_length) > MAX_BYTES:
        raise FetchError("The page is too large.")
    # Content-Length can be missing or wrong, so also count while reading.
    received = bytearray()
    for chunk in chunks:
        received += chunk
        if len(received) > MAX_BYTES:
            raise FetchError("The page is too large.")
    return bytes(received)


@contextmanager
def open_fetcher() -> Iterator[Fetcher]:
    """`with open_fetcher() as f:` — a Fetcher with a real HTTP client, closed afterwards."""
    with httpx.Client() as client:
        yield Fetcher(client)


def get_fetcher() -> Iterator[Fetcher]:
    """FastAPI dependency: a Fetcher for the duration of one request."""
    with open_fetcher() as fetcher:
        yield fetcher
