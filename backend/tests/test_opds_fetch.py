"""The OPDS fetch rules: origin, redirects, credentials, private hosts, size."""

import asyncio

import pytest

from app.outbound import Allowlist
from app.services import opds_fetch
from app.services.opds_fetch import Credentials, OpdsFetcher, OpdsFetchError
from tests.internet import PUBLIC, PUBLIC_2, Internet, packed, redirect, reply

CATALOG = "http://books.example.org/opds"
HOME = "http://nas.lan:8083/opds"
MB = 1024 * 1024


@pytest.fixture
async def internet(monkeypatch):
    net = Internet()
    net.install(monkeypatch)
    net.names["books.example.org"] = [PUBLIC]
    net.names["cdn.example.net"] = [PUBLIC_2]
    net.names["nas.lan"] = ["192.168.1.10"]
    net.names["router.lan"] = ["192.168.1.1"]
    await net.serve("192.168.1.1", reply(b"<config/>", "text/xml"))
    yield net
    net.close()


async def _kind(fetcher: OpdsFetcher, url: str, max_bytes: int = 1000) -> str:
    with pytest.raises(OpdsFetchError) as error:
        await fetcher.fetch(url, max_bytes)
    return error.value.kind


@pytest.mark.parametrize(
    "url",
    [
        "http://cdn.example.net/feed",
        "https://books.example.org/opds",  # other scheme
        "http://books.example.org:8080/opds",
        "http://books.example.org:99999/opds",
        "http://books.example.org@cdn.example.net/",
        "file:///etc/passwd",
        "",
    ],
)
async def test_refuses_urls_outside_the_catalog_origin(internet, url):
    assert await _kind(OpdsFetcher(CATALOG, None), url) == "outside"
    assert internet.reached == []


async def test_follows_redirects_and_reports_the_final_url(internet):
    def answer(request):
        if request.path == "/opds":
            return redirect("/opds/root.xml")
        return reply(b"<feed/>")

    await internet.serve(PUBLIC, answer)
    result = await OpdsFetcher(CATALOG, None).fetch(CATALOG, 1000)
    assert result.url == "http://books.example.org/opds/root.xml"
    assert result.body == b"<feed/>"


@pytest.mark.parametrize(
    "location", ["http://books.example.org:99999/", "file:///etc/passwd", "/opds"]
)
async def test_a_redirect_to_nowhere_is_an_error_of_the_catalog(internet, location):
    await internet.serve(PUBLIC, redirect(location))
    fetcher = OpdsFetcher(CATALOG, None)
    assert await _kind(fetcher, CATALOG) in ("http", "network")


async def test_credentials_stay_on_the_catalog_origin(internet):
    await internet.serve(PUBLIC, redirect("http://cdn.example.net/f.epub"))
    await internet.serve(PUBLIC_2, reply(b"PK"))
    fetcher = OpdsFetcher(CATALOG, Credentials("reader", "pw"))
    await fetcher.fetch(CATALOG + "/download/1", 1000)
    catalog, cdn = internet.seen
    assert catalog.headers["authorization"].startswith("Basic ")
    assert "authorization" not in cdn.headers


async def test_an_account_in_a_link_is_not_used(internet):
    await internet.serve(PUBLIC, reply(b"<feed/>"))
    result = await OpdsFetcher(CATALOG, None).fetch(
        "http://ann:hush@books.example.org/opds", 1000
    )
    assert "authorization" not in internet.seen[0].headers
    assert result.url == CATALOG


async def test_upstream_401_is_an_auth_error(internet):
    await internet.serve(PUBLIC, reply(status="401 Unauthorized"))
    assert await _kind(OpdsFetcher(CATALOG, None), CATALOG) == "auth"


async def test_a_large_answer_is_refused(internet):
    def answer(request):
        if request.path == "/packed":
            return reply(packed(64 * MB), Content_Encoding="gzip")
        return reply(bytes(2000))

    await internet.serve(PUBLIC, answer)
    fetcher = OpdsFetcher(CATALOG, None)
    assert await _kind(fetcher, CATALOG) == "too_large"
    assert await _kind(fetcher, "http://books.example.org/packed") == "too_large"


async def test_an_answer_packed_more_than_once_is_refused(internet):
    body = packed(1000, 3)
    await internet.serve(PUBLIC, reply(body, Content_Encoding="gzip, gzip, gzip"))
    assert await _kind(OpdsFetcher(CATALOG, None), CATALOG) == "network"


