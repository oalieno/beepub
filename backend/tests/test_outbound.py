"""The way out: where the server connects, and how much of an answer it takes."""

import asyncio
import tracemalloc

import httpx
import pytest

from app import outbound
from app.outbound import Allowlist, EntryError, Place, Reason, normal_entry, place_of
from app.plugins.metadata.base import MetadataPlugin, RateLimitError
from app.services import llm, storage
from tests.internet import (
    PUBLIC,
    PUBLIC_2,
    PUBLIC_V6,
    Authority,
    Internet,
    packed,
    redirect,
    reply,
)

MB = 1024 * 1024


@pytest.fixture
async def internet(monkeypatch):
    net = Internet()
    net.install(monkeypatch)
    yield net
    net.close()


@pytest.fixture
def authority(monkeypatch, tmp_path):
    ca = Authority(tmp_path)
    monkeypatch.setenv("SSL_CERT_FILE", str(ca.file))
    outbound._certificates.cache_clear()
    yield ca
    outbound._certificates.cache_clear()


def _client(allowed: str = "", **options) -> httpx.AsyncClient:
    return outbound.client(
        allowed=Allowlist.parse(allowed),
        **{"max_bytes": MB, "seconds": 10, "follow_redirects": True, **options},
    )


# --------------------------------------------------------------------------
# Addresses
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("address", "place"),
    [
        ("8.8.8.8", Place.PUBLIC),
        ("2606:4700::1111", Place.PUBLIC),
        ("::ffff:8.8.8.8", Place.PUBLIC),
        ("64:ff9b::808:808", Place.PUBLIC),  # NAT64
        ("10.0.0.5", Place.PRIVATE),
        ("172.31.255.1", Place.PRIVATE),
        ("192.168.1.10", Place.PRIVATE),
        ("127.0.0.1", Place.PRIVATE),
        ("100.64.0.1", Place.PRIVATE),
        ("100.127.255.254", Place.PRIVATE),
        ("::ffff:100.64.0.1", Place.PRIVATE),
        ("::ffff:10.0.0.5", Place.PRIVATE),
        ("64:ff9b::a00:5", Place.PRIVATE),
        ("2002:a00:5::", Place.PRIVATE),  # 6to4
        ("198.18.0.1", Place.PRIVATE),
        ("::1", Place.PRIVATE),
        ("fd12:3456::1", Place.PRIVATE),
        ("169.254.169.254", Place.NEVER),
        ("::ffff:169.254.169.254", Place.NEVER),
        ("64:ff9b::a9fe:a9fe", Place.NEVER),
        ("fe80::1", Place.NEVER),
        ("fe80::1%eth0", Place.NEVER),
        ("100.100.100.200", Place.NEVER),
        ("192.0.0.192", Place.NEVER),
        ("168.63.129.16", Place.NEVER),
        ("fd00:ec2::254", Place.NEVER),
        ("fd20:ce::254", Place.NEVER),
        ("0.0.0.0", Place.NEVER),
        ("::", Place.NEVER),
        ("::10.0.0.5", Place.NEVER),
        ("224.0.0.1", Place.NEVER),
        ("240.0.0.1", Place.NEVER),
        ("255.255.255.255", Place.NEVER),
        ("fec0::1", Place.NEVER),
        ("ff02::1", Place.NEVER),
        ("2001:db8::1", Place.NEVER),
        ("64:ff9b:1::a00:5", Place.NEVER),
    ],
)
def test_where_an_address_is(address, place):
    assert place_of(address) is place


@pytest.mark.parametrize(
    "host",
    [
        "10.0.0.5",
        "127.0.0.1",
        "169.254.169.254",
        "100.64.0.1",
        "100.100.100.200",
        "[::ffff:100.64.0.1]",
        "[::1]",
        # The same address as 127.0.0.1, 10.0.0.5 and 169.254.169.254.
        "127.1",
        "0xa000005",
        "2852039166",
    ],
)
async def test_an_address_that_is_not_public_is_refused(internet, host):
    async with _client() as client:
        with pytest.raises(outbound.Blocked):
            await client.get(f"http://{host}/")
    assert internet.reached == []


