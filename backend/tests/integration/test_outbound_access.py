"""The list of hosts the server may reach at home, and what is told of a
host that is not on it."""

import io

import httpx
import pytest
from PIL import Image

import app.main  # noqa: F401 (reads the real sources before a test replaces them)
from app import outbound
from app.plugins.metadata import registry
from app.plugins.metadata.base import BookQuery, BookRecord, Clue, MetadataPlugin
from app.services import storage
from app.tasks.metadata import _run_fetch_book_metadata, _run_fetch_metadata_source
from tests.integration.util import create_library, upload_epub

pytestmark = pytest.mark.integration

OUTBOUND = "/api/admin/outbound"
ALLOWED = f"{OUTBOUND}/allowed"


class HomeSource(MetadataPlugin):
    """A source on the owner's NAS, as careless with errors as any."""

    name = "home"
    label = "Home Shelf"
    accepts = frozenset({Clue.TITLE, Clue.ISBN, Clue.URL})
    provides = frozenset({"title", "cover_url"})
    cover_hosts = frozenset({"metadata.lan"})
    url_prefix = "http://metadata.lan:5000/"
    id_pattern = r"^\d+$"
    id_hint = "1"

    async def _ask(self) -> BookRecord | None:
        try:
            async with self._client() as client:
                title = (await client.get("http://metadata.lan:5000/1")).text
        except Exception:
            return None
        return BookRecord(source_url="1", title=title)

    async def resolve(self, query: BookQuery) -> BookRecord | None:
        return await self._ask()

    async def candidates(self, query: BookQuery):
        await self._ask()
        return []


@pytest.fixture(autouse=True)
def home(monkeypatch):
    """A source, and covers, at home. Gives what was asked for there."""
    asked: list[str] = []
    out = io.BytesIO()
    Image.new("RGB", (4, 6), "teal").save(out, "PNG")

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        if request.url.path == "/cover.png":
            return httpx.Response(
                200, content=out.getvalue(), headers={"content-type": "image/png"}
            )
        return httpx.Response(200, text="Lamplighter's Almanac")

    async def lookup(host: str, port: int) -> list[str]:
        return ["192.168.1.20"]

    monkeypatch.setattr(outbound, "lookup", lookup)
    monkeypatch.setattr(
        outbound, "wire", lambda _proxy=None: httpx.MockTransport(answer)
    )
    monkeypatch.setattr(registry, "_cache", (HomeSource,))
    monkeypatch.setattr(storage, "COVER_URL_ALLOWED_HOSTS", {"metadata.lan"})
    return asked


async def _blocked(client) -> list[tuple]:
    noted = (await client.get(OUTBOUND)).json()["blocked"]
    return [
        (n["host"], n["reason"], [(w["kind"], w["name"]) for w in n["wanted_by"]])
        for n in noted
    ]


async def test_the_list_is_the_admins(admin_client, user_client):
    for call in (
        user_client.get(OUTBOUND),
        user_client.post(ALLOWED, json={"entry": "nas.lan"}),
        user_client.delete(ALLOWED, params={"entry": "nas.lan"}),
    ):
        assert (await call).status_code == 403

    for entry in ("NAS.lan", "192.168.1.9/24", "nas.lan"):
        response = await admin_client.post(ALLOWED, json={"entry": entry})
        assert response.status_code == 200
    assert response.json()["allowed"] == ["nas.lan", "192.168.1.0/24"]
    left = await admin_client.delete(ALLOWED, params={"entry": "192.168.1.0/24"})
    assert left.json()["allowed"] == ["nas.lan"]


@pytest.mark.parametrize(
    ("entry", "code"),
    [
        ("0.0.0.0/0", "allowlist_not_private"),
        ("169.254.169.254", "allowlist_never"),
        ("http://nas.lan:8083/", "allowlist_invalid"),
    ],
)
async def test_an_entry_is_checked(admin_client, entry, code):
    response = await admin_client.post(ALLOWED, json={"entry": entry})
    assert (response.status_code, response.json()["code"]) == (422, code)
    assert (await admin_client.get(OUTBOUND)).json()["allowed"] == []


