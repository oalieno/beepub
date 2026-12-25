"""CBZ, CBR and CB7 upload: packed into a pre-paginated EPUB at ingest,
classified an image book on the spot, source kept for download, pages
served in order."""

import zipfile
from io import BytesIO

import pytest

from tests.factories.archives import PACKERS, pack_rar4, pack_rar5
from tests.factories.comic import (
    LANDSCAPE,
    PORTRAIT,
    build_cbz,
    comic_files,
    comic_info_xml,
)
from tests.integration.util import create_library, stored_files

MANGA = comic_files(
    [PORTRAIT, PORTRAIT, LANDSCAPE, PORTRAIT],
    comic_info=comic_info_xml(
        title="月台小提琴手 第1話",
        series="月台小提琴手",
        number="1",
        writer="周霜",
        manga="YesAndRightToLeft",
    ),
)


@pytest.fixture
async def library_id(admin_client) -> str:
    return await create_library(admin_client)


async def upload(client, library_id: str, data: bytes, name: str):
    return await client.post(
        "/api/books",
        files={"file": (name, data, "application/octet-stream")},
        data={"library_id": library_id},
    )


# A file is often not what its extension says: a .cbr that is a ZIP above all.
@pytest.mark.parametrize("extension", ["cbz", "cbr", "cb7"])
@pytest.mark.parametrize("kind", PACKERS)
async def test_a_comic_becomes_an_image_book_with_pages(
    admin_client, library_id, extension, kind
):
    archive = PACKERS[kind](MANGA)
    response = await upload(admin_client, library_id, archive, f"violin.{extension}")
    assert response.status_code == 201, response.text
    book = response.json()
    assert book["format"] == extension
    assert book["epub_title"] == "月台小提琴手 第1話"
    assert book["epub_authors"] == ["周霜"]
    assert book["epub_series"] == "月台小提琴手"
    assert book["is_image_book"] is True
    assert book["cover_path"] is not None

    response = await admin_client.get(f"/api/books/{book['id']}/file")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/epub+zip"
    with zipfile.ZipFile(BytesIO(response.content)) as zf:
        opf = zf.read("OEBPS/content.opf").decode()
    assert "pre-paginated" in opf

    response = await admin_client.get(f"/api/books/{book['id']}/pages")
    assert response.status_code == 200
    manifest = response.json()
    assert manifest["layout"] == "pre-paginated"
    assert manifest["direction"] == "rtl"
    assert [p["image"] for p in manifest["pages"]] == [
        f"OEBPS/images/{i:04d}.jpg" for i in range(1, 5)
    ]
    assert (manifest["pages"][2]["width"], manifest["pages"][2]["height"]) == LANDSCAPE
    etag = response.headers["etag"]
    response = await admin_client.get(
        f"/api/books/{book['id']}/pages", headers={"If-None-Match": etag}
    )
    assert response.status_code == 304

    # The page images stream through the same content route the reader uses.
    response = await admin_client.get(
        f"/api/books/{book['id']}/content/{manifest['pages'][0]['image']}"
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"

    response = await admin_client.get(f"/api/books/{book['id']}/original")
    assert response.status_code == 200
    assert response.content == archive
    assert response.headers["content-disposition"].endswith(f".{extension}")

    # Not a TXT: no zh conversion offered.
    response = await admin_client.post(
        f"/api/books/{book['id']}/zh-conversion", json={"mode": "s2tw"}
    )
    assert response.status_code == 409


async def test_a_text_epub_reports_a_reflowable_manifest(admin_client, library_id):
    from tests.factories.epub import build_epub

    response = await admin_client.post(
        "/api/books",
        files={"file": ("book.epub", build_epub(), "application/epub+zip")},
        data={"library_id": library_id},
    )
    assert response.status_code == 201
    response = await admin_client.get(f"/api/books/{response.json()['id']}/pages")
    assert response.status_code == 200
    manifest = response.json()
    assert manifest["layout"] == "reflowable"
    assert all(p["image"] is None for p in manifest["pages"])


@pytest.mark.parametrize("extension", ["cbz", "cbr", "cb7"])
async def test_an_untitled_comic_is_named_by_its_file(
    admin_client, library_id, extension
):
    name = f"霧港夜航 Vol. 2.{extension}"
    response = await upload(admin_client, library_id, build_cbz(1), name)
    assert response.status_code == 201, response.text
    assert response.json()["epub_title"] == "霧港夜航 Vol. 2"


PAGES = comic_files(3)
UNREADABLE = "The archive is damaged or not supported"


@pytest.mark.parametrize(
    ("name", "data", "detail"),
    [
        ("junk.cbz", b"not a zip", "The file is damaged, or of another format"),
        ("junk.cbr", b"not a rar", "The file is damaged, or of another format"),
        ("junk.cb7", b"not a 7z", "The file is damaged, or of another format"),
        ("a.cbz", build_cbz(0, extra={"a.txt": b"x"}), "The archive has no images"),
        ("a.cbr", pack_rar5({"a.txt": b"x"}), "The archive has no images"),
        ("a.cbr", pack_rar4(PAGES, encrypted=True), "The archive is encrypted"),
        ("a.cbr", pack_rar5(PAGES, encrypted=True), "The archive is encrypted"),
        ("a.cbr", pack_rar5(PAGES, split=True), "The archive is one part of several"),
        (
            "a.cbr",
            pack_rar4(PAGES, solid=True),
            "Solid RAR4 archives are not supported",
        ),
        *(
            (f"cut-{kind}.cbr", (whole := pack(PAGES))[: len(whole) // 2], UNREADABLE)
            for kind, pack in PACKERS.items()
        ),
    ],
)
async def test_a_bad_comic_is_refused_and_leaves_nothing(
    admin_client, library_id, name, data, detail
):
    before = stored_files()
    response = await upload(admin_client, library_id, data, name)
    assert response.status_code == 400
    assert response.json()["detail"] == detail
    assert stored_files() == before
    response = await admin_client.get("/api/books")
    assert response.json()["total"] == 0


async def test_another_comic_format_is_not_taken(admin_client, library_id):
    response = await upload(admin_client, library_id, build_cbz(1), "comic.cbt")
    assert response.status_code == 400
    assert response.json()["code"] == "upload_format"