async def test_a_name_is_refused_if_any_of_its_addresses_is_not_public(internet):
    internet.names["mixed.example"] = [PUBLIC, "10.0.0.5"]
    await internet.serve(PUBLIC, reply(b"hello"))
    async with _client() as client:
        with pytest.raises(outbound.Blocked):
            await client.get("http://mixed.example/")
    assert internet.reached == []


async def test_the_address_that_was_checked_is_the_one_connected_to(internet):
    """A name that answers with a public address first and a private one
    after that is looked up once."""
    internet.names["turning.example"] = [[PUBLIC], ["10.0.0.5"]]
    await internet.serve(PUBLIC, reply(b"public"))
    await internet.serve("10.0.0.5", reply(b"private"))
    async with _client() as client:
        assert (await client.get("http://turning.example/")).text == "public"
    assert internet.looked_up == ["turning.example"]
    assert internet.reached == [PUBLIC]


async def test_the_name_that_is_checked_is_the_one_connected_to(internet):
    """Two ways to write a name in ASCII give two different names here."""
    internet.names["fass.example"] = [PUBLIC]
    internet.names["xn--fa-hia.example"] = ["10.0.0.5"]
    await internet.serve("10.0.0.5", reply(b"private"))
    async with _client() as client:
        with pytest.raises(outbound.Blocked):
            await client.get("http://faß.example/")
    assert internet.reached == []


async def test_a_redirect_is_checked_too(internet):
    internet.names["open.example"] = [PUBLIC]
    internet.names["router.lan"] = ["192.168.1.1"]
    await internet.serve(PUBLIC, redirect("http://router.lan/reboot"))
    await internet.serve("192.168.1.1", reply(b"rebooting"))
    async with _client() as client:
        with pytest.raises(outbound.Blocked) as refused:
            await client.get("http://open.example/")
    assert refused.value.host == "router.lan"
    assert internet.reached == [PUBLIC]


@pytest.mark.parametrize(
    ("entry", "kept"),
    [
        (" NAS.lan ", "nas.lan"),
        ("calibre_web", "calibre_web"),
        ("faß.example", "xn--fa-hia.example"),
        ("192.168.1.10", "192.168.1.10"),
        ("192.168.1.10/24", "192.168.1.0/24"),
        ("198.18.0.0/15", "198.18.0.0/15"),
        ("100.64.0.0/10", "100.64.0.0/10"),
        ("[fd12::1]", "fd12::1"),
        ("fd12::/16", "fd12::/16"),
    ],
)
def test_an_entry_of_the_list(entry, kept):
    assert normal_entry(entry) == kept


@pytest.mark.parametrize(
    ("entry", "problem"),
    [
        ("0.0.0.0/0", "not_private"),
        ("::/0", "not_private"),
        ("0.0.0.0/1", "not_private"),
        ("192.0.0.0/8", "not_private"),
        ("8.8.8.0/24", "not_private"),
        ("169.254.169.254", "never"),
        ("169.254.0.0/16", "never"),
        ("fe80::/10", "never"),
        ("100.100.100.200", "never"),
        ("0.0.0.0", "never"),
        ("http://nas.lan", "invalid"),
        ("nas.lan:8083", "invalid"),
        ("nas.lan/opds", "invalid"),
        ("*.lan", "invalid"),
        ("ann@nas.lan", "invalid"),
        ("nas lan", "invalid"),
        ("127.1", "invalid"),
        ("2130706433", "invalid"),
        ("", "invalid"),
    ],
)
def test_what_cannot_be_on_the_list(entry, problem):
    with pytest.raises(EntryError) as error:
        normal_entry(entry)
    assert error.value.problem == problem


async def test_a_name_on_the_list_may_be_on_the_private_network(internet):
    internet.names["nas.lan"] = ["192.168.1.10"]
    internet.names["router.lan"] = ["192.168.1.1"]

    def nas(request):
        return redirect("http://router.lan/") if request.path == "/go" else reply(b"ok")

    await internet.serve("192.168.1.10", nas)
    await internet.serve("192.168.1.1", reply(b"router"))
    async with _client("nas.lan") as client:
        assert (await client.get("http://nas.lan/")).text == "ok"
        with pytest.raises(outbound.Blocked) as blocked:
            await client.get("http://nas.lan/go")
        assert (blocked.value.host, blocked.value.reason) == (
            "router.lan",
            Reason.PRIVATE,
        )
        # By its address it is not the name that was listed.
        with pytest.raises(outbound.Blocked):
            await client.get("http://192.168.1.10/")
    assert set(internet.reached) == {"192.168.1.10"}