async def test_a_catalog_that_trickles_is_given_up(internet, monkeypatch):
    async def trickle(_request):
        yield b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n"
        for _ in range(40):
            yield b" "
            await asyncio.sleep(0.05)

    monkeypatch.setattr(opds_fetch, "FETCH_SECONDS", 0.3, raising=False)
    await internet.serve(PUBLIC, trickle)
    assert await _kind(OpdsFetcher(CATALOG, None), CATALOG) == "network"


# --------------------------------------------------------------------------
# The private network
# --------------------------------------------------------------------------


async def test_a_catalog_reaches_public_addresses_only(internet):
    await internet.serve("192.168.1.10", reply(b"<feed/>"), port=8083)
    assert await _kind(OpdsFetcher(HOME, None), HOME) == "blocked"
    assert internet.reached == []


async def test_an_allowed_catalog_is_reached_on_the_private_network(internet):
    await internet.serve("192.168.1.10", reply(b"<feed/>"), port=8083)
    fetcher = OpdsFetcher(HOME, None, Allowlist.parse("nas.lan"))
    assert (await fetcher.fetch(HOME, 1000)).body == b"<feed/>"


@pytest.mark.parametrize(
    "target",
    ["http://router.lan/", "http://192.168.1.1/", "http://169.254.169.254/latest"],
)
@pytest.mark.parametrize("allowed", [False, True])
async def test_a_catalog_cannot_send_the_server_into_the_private_network(
    internet, target, allowed
):
    """Not even one that is there itself: only what is listed is allowed."""
    url, address, port = (
        (HOME, "192.168.1.10", 8083) if allowed else (CATALOG, PUBLIC, 80)
    )
    await internet.serve(address, redirect(target), port=port)
    with pytest.raises(OpdsFetchError) as error:
        await OpdsFetcher(
            url, None, Allowlist.parse("nas.lan" if allowed else "")
        ).fetch(url, 1000)
    assert error.value.kind == "blocked"
    assert error.value.redirected
    assert error.value.blocked.host in target
    assert internet.reached == [address]


async def test_an_allowed_host_may_send_the_server_to_itself_and_out(internet):
    def nas(request):
        if request.path == "/opds":
            return redirect("http://nas.lan:8083/opds/")
        return redirect("http://cdn.example.net/book")

    await internet.serve("192.168.1.10", nas, port=8083)
    await internet.serve(PUBLIC_2, reply(b"PK"))
    fetcher = OpdsFetcher(HOME, None, Allowlist.parse("nas.lan"))
    assert (await fetcher.fetch(HOME, 1000)).body == b"PK"


async def test_link_local_is_refused_even_when_allowed(internet):
    url = "http://169.254.169.254/latest"
    allowed = Allowlist.parse("169.254.169.254")
    assert await _kind(OpdsFetcher(url, None, allowed), url) == "blocked"
    assert internet.reached == []


async def test_a_name_that_turns_private_gains_nothing(internet):
    internet.names["books.example.org"] = [[PUBLIC], ["192.168.1.1"]]
    await internet.serve(PUBLIC, reply(b"<feed/>"))
    result = await OpdsFetcher(CATALOG, None).fetch(CATALOG, 1000)
    assert result.body == b"<feed/>"
    assert internet.looked_up == ["books.example.org"]
    assert internet.reached == [PUBLIC]


# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------


async def test_download_writes_the_file(internet, tmp_path):
    body = bytes(range(256)) * 9000
    await internet.serve(PUBLIC, reply(body, "application/epub+zip"))
    dest = tmp_path / "books" / "book.bin"
    fetcher = OpdsFetcher(CATALOG, None)
    result = await fetcher.download(CATALOG, str(dest), 3 * MB)
    assert result.content_type == "application/epub+zip"
    assert dest.read_bytes() == body


@pytest.mark.parametrize("path", ["/plain", "/packed"])
async def test_download_leaves_nothing_behind_when_too_large(internet, tmp_path, path):
    def answer(request):
        if request.path == "/packed":
            return reply(packed(MB), Content_Encoding="gzip")
        return reply(bytes(5000))

    await internet.serve(PUBLIC, answer)
    dest = tmp_path / "book.bin"
    fetcher = OpdsFetcher(CATALOG, None)
    with pytest.raises(OpdsFetchError) as error:
        await fetcher.download(f"http://books.example.org{path}", str(dest), 1000)
    assert error.value.kind == "too_large"
    assert not dest.exists()
