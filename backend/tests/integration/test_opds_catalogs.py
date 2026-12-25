"""Server-side OPDS catalogs: admin-managed list, proxy, import."""

import base64
import io

import httpx
import pytest
from PIL import Image

from app.database import engine
from app.routers import opds_catalogs
from app.services.opds_fetch import OpdsFetcher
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

    class Fetcher(OpdsFetcher):
        def __init__(self, url, creds, block, transport=None):
            super().__init__(url, creds, block, httpx.MockTransport(handler))

    monkeypatch.setattr(opds_catalogs, "OpdsFetcher", Fetcher)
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