@pytest.mark.parametrize("entry", ["192.168.1.10", "192.168.1.0/24"])
async def test_an_address_on_the_list_may_have_any_name(internet, entry):
    internet.names["nas.lan"] = ["192.168.1.10"]
    internet.names["elsewhere.lan"] = ["192.168.2.10"]
    await internet.serve("192.168.1.10", reply(b"ok"))
    async with _client(entry) as client:
        assert (await client.get("http://nas.lan/")).text == "ok"
        assert (await client.get("http://192.168.1.10/")).text == "ok"
        with pytest.raises(outbound.Blocked):
            await client.get("http://elsewhere.lan/")


async def test_a_network_of_stand_in_addresses_can_be_listed(internet, authority):
    """A router with a transparent proxy may give every name one of its own."""
    internet.names["covers.example"] = ["198.18.0.7"]
    tls = authority.server("covers.example")
    await internet.serve("198.18.0.7", reply(b"ok"), tls=tls)
    async with _client(https_only=True) as client:
        with pytest.raises(outbound.Blocked):
            await client.get("https://covers.example/")
    async with _client("198.18.0.0/15", https_only=True) as client:
        assert (await client.get("https://covers.example/")).text == "ok"


async def test_no_list_allows_a_link_local_address(internet):
    await internet.serve("192.168.1.10", reply(b"ok"))
    # As a name ending in .local may answer: only the usable one is used.
    internet.names["nas.local"] = ["fe80::1", "192.168.1.10"]
    for entry in ("nas.local", "192.168.1.0/24"):
        async with _client(entry) as client:
            assert (await client.get("http://nas.local/")).text == "ok"
    assert set(internet.reached) == {"192.168.1.10"}

    internet.names["cloud.example"] = ["169.254.169.254"]
    async with _client("cloud.example\n169.254.169.254\n0.0.0.0/0") as client:
        for url in ("http://cloud.example/", "http://169.254.169.254/"):
            with pytest.raises(outbound.Blocked) as blocked:
                await client.get(url)
            assert blocked.value.reason is Reason.NEVER
    assert set(internet.reached) == {"192.168.1.10"}


async def test_an_address_can_be_checked_beforehand(internet, monkeypatch):
    internet.names["nas.lan"] = ["192.168.1.10"]
    with pytest.raises(outbound.Blocked):
        await outbound.check("http://nas.lan:8083/opds", Allowlist())
    await outbound.check("http://nas.lan:8083/opds", Allowlist.parse("nas.lan"))
    # Not to be found just now is no reason to refuse it.
    await outbound.check("http://nowhere.example/", Allowlist())
    monkeypatch.setenv("http_proxy", "http://10.0.0.9:3128")
    await outbound.check("http://nas.lan:8083/opds", Allowlist())
    assert internet.reached == []


async def test_being_blocked_is_told_even_if_the_error_is_swallowed(internet):
    internet.names["router.lan"] = ["192.168.1.1"]

    async def source():
        try:
            async with _client() as client:
                await client.get("http://router.lan/")
        except Exception:
            pass
        return "nothing found"

    with pytest.raises(outbound.Blocked):
        await outbound.unless_blocked(source())

    async def fine():
        return "found"

    assert await outbound.unless_blocked(fine()) == "found"


async def test_the_next_address_is_tried_when_one_does_not_answer(internet):
    internet.names["two.example"] = [PUBLIC_V6, PUBLIC, PUBLIC_2]
    await internet.serve(PUBLIC_2, reply(b"second"))
    async with _client() as client:
        assert (await client.get("http://two.example/")).text == "second"
    assert internet.reached == [PUBLIC_V6, PUBLIC, PUBLIC_2]


async def test_an_unknown_name_is_a_connection_error(internet):
    async with _client() as client:
        for url in ("http://nowhere.example/", f"http://{'a' * 70}.example/"):
            with pytest.raises(httpx.ConnectError):
                await client.get(url)


