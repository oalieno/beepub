"""Server-side fetches for OPDS catalogs: feeds, images and book files.

A catalog is an outside website: that an admin added it means books may be
looked for there, not that what it answers is to be trusted. The server
fetches on the reader's behalf (browsers can't — catalogs rarely allow
CORS), so every request goes through here:

- A request may only start at the catalog's own origin. Any signed-in
  reader can ask for a URL, so the catalog an admin saved is what bounds
  where the server goes — not whatever the client sends.
- Redirects are followed by hand, at most MAX_REDIRECTS. The credentials
  are only sent to the catalog's origin (a download bounced to a CDN never
  sees them).
- Every hop stays on public addresses and what the admins allow beyond them
  (app.outbound does the checking).
- An answer has a limit on its size, unpacked, and on the time it takes. A
  book file streams to disk.
"""

import os
from dataclasses import dataclass

import httpx

from app import outbound

MAX_REDIRECTS = 5
FEED_MAX_BYTES = 10 * 1024 * 1024
# Full-size covers can be large; the proxy shrinks them before sending.
IMAGE_MAX_BYTES = 15 * 1024 * 1024
TIMEOUT = httpx.Timeout(30.0, connect=10.0)
# For all of an answer, redirects included.
FETCH_SECONDS = 60
DOWNLOAD_SECONDS = 30 * 60
USER_AGENT = "BeePub OPDS"


class OpdsFetchError(Exception):
    """What went wrong, by kind:

    - auth: the catalog wants another account (401)
    - http: any other status that is no answer
    - network: no connection, or an answer that broke off or took too long
    - blocked: the server may not connect there (``blocked`` says where and
      why; ``redirected`` when the catalog sent us to another host)
    - outside: not an address of this catalog
    - too_large
    """

    def __init__(
        self,
        kind: str,
        status: int | None = None,
        blocked: outbound.Blocked | None = None,
        redirected: bool = False,
    ):
        super().__init__(f"{kind}{f' {status}' if status else ''}")
        self.kind = kind
        self.status = status
        self.blocked = blocked
        self.redirected = redirected


@dataclass
class Credentials:
    username: str
    password: str


def parse_url(url: str) -> httpx.URL | None:
    """An http(s) address, read the way it will be connected to. None for
    anything else."""
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, ValueError):
        return None
    if parsed.scheme not in ("http", "https") or not parsed.raw_host:
        return None
    return parsed


def origin(url: httpx.URL) -> tuple[str, bytes, int | None]:
    # (httpx leaves out a port that is the scheme's own.)
    return url.scheme, url.raw_host, url.port


@dataclass
class FetchResult:
    url: str  # final, after redirects — relative links resolve against it
    content_type: str
    content_disposition: str | None
    body: bytes = b""


class OpdsFetcher:
    def __init__(
        self,
        catalog_url: str,
        creds: Credentials | None = None,
        allowed: outbound.Allowlist | None = None,
    ):
        self._catalog = httpx.URL(catalog_url)
        self._creds = creds
        self._allowed = allowed or outbound.Allowlist()

    def _client(self, max_bytes: int, seconds: float) -> httpx.AsyncClient:
        return outbound.client(
            max_bytes=max_bytes,
            seconds=seconds,
            allowed=self._allowed,
            timeout=TIMEOUT,
            headers={"User-Agent": USER_AGENT},
        )

    async def _open(
        self, client: httpx.AsyncClient, url: str, accept: str | None
    ) -> httpx.Response:
        """The final response, streaming, after following redirects."""
        at = parse_url(url)
        if at is None or origin(at) != origin(self._catalog):
            raise OpdsFetchError("outside")
        for _ in range(MAX_REDIRECTS + 1):
            # The account is the one the admin saved, and nobody's else: not
            # one written into a link.
            at = at.copy_with(userinfo=b"")
            auth = None
            if self._creds and origin(at) == origin(self._catalog):
                auth = httpx.BasicAuth(self._creds.username, self._creds.password)
            headers = {"Accept": accept} if accept else None
            request = client.build_request("GET", at, headers=headers)
            try:
                response = await client.send(request, auth=auth, stream=True)
            except outbound.Blocked as exc:
                redirected = exc.host != self._catalog.raw_host.decode("ascii")
                raise OpdsFetchError("blocked", None, exc, redirected) from None
            except outbound.AnswerTooLarge:
                raise OpdsFetchError("too_large") from None
            except (httpx.HTTPError, httpx.InvalidURL):
                raise OpdsFetchError("network") from None
            if response.status_code < 300:
                return response
            await response.aclose()
            if response.next_request is None:
                kind = "auth" if response.status_code == 401 else "http"
                raise OpdsFetchError(kind, response.status_code)
            following = parse_url(str(response.next_request.url))
            if following is None:
                raise OpdsFetchError("http", response.status_code)
            at = following
        raise OpdsFetchError("http", 310)

    async def fetch(
        self, url: str, max_bytes: int, accept: str | None = None
    ) -> FetchResult:
        async with self._client(max_bytes, FETCH_SECONDS) as client:
            response = await self._open(client, url, accept)
            try:
                body = await response.aread()
            except outbound.AnswerTooLarge:
                raise OpdsFetchError("too_large") from None
            except httpx.HTTPError:
                raise OpdsFetchError("network") from None
            finally:
                await response.aclose()
            return _result(response, body)

    async def download(self, url: str, dest: str, max_bytes: int) -> FetchResult:
        """Stream a file to dest. Nothing is left behind on failure."""
        async with self._client(max_bytes, DOWNLOAD_SECONDS) as client:
            response = await self._open(client, url, None)
            try:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as f:
                    async for chunk in response.aiter_bytes(1024 * 1024):
                        f.write(chunk)
            except BaseException as exc:
                try:
                    os.remove(dest)
                except FileNotFoundError:
                    pass
                if isinstance(exc, outbound.AnswerTooLarge):
                    raise OpdsFetchError("too_large") from None
                if isinstance(exc, httpx.HTTPError):
                    raise OpdsFetchError("network") from exc
                raise
            finally:
                await response.aclose()
            return _result(response)


def _result(response: httpx.Response, body: bytes = b"") -> FetchResult:
    return FetchResult(
        url=str(response.url),
        content_type=response.headers.get("content-type", ""),
        content_disposition=response.headers.get("content-disposition"),
        body=body,
    )
