"""Server-side OPDS catalogs: admin-managed list, proxy, import."""

import base64
import io

import httpx
import pytest
from PIL import Image
from sqlalchemy import text

from app import outbound
from app.database import AsyncSessionLocal, engine
from tests.factories.comic import build_cbz
from tests.factories.epub import build_epub
from tests.factories.fb2 import build_fb2, zipped
from tests.integration.util import create_library

pytestmark = pytest.mark.integration

ROOT = "https://books.example.org/opds"
FEED = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Harbour Stacks</title></feed>"""
EPUB = build_epub(
    title="Lamplighter's Almanac",
    identifier="urn:uuid:5f8e2a70-0000-4000-8000-00000000cafe",
)


# What the hosts of these tests are called, and where they are.
ADDRESSES = {
    "books.example.org": "93.184.216.34",
    "moved.example.org": "93.184.216.35",
    "nas.lan": "192.168.1.10",
    "other-nas.lan": "192.168.1.11",
    "router.lan": "192.168.1.1",
    "cloud.example": "169.254.169.254",
}


@pytest.fixture(autouse=True)
def names(monkeypatch):
    known = dict(ADDRESSES)

    async def lookup(host: str, port: int) -> list[str]:
        if host not in known:
            raise httpx.ConnectError(f"No address found for {host}")
        return [known[host]]

    monkeypatch.setattr(outbound, "lookup", lookup)
    return known


@pytest.fixture
def upstream(monkeypatch):
    """Route the server's catalog fetches to an in-process fake catalog."""
    seen: list[httpx.Request] = []
    pool_in_use: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        # No database connection is held while waiting on the catalog.
        pool_in_use.append(engine.pool.checkedout())
        path = request.url.path
        if path == "/opds":
            return httpx.Response(302, headers={"location": "/opds/root"})
        if path == "/opds/root":
            return httpx.Response(
                200, text=FEED, headers={"content-type": "application/atom+xml"}
            )
        if path == "/admin":
            return httpx.Response(
                200, text="<html>settings</html>", headers={"content-type": "text/html"}
            )
        if path == "/covers/big.png":
            buf = io.BytesIO()
            Image.new("RGB", (1400, 2100), "teal").save(buf, "PNG")
            return httpx.Response(
                200, content=buf.getvalue(), headers={"content-type": "image/png"}
            )
        if path == "/covers/1.png":
            return httpx.Response(
                200, content=b"\x89PNG", headers={"content-type": "image/png"}
            )
        if path == "/elsewhere":
            return httpx.Response(
                302, headers={"location": "http://router.lan:8080/status"}
            )
        if path == "/download/1":
            return httpx.Response(
                200,
                content=EPUB,
                headers={
                    "content-type": "application/octet-stream",
                    "content-disposition": 'attachment; filename="almanac.epub"',
                },
            )
        if path == "/download/comic":
            return httpx.Response(
                200,
                content=build_cbz(2),
                headers={"content-type": "application/octet-stream"},
            )
        if path == "/download/lantern.fb2.zip":
            return httpx.Response(
                200,
                content=zipped(
                    {"lantern.fb2": build_fb2("<section><p>A.</p></section>")}
                ),
                headers={"content-type": "application/zip"},
            )
        return httpx.Response(404)

    monkeypatch.setattr(
        outbound, "wire", lambda _proxy=None: httpx.MockTransport(handler)
    )
    yield seen
    assert set(pool_in_use) <= {0}, pool_in_use