async def test_a_proxy_in_the_environment_is_used(internet, monkeypatch):
    """It decides where it connects: only what goes past it is checked."""
    monkeypatch.setenv("http_proxy", "10.0.0.9:3128")
    monkeypatch.setenv("no_proxy", "direct.example,.lan")
    await internet.serve("10.0.0.9", reply(b"by proxy"), port=3128)
    internet.names["direct.example"] = [PUBLIC]
    internet.names["router.lan"] = ["192.168.1.1"]
    await internet.serve(PUBLIC, reply(b"direct"))
    async with _client() as client:
        for host in ("catalog.example", "192.168.1.50"):
            assert (await client.get(f"http://{host}/")).text == "by proxy"
        assert (await client.get("http://direct.example/")).text == "direct"
        with pytest.raises(outbound.Blocked):
            await client.get("http://router.lan/")
    assert "catalog.example" not in internet.looked_up
    assert internet.seen[0].headers["host"] == "catalog.example"
    assert internet.seen[0].path == "http://catalog.example/"
    assert set(internet.reached) == {"10.0.0.9", PUBLIC}


async def test_the_limits_hold_by_proxy_too(internet, monkeypatch):
    monkeypatch.setenv("all_proxy", "http://10.0.0.9:3128")
    await internet.serve(
        "10.0.0.9", reply(packed(64 * MB), Content_Encoding="gzip"), port=3128
    )
    async with _client() as client:
        with pytest.raises(outbound.AnswerTooLarge):
            await client.get("http://bomb.example/")


async def test_a_proxy_of_an_unknown_kind_is_an_error(internet, monkeypatch):
    monkeypatch.setenv("all_proxy", "gopher://10.0.0.9:70")
    async with _client() as client:
        with pytest.raises(httpx.ProxyError):
            await client.get("http://catalog.example/")
    assert internet.reached == []


# --------------------------------------------------------------------------
# TLS
# --------------------------------------------------------------------------


async def test_the_certificate_is_the_names_not_the_addresses(internet, authority):
    names: list[str | None] = []
    tls = authority.server("covers.example")
    tls.sni_callback = lambda _socket, name, _context: names.append(name)
    internet.names["covers.example"] = [PUBLIC]
    internet.names["other.example"] = [PUBLIC]
    await internet.serve(PUBLIC, reply(b"ok"), tls=tls)

    async with _client() as client:
        response = await client.get("https://covers.example/a")
        assert response.text == "ok"
        assert str(response.url) == "https://covers.example/a"
        # Another name at the same address does not get the connection that
        # was made, and checked, for the first.
        with pytest.raises(httpx.ConnectError):
            await client.get("https://other.example/")
    assert names == ["covers.example", "other.example"]
    assert [r.headers["host"] for r in internet.seen] == ["covers.example"]


async def test_https_only_holds_for_every_hop_but_to_a_listed_host(internet, authority):
    internet.names["covers.example"] = [PUBLIC]
    internet.names["plain.example"] = [PUBLIC_2]
    internet.names["nas.lan"] = ["192.168.1.10"]
    await internet.serve(
        PUBLIC,
        redirect("http://plain.example/x"),
        tls=authority.server("covers.example"),
    )
    await internet.serve(PUBLIC_2, reply(b"plain"))
    await internet.serve("192.168.1.10", reply(b"at home"), port=5000)
    async with _client(https_only=True) as client:
        with pytest.raises(outbound.Blocked) as blocked:
            await client.get("https://covers.example/")
    assert (blocked.value.host, blocked.value.reason) == ("plain.example", "plain")
    assert internet.reached == [PUBLIC]
    for entry in ("plain.example\nnas.lan", "plain.example\n192.168.1.0/24"):
        async with _client(entry, https_only=True) as client:
            assert (await client.get("https://covers.example/")).text == "plain"
            assert (await client.get("http://nas.lan:5000/")).text == "at home"


# --------------------------------------------------------------------------
# The answer
# --------------------------------------------------------------------------


