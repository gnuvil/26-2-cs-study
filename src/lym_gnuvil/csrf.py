"""Cross-site request forgery (CSRF) protection.

The problem: after the admin logs in through the browser's password prompt
(HTTP Basic), the browser remembers the password and attaches it to *every*
request to this site — including requests that another, malicious site makes
the browser send (e.g. a hidden form that POSTs to /ui/documents/5/delete).

The fix: modern browsers tell us where a request comes from.
- `Sec-Fetch-Site`: "same-origin" (our own pages), "none" (typed in the
  address bar), or "same-site"/"cross-site" (another site).
- `Origin`: the site that started the request (older browsers).
Writes (POST, DELETE, ...) from another site are refused. Requests without
either header don't come from a browser (curl, scripts, tests): a browser
can't be tricked into sending those, so they are allowed.
"""

from urllib.parse import urlsplit

from starlette.requests import Request

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def is_cross_site_write(request: Request) -> bool:
    if request.method in SAFE_METHODS:
        return False
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is not None:
        return fetch_site not in ("same-origin", "none")
    origin = request.headers.get("origin")
    if origin is None:
        return False
    return urlsplit(origin).netloc != request.headers.get("host")


CSRF_MESSAGE = "다른 사이트에서 보낸 요청이라 거부했습니다 (CSRF 방지)."