async def test_the_other_settings_leave_the_list_alone(admin_client):
    await admin_client.post(ALLOWED, json={"entry": "nas.lan"})
    await admin_client.put(
        "/api/admin/settings",
        json={"timezone": "UTC", outbound.ALLOWLIST_SETTING: "0.0.0.0/0"},
    )
    assert (await admin_client.get(OUTBOUND)).json()["allowed"] == ["nas.lan"]


COVER = "http://metadata.lan:5000/cover.png"
TOLD = {"host": "metadata.lan", "reason": "private", "code": "outbound_blocked"}


async def test_a_physical_book_is_not_made_without_the_cover_asked_for(
    admin_client, home
):
    body = {
        "library_id": await create_library(admin_client),
        "title": "Tides",
        "cover_url": COVER,
    }
    refused = await admin_client.post("/api/books/physical", json=body)
    assert refused.status_code == 403
    assert refused.json().items() >= TOLD.items()
    assert (await admin_client.get("/api/books")).json()["total"] == 0
    assert await _blocked(admin_client) == [
        ("metadata.lan", "private", [("cover", None)])
    ]
    assert home == []

    # On the list, its host is reached, and over plain http.
    await admin_client.post(ALLOWED, json={"entry": "metadata.lan"})
    assert await _blocked(admin_client) == []
    made = await admin_client.post("/api/books/physical", json=body)
    assert made.status_code == 201
    cover = await admin_client.get(f"/api/books/{made.json()['id']}/cover")
    assert cover.status_code == 200


async def test_setting_a_cover_says_what_is_blocked(admin_client):
    book = await upload_epub(admin_client, await create_library(admin_client))
    path = f"/api/books/{book['id']}/cover"
    refused = await admin_client.put(path, json={"url": COVER})
    assert refused.status_code == 403
    assert refused.json().items() >= TOLD.items()


@pytest.mark.parametrize(
    "path", ["metadata-lookup?isbn=9780000000002", "metadata-search?title=Tides"]
)
async def test_a_source_that_was_not_asked_is_named(admin_client, path):
    found = (await admin_client.get(f"/api/books/{path}")).json()
    assert found.get("results", found.get("candidates")) == []
    assert found["blocked"] == [
        {
            "source": "home",
            "label": "Home Shelf",
            "host": "metadata.lan",
            "reason": "private",
        }
    ]
    assert await _blocked(admin_client) == [
        ("metadata.lan", "private", [("source", "Home Shelf")])
    ]


async def test_the_background_job_says_what_is_blocked(admin_client, monkeypatch):
    from app.tasks import metadata

    monkeypatch.setattr(metadata, "DELAY_BETWEEN_BOOKS", 0)
    book = await upload_epub(admin_client, await create_library(admin_client))

    async def shown() -> tuple:
        stats = (await admin_client.get("/api/metadata/sources/stats")).json()
        jobs = (await admin_client.get("/api/admin/jobs")).json()["jobs"]
        job = next(j for j in jobs if j["key"] == "metadata_backfill")
        source = stats["stats"]["home"]
        return (
            source["blocked"] and source["blocked"]["host"],
            [b["host"] for b in job["blocked_sources"]],
            source["books_found"],
            source["books_not_found"],
        )

    await _run_fetch_book_metadata(book["id"])
    # Not taken for a book the source does not have: that would be final.
    assert await shown() == ("metadata.lan", ["metadata.lan"], 0, 0)

    await admin_client.post(ALLOWED, json={"entry": "192.168.1.20"})
    assert (await shown())[:2] == (None, [])
    await _run_fetch_book_metadata(book["id"])
    assert await shown() == (None, [], 1, 0)

    # The same for one source asked again.
    await admin_client.delete(ALLOWED, params={"entry": "192.168.1.20"})
    await _run_fetch_metadata_source(book["id"], "home")
    assert await shown() == ("metadata.lan", ["metadata.lan"], 1, 0)


async def test_only_the_latest_hosts_are_kept(admin_client):
    from app.services import outbound_access

    for n in range(outbound_access._MOST_NOTES + 5):
        exc = outbound.Blocked(f"h{n}.lan", outbound.Reason.PRIVATE, ["10.0.0.1"])
        await outbound_access.note_blocked(exc, "catalog", "x")
    hosts = [host for host, *_ in await _blocked(admin_client)]
    assert len(hosts) == outbound_access._MOST_NOTES
    assert "h0.lan" not in hosts