async def test_an_answer_is_unpacked_only_up_to_the_limit(internet):
    internet.names["bomb.example"] = [PUBLIC]
    body = packed(64 * MB)
    await internet.serve(PUBLIC, reply(body, Content_Encoding="gzip"))
    tracemalloc.start()
    try:
        async with _client() as client:
            with pytest.raises(outbound.AnswerTooLarge):
                await client.get("http://bomb.example/")
        assert tracemalloc.get_traced_memory()[1] < 8 * MB
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize("coding", ["gzip, gzip", "br", "deflate", "gzip, br"])
async def test_an_answer_may_only_be_packed_once(internet, coding):
    internet.names["bomb.example"] = [PUBLIC]
    await internet.serve(PUBLIC, reply(packed(1000, 2), Content_Encoding=coding))
    async with _client() as client:
        with pytest.raises(httpx.DecodingError):
            await client.get("http://bomb.example/")
    assert internet.seen[0].headers["accept-encoding"] == "gzip"


@pytest.mark.parametrize("size", [0, 1, 256 * 1024, 300_000, MB])
async def test_a_packed_answer_is_read_whole(internet, size):
    internet.names["feed.example"] = [PUBLIC]
    body = (b"<entry/>\n" * (size // 9 + 1))[:size]
    import gzip

    await internet.serve(PUBLIC, reply(gzip.compress(body), Content_Encoding="gzip"))
    async with _client() as client:
        response = await client.get("http://feed.example/")
        assert response.content == body


async def test_a_large_answer_is_refused_however_it_is_sent(internet):
    internet.names["large.example"] = [PUBLIC]

    async def without_a_length(_request=None):
        yield b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n"
        for _ in range(100):
            yield bytes(64 * 1024)

    def answer(request):
        if request.path == "/length":
            return reply(bytes(2 * MB))
        return without_a_length()

    await internet.serve(PUBLIC, answer)
    async with _client() as client:
        for path in ("length", "stream"):
            with pytest.raises(outbound.AnswerTooLarge):
                await client.get(f"http://large.example/{path}")


@pytest.mark.parametrize("part", ["head", "body"])
async def test_an_answer_that_trickles_in_is_given_up(internet, part):
    internet.names["slow.example"] = [PUBLIC]

    async def trickle(_request):
        yield b"HTTP/1.1 200 OK\r\n"
        if part == "body":
            yield b"Connection: close\r\n\r\n"
        for _ in range(100):
            yield b"X: y\r\n"
            await asyncio.sleep(0.05)

    await internet.serve(PUBLIC, trickle)
    started = asyncio.get_running_loop().time()
    async with _client(seconds=0.4, timeout=5) as client:
        with pytest.raises(httpx.ReadTimeout):
            async with client.stream("GET", "http://slow.example/") as response:
                await response.aread()
    assert asyncio.get_running_loop().time() - started < 3


async def test_an_account_in_an_address_stays_out_of_messages(internet):
    internet.names["ai.example"] = [PUBLIC]
    await internet.serve(PUBLIC, reply(status="500 Oops"))
    async with _client() as client:
        response = await client.get("http://ann:hush@ai.example/v1")
        with pytest.raises(httpx.HTTPStatusError) as error:
            response.raise_for_status()
    assert internet.seen[0].headers["authorization"] == "Basic YW5uOmh1c2g="
    assert "hush" not in str(error.value)


# --------------------------------------------------------------------------
# Who uses it
# --------------------------------------------------------------------------


class Source(MetadataPlugin):
    name = "source"
    label = "Source"


async def test_book_data_sources_go_this_way(internet, authority):
    internet.names["source.example"] = [PUBLIC]
    internet.names["router.lan"] = ["192.168.1.1"]

    def answer(request):
        match request.path:
            case "/away":
                return redirect("https://router.lan/")
            case "/busy":
                return reply(status="429 Too Many Requests")
            case "/bomb":
                return reply(packed(64 * MB), Content_Encoding="gzip")
        return reply(b"found")

    await internet.serve(PUBLIC, answer, tls=authority.server("source.example"))
    await internet.serve(
        "192.168.1.1", reply(b"router"), tls=authority.server("router.lan")
    )
    async with Source()._client({"User-Agent": "x"}) as client:
        assert (await client.get("https://source.example/")).text == "found"
        with pytest.raises(outbound.Blocked):
            await client.get("https://source.example/away")
        with pytest.raises(outbound.AnswerTooLarge):
            await client.get("https://source.example/bomb")
        with pytest.raises(RateLimitError):
            await client.get("https://source.example/busy")
        with pytest.raises(outbound.Blocked):
            await client.get("http://source.example/")
    assert set(internet.reached) == {PUBLIC}


async def test_a_source_at_home_goes_by_the_list(internet):
    internet.names["metadata.lan"] = ["192.168.1.20"]
    await internet.serve("192.168.1.20", reply(b"found"), port=5000)
    settings = {outbound.ALLOWLIST_SETTING: "metadata.lan"}
    async with Source(settings)._client() as client:
        assert (await client.get("http://metadata.lan:5000/")).text == "found"
    async with Source()._client() as client:
        with pytest.raises(outbound.Blocked):
            await client.get("http://metadata.lan:5000/")


def _png(width: int, height: int) -> bytes:
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("L", (width, height)).save(out, "PNG")
    return out.getvalue()


async def test_a_cover_is_fetched_this_way(internet, authority, monkeypatch, tmp_path):
    monkeypatch.setattr(
        storage, "COVER_URL_ALLOWED_HOSTS", frozenset({"covers.example"})
    )
    internet.names["covers.example"] = [PUBLIC]
    internet.names["images.example"] = [PUBLIC_2]
    internet.names["router.lan"] = ["192.168.1.1"]

    def answer(request):
        match request.path:
            # A source may keep its images elsewhere.
            case "/moved":
                return redirect("https://images.example/1")
            case "/lan":
                return redirect("https://router.lan/")
            case "/plain":
                return redirect("http://images.example/1")
            case "/huge":
                return reply(_png(8000, 8000), "image/png")
        return reply(b"", status="404 Not Found")

    await internet.serve(PUBLIC, answer, tls=authority.server("covers.example"))
    tls = authority.server("images.example")
    await internet.serve(PUBLIC_2, reply(_png(40, 60), "image/png"), tls=tls)
    await internet.serve(PUBLIC_2, reply(_png(40, 60), "image/png"))
    await internet.serve(
        "192.168.1.1",
        reply(_png(40, 60), "image/png"),
        tls=authority.server("router.lan"),
    )
    cover = tmp_path / "cover.jpg"
    nothing = Allowlist()

    def fetch(path, allowed=nothing):
        url = f"https://covers.example/{path}"
        return storage.download_cover(url, str(cover), allowed)

    assert await fetch("moved")
    cover.unlink()
    assert not await fetch("huge")
    for path, host in (("lan", "router.lan"), ("plain", "images.example")):
        with pytest.raises(outbound.Blocked) as blocked:
            await fetch(path)
        assert blocked.value.host == host
        assert not cover.exists()
    assert "192.168.1.1" not in internet.reached
    for path, host in (("lan", "router.lan"), ("plain", "images.example")):
        assert await fetch(path, Allowlist.parse(host))


async def test_an_ai_provider_may_be_at_home_but_has_limits(internet, monkeypatch):
    internet.names["ollama.lan"] = ["192.168.1.20"]
    monkeypatch.setattr(llm, "AI_MAX_BYTES", MB)

    def answer(request):
        if "bomb" in request.path:
            return reply(packed(64 * MB), Content_Encoding="gzip")
        return reply(
            b'{"choices": [{"message": {"content": "Hello"}}]}', "application/json"
        )

    await internet.serve("192.168.1.20", answer, port=11434)
    provider = llm.OpenAICompatibleProvider("", "m", "http://ollama.lan:11434/v1")
    assert (await provider.generate("Hi")).text == "Hello"
    bomb = llm.OpenAICompatibleProvider("", "m", "http://ollama.lan:11434/bomb")
    with pytest.raises(outbound.AnswerTooLarge):
        await bomb.generate("Hi")


async def test_an_ai_provider_is_reached_through_the_environments_proxy(
    internet, monkeypatch
):
    monkeypatch.setenv("HTTP_PROXY", "http://10.0.0.9:3128")
    await internet.serve("10.0.0.9", reply(b"by proxy"), port=3128)
    async with llm.ai_client() as client:
        assert (await client.get("http://ai.example/")).text == "by proxy"