async def _add(client, **extra) -> dict:
    response = await client.post(
        "/api/opds-catalogs", json={"name": "Harbour Stacks", "url": ROOT, **extra}
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_only_admins_manage_catalogs(admin_client, user_client):
    denied = await user_client.post(
        "/api/opds-catalogs", json={"name": "x", "url": ROOT}
    )
    assert denied.status_code == 403

    catalog = await _add(admin_client, username="reader", password="s3cret")
    assert catalog["url"] == ROOT
    assert catalog["username"] == "reader"
    assert "password" not in catalog

    listed = (await user_client.get("/api/opds-catalogs")).json()
    assert [c["id"] for c in listed] == [catalog["id"]]
    assert listed[0]["username"] is None  # readers don't see the account
    assert listed[0]["has_credentials"] is True

    for call in (
        user_client.put(
            f"/api/opds-catalogs/{catalog['id']}", json={"name": "y", "url": ROOT}
        ),
        user_client.delete(f"/api/opds-catalogs/{catalog['id']}"),
    ):
        assert (await call).status_code == 403


async def test_update_keeps_the_password_unless_given(admin_client, upstream):
    catalog = await _add(admin_client, username="reader", password="s3cret")
    path = f"/api/opds-catalogs/{catalog['id']}"
    response = await admin_client.put(
        path, json={"name": "Renamed", "url": ROOT, "username": "reader"}
    )
    assert response.json()["name"] == "Renamed"

    await admin_client.get(f"{path}/feed")
    expected = "Basic " + base64.b64encode(b"reader:s3cret").decode()
    assert upstream[-1].headers["authorization"] == expected

    # No username means no credentials at all.
    await admin_client.put(path, json={"name": "Renamed", "url": ROOT})
    assert (await admin_client.get(path)).json()["has_credentials"] is False


async def test_urls_are_kept_as_entered(admin_client):
    # Some servers 403 without the trailing slash.
    catalog = await _add(admin_client, url=" https://books.example.org/g.opds/ ")
    assert catalog["url"] == "https://books.example.org/g.opds/"


async def test_rejects_non_http_urls(admin_client):
    response = await admin_client.post(
        "/api/opds-catalogs", json={"name": "x", "url": "file:///etc/passwd"}
    )
    assert response.status_code == 422


async def test_feed_proxy_returns_the_body_and_final_url(
    admin_client, user_client, upstream
):
    catalog = await _add(admin_client)
    response = await user_client.get(f"/api/opds-catalogs/{catalog['id']}/feed")
    assert response.status_code == 200, response.text
    assert response.json() == {"url": ROOT + "/root", "body": FEED}

    outside = await user_client.get(
        f"/api/opds-catalogs/{catalog['id']}/feed",
        params={"url": "http://169.254.169.254/latest/meta-data"},
    )
    assert outside.status_code == 403

    # Only feeds come back: the catalog's login may open more of its host.
    html = await user_client.get(
        f"/api/opds-catalogs/{catalog['id']}/feed",
        params={"url": "https://books.example.org/admin"},
    )
    assert html.status_code == 415
    assert html.json()["detail"] == "opds:parse"


async def test_image_proxy(admin_client, upstream):
    catalog = await _add(admin_client)
    response = await admin_client.get(
        f"/api/opds-catalogs/{catalog['id']}/image",
        params={"url": "https://books.example.org/covers/1.png"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    # A full-size cover comes back cut to the card size.
    big = await admin_client.get(
        f"/api/opds-catalogs/{catalog['id']}/image",
        params={"url": "https://books.example.org/covers/big.png"},
    )
    assert big.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(big.content)).size == (800, 1200)
    not_image = await admin_client.get(
        f"/api/opds-catalogs/{catalog['id']}/image", params={"url": ROOT + "/root"}
    )
    assert not_image.status_code == 415


# --------------------------------------------------------------------------
# The private network
# --------------------------------------------------------------------------

HOME = "http://nas.lan:8083/opds"
ALLOWED = "/api/admin/outbound/allowed"


async def test_a_private_catalog_is_saved_once_its_host_is_allowed(
    admin_client, user_client, upstream
):
    body = {"name": "Calibre at home", "url": HOME}
    asked = await admin_client.post("/api/opds-catalogs", json=body)
    assert asked.status_code == 409
    told = asked.json()
    assert (told["code"], told["host"], told["reason"]) == (
        "outbound_blocked",
        "nas.lan",
        "private",
    )
    assert (await admin_client.get("/api/opds-catalogs")).json() == []

    allowed = await admin_client.post(ALLOWED, json={"entry": told["host"]})
    assert allowed.json()["allowed"] == ["nas.lan"]
    catalog = await _add(admin_client, url=HOME)
    path = f"/api/opds-catalogs/{catalog['id']}"
    feed = await user_client.get(f"{path}/feed")
    assert feed.json() == {"url": HOME + "/root", "body": FEED}

    # Taken off the list, it is out of reach at once.
    await admin_client.delete(ALLOWED, params={"entry": "nas.lan"})
    seen = len(upstream)
    for client in (admin_client, user_client):
        for call in (f"{path}/feed", f"{path}/image?url={HOME}/1.png"):
            blocked = await client.get(call)
            assert blocked.status_code == 403
            assert blocked.json() == {
                "code": "outbound_blocked",
                "detail": "opds:blocked",
                "host": "nas.lan",
                "reason": "private",
                "redirected": False,
            }
    assert len(upstream) == seen
    noted = (await admin_client.get("/api/admin/outbound")).json()["blocked"]
    assert [(n["host"], n["wanted_by"]) for n in noted] == [
        ("nas.lan", [{"kind": "catalog", "name": "Harbour Stacks"}])
    ]


async def test_a_catalog_that_turned_private_is_blocked(admin_client, upstream, names):
    # Not to be found when it was saved, as an old one may be.
    del names["nas.lan"]
    catalog = await _add(admin_client, url=HOME)
    names["nas.lan"] = ADDRESSES["nas.lan"]
    path = f"/api/opds-catalogs/{catalog['id']}/feed"
    assert (await admin_client.get(path)).json()["reason"] == "private"
    await admin_client.post(ALLOWED, json={"entry": "192.168.1.0/24"})
    assert (await admin_client.get(path)).status_code == 200


async def test_some_addresses_cannot_be_allowed(admin_client):
    await admin_client.post(ALLOWED, json={"entry": "cloud.example"})
    response = await admin_client.post(
        "/api/opds-catalogs", json={"name": "x", "url": "http://cloud.example/opds"}
    )
    assert (response.status_code, response.json()["reason"]) == (409, "never")


@pytest.mark.parametrize("home", [False, True])
async def test_a_redirect_into_the_private_network_is_refused(
    admin_client, user_client, upstream, home
):
    if home:
        await admin_client.post(ALLOWED, json={"entry": "nas.lan"})
    catalog = await _add(admin_client, **({"url": HOME} if home else {}))
    base = "http://nas.lan:8083" if home else "https://books.example.org"
    path = f"/api/opds-catalogs/{catalog['id']}/feed"
    params = {"url": f"{base}/elsewhere"}
    # An admin is told where it led; a reader is not.
    for client, host in ((admin_client, "router.lan"), (user_client, None)):
        response = await client.get(path, params=params)
        told = response.json()
        assert response.status_code == 403
        assert (told["redirected"], told.get("host")) == (True, host)
        assert host or "router" not in response.text
    assert len(upstream) == 2


# --------------------------------------------------------------------------
# The account
# --------------------------------------------------------------------------


async def test_another_address_asks_for_the_password_again(admin_client, upstream):
    catalog = await _add(admin_client, username="reader", password="s3cret")
    path = f"/api/opds-catalogs/{catalog['id']}"
    body = {"name": "x", "username": "reader"}
    for url in (
        "https://moved.example.org/opds",
        "https://books.example.org:8443/opds",
        "http://books.example.org/opds",
    ):
        refused = await admin_client.put(path, json={**body, "url": url})
        assert refused.status_code == 400
        assert refused.json()["code"] == "opds_password_again"
    assert (await admin_client.get(path)).json()["url"] == ROOT

    moved = {**body, "url": "https://moved.example.org/opds", "password": "new"}
    assert (await admin_client.put(path, json=moved)).status_code == 200
    await admin_client.get(f"{path}/feed")
    expected = "Basic " + base64.b64encode(b"reader:new").decode()
    assert upstream[-1].headers["authorization"] == expected


async def test_an_account_typed_into_the_url_is_not_shown(
    admin_client, user_client, upstream
):
    catalog = await _add(
        admin_client, url="https://ann%40home:hush%21@books.example.org/opds"
    )
    assert (catalog["url"], catalog["username"]) == (ROOT, "ann@home")
    path = f"/api/opds-catalogs/{catalog['id']}"
    for call in ("/api/opds-catalogs", path, f"{path}/feed"):
        assert "hush" not in (await user_client.get(call)).text
    expected = "Basic " + base64.b64encode(b"ann@home:hush!").decode()
    assert upstream[-1].headers["authorization"] == expected


async def test_an_account_stored_in_a_url_is_not_shown_either(
    admin_client, user_client, upstream
):
    """As catalogs were saved before."""
    catalog = await _add(admin_client)
    async with AsyncSessionLocal() as db:
        await db.execute(
            text(
                "UPDATE opds_catalogs"
                " SET url = 'https://ann:p%40ss@books.example.org/opds'"
            )
        )
        await db.commit()
    path = f"/api/opds-catalogs/{catalog['id']}"
    shown = (await user_client.get(path)).json()
    assert (shown["url"], shown["username"], shown["has_credentials"]) == (
        ROOT,
        None,
        True,
    )
    for call in ("/api/opds-catalogs", f"{path}/feed"):
        assert "ss@" not in (await user_client.get(call)).text
    expected = "Basic " + base64.b64encode(b"ann:p@ss").decode()
    assert upstream[-1].headers["authorization"] == expected

    # Saving it as shown keeps the account.
    body = {"name": "x", "url": ROOT, "username": "ann"}
    assert (await admin_client.put(path, json=body)).status_code == 200
    await admin_client.get(f"{path}/feed")
    assert upstream[-1].headers["authorization"] == expected


# --------------------------------------------------------------------------
# Import
# --------------------------------------------------------------------------


async def test_import_adds_the_book_once(admin_client, upstream):
    catalog = await _add(admin_client)
    library_id = await create_library(admin_client, "OPDS Imports")
    body = {
        "url": "https://books.example.org/download/1",
        "library_id": library_id,
        "title": "Lamplighter's Almanac",
        "type": "application/epub+zip",
    }
    path = f"/api/opds-catalogs/{catalog['id']}/import"

    first = await admin_client.post(path, json=body)
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "imported"
    book = first.json()["book"]
    assert book["format"] == "epub"

    again = await admin_client.post(path, json=body)
    assert again.json() == {"status": "duplicate", "book": again.json()["book"]}
    assert again.json()["book"]["id"] == book["id"]


@pytest.mark.parametrize(
    ("declared", "extension"),
    [
        ("application/vnd.comicbook+zip", "cbz"),
        ("application/x-cbz", "cbz"),
        ("application/vnd.comicbook-rar", "cbr"),
        ("application/x-cbr", "cbr"),
        ("application/x-cb7", "cb7"),
        ("application/x-7z-compressed", "cb7"),
    ],
)
async def test_a_comic_is_known_by_the_type_the_feed_declares(
    admin_client, upstream, declared, extension
):
    catalog = await _add(admin_client)
    response = await admin_client.post(
        f"/api/opds-catalogs/{catalog['id']}/import",
        json={
            "url": "https://books.example.org/download/comic",
            "library_id": await create_library(admin_client),
            "title": "Harbour Crane Comics 3",
            "type": declared,
        },
    )
    assert response.status_code == 200, response.text
    book = response.json()["book"]
    assert book["format"] == extension
    assert book["epub_title"] == "Harbour Crane Comics 3"


@pytest.mark.parametrize("declared", ["application/fb2+zip", None])
async def test_a_zipped_fb2_is_known_by_its_type_or_its_name(
    admin_client, upstream, declared
):
    catalog = await _add(admin_client)
    response = await admin_client.post(
        f"/api/opds-catalogs/{catalog['id']}/import",
        json={
            "url": "https://books.example.org/download/lantern.fb2.zip",
            "library_id": await create_library(admin_client),
            "title": "Lantern",
            "type": declared,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["book"]["format"] == "fb2"


async def test_import_needs_upload_permission(admin_client, user_client, upstream):
    catalog = await _add(admin_client)
    library_id = await create_library(admin_client, "OPDS Imports")
    response = await user_client.post(
        f"/api/opds-catalogs/{catalog['id']}/import",
        json={"url": ROOT + "/download/1", "library_id": library_id},
    )
    assert response.status_code == 403
