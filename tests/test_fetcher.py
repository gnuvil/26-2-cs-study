import httpx
import pytest

from lym_gnuvil.services import fetcher as fetcher_module
from lym_gnuvil.services.fetcher import (
    BlockedURLError,
    FetchError,
    RobotsDisallowedError,
    is_public_ip,
    strip_fragment,
)

from .fakeweb import ARTICLE_HTML, FakeWeb


@pytest.fixture
def web() -> FakeWeb:
    return FakeWeb()


# --- SSRF protection ------------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",  # this machine
        "10.1.2.3",  # private network
        "172.16.0.1",
        "192.168.0.1",  # home router
        "169.254.169.254",  # cloud metadata service
        "100.64.0.1",  # carrier-grade NAT
        "0.0.0.0",
        "::1",  # IPv6 loopback
        "fe80::1",  # IPv6 link-local
        "fd00::1",  # IPv6 private
        "::ffff:127.0.0.1",  # IPv4 loopback hidden in IPv6
        "224.0.0.1",  # multicast
    ],
)
def test_non_public_addresses_are_detected(address):
    assert not is_public_ip(address)


@pytest.mark.parametrize("address", ["93.184.216.34", "8.8.8.8", "2606:4700::1111"])
def test_public_addresses_are_allowed(address):
    assert is_public_ip(address)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://localhost/",  # resolves to 127.0.0.1 in the fake DNS
        "http://192.168.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://mixed.example/",  # one public + one private address
        "ftp://example.com/file",
        "file:///etc/passwd",
        "http://user:secret@example.com/",
        "http://example.com:8080/",
        "http://example.com:22/",
        "http:///no-host",
    ],
)
def test_blocked_urls_never_reach_the_network(web: FakeWeb, url: str):
    web.dns["localhost"] = ["127.0.0.1"]
    web.dns["mixed.example"] = ["93.184.216.34", "10.0.0.5"]
    with pytest.raises(BlockedURLError):
        web.fetcher().fetch_page(url)
    assert web.requested == []


def test_redirect_to_private_address_is_blocked(web: FakeWeb):
    web.redirect("https://example.com/go", "http://127.0.0.1/secret")
    with pytest.raises(BlockedURLError):
        web.fetcher().fetch_page("https://example.com/go")
    assert "http://127.0.0.1/secret" not in web.requested


def test_redirect_is_followed(web: FakeWeb):
    web.redirect("http://example.com/old", "/new")  # relative Location
    web.html("http://example.com/new", ARTICLE_HTML)
    page = web.fetcher().fetch_page("http://example.com/old")
    assert page.url == "http://example.com/new"


def test_too_many_redirects(web: FakeWeb):
    for i in range(10):
        web.redirect(f"https://example.com/{i}", f"https://example.com/{i + 1}")
    with pytest.raises(FetchError, match="redirects"):
        web.fetcher().fetch_page("https://example.com/0")


# --- limits and content checks --------------------------------------------


def test_too_large_page_is_rejected(web: FakeWeb, monkeypatch):
    monkeypatch.setattr(fetcher_module, "MAX_BYTES", 1000)
    web.html("https://example.com/big", "<p>" + "가" * 2000 + "</p>")
    with pytest.raises(FetchError, match="too large"):
        web.fetcher().fetch_page("https://example.com/big")


def test_non_page_content_is_rejected(web: FakeWeb):
    web.pages["https://example.com/cat.png"] = httpx.Response(
        200, content=b"\x89PNG...", headers={"content-type": "image/png"}
    )
    with pytest.raises(FetchError, match="content type"):
        web.fetcher().fetch_page("https://example.com/cat.png")


def test_error_status_is_reported(web: FakeWeb):
    with pytest.raises(FetchError, match="404"):
        web.fetcher().fetch_page("https://example.com/missing")


def test_timeout_is_reported(web: FakeWeb):
    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    web.pages["https://example.com/slow"] = slow
    with pytest.raises(FetchError, match="too long"):
        web.fetcher().fetch_page("https://example.com/slow")


def test_fragment_is_not_sent(web: FakeWeb):
    web.html("https://example.com/post", ARTICLE_HTML)
    web.fetcher().fetch_page("https://example.com/post#section-2")
    assert "https://example.com/post" in web.requested
    assert strip_fragment("https://a.com/x?y=1#z") == "https://a.com/x?y=1"


def test_sends_identifying_user_agent(web: FakeWeb):
    seen = {}

    def page(request):
        seen["ua"] = request.headers["user-agent"]
        return httpx.Response(200, text="hello", headers={"content-type": "text/plain"})

    web.pages["https://example.com/ua"] = page
    web.fetcher().fetch_page("https://example.com/ua")
    assert seen["ua"].startswith("gnuvil/")


# --- robots.txt -----------------------------------------------------------


def test_robots_disallow_is_respected(web: FakeWeb):
    web.robots("https://example.com", "User-agent: *\nDisallow: /private/\n")
    web.html("https://example.com/private/page", ARTICLE_HTML)
    web.html("https://example.com/public/page", ARTICLE_HTML)
    f = web.fetcher()
    with pytest.raises(RobotsDisallowedError):
        f.fetch_page("https://example.com/private/page")
    assert f.fetch_page("https://example.com/public/page").body


def test_robots_rule_for_our_bot_name(web: FakeWeb):
    web.robots("https://example.com", "User-agent: gnuvil\nDisallow: /\n")
    web.html("https://example.com/page", ARTICLE_HTML)
    with pytest.raises(RobotsDisallowedError):
        web.fetcher().fetch_page("https://example.com/page")


def test_missing_robots_means_allowed(web: FakeWeb):
    web.html("https://example.com/page", ARTICLE_HTML)  # robots.txt -> 404
    assert web.fetcher().fetch_page("https://example.com/page").body


def test_broken_robots_server_means_disallowed(web: FakeWeb):
    web.pages["https://example.com/robots.txt"] = httpx.Response(503)
    web.html("https://example.com/page", ARTICLE_HTML)
    with pytest.raises(RobotsDisallowedError):
        web.fetcher().fetch_page("https://example.com/page")
