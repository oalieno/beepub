"""FB2 upload: converted to an EPUB at ingest, source kept for download."""

import pytest

from tests.factories.fb2 import LONG_TEXT, build_fb2, picture, zipped
from tests.integration.util import create_library, stored_files

FB2 = build_fb2(
    f"<section><title><p>Лампа</p></title>{LONG_TEXT}</section>",
    title_info="<author><nickname>Нина Ветрова</nickname></author>"
    "<book-title>Маяк на краю карты</book-title><lang>ru</lang>"
    '<coverpage><image l:href="#cover.png"/></coverpage>',
    pictures={"cover.png": picture()},
)


@pytest.fixture
async def library_id(admin_client) -> str:
    return await create_library(admin_client)


async def _upload(client, library_id: str, data: bytes, name: str):
    return await client.post(
        "/api/books",
        files={"file": (name, data, "application/octet-stream")},
        data={"library_id": library_id},
    )


@pytest.mark.parametrize(
    ("data", "name", "kept_as"),
    [
        (FB2, "lamp.fb2", ".fb2"),
        (zipped({"lamp.fb2": FB2}), "lamp.fb2.zip", ".fbz"),
        (zipped({"lamp.fb2": FB2}), "lamp.fbz", ".fbz"),
    ],
    ids=["plain", "fb2.zip", "fbz"],
)
async def test_an_fb2_becomes_an_epub(admin_client, library_id, data, name, kept_as):
    response = await _upload(admin_client, library_id, data, name)
    assert response.status_code == 201, response.text
    book = response.json()
    assert book["format"] == "fb2"
    assert book["epub_title"] == "Маяк на краю карты"
    assert book["epub_authors"] == ["Нина Ветрова"]
    assert book["epub_language"] == "ru"
    assert book["cover_path"] is not None

    file = await admin_client.get(f"/api/books/{book['id']}/file")
    assert file.headers["content-type"] == "application/epub+zip"
    original = await admin_client.get(f"/api/books/{book['id']}/original")
    assert original.content == data
    assert original.headers["content-disposition"].endswith(kept_as)

    listed = await admin_client.get("/api/books", params={"format": "fb2"})
    assert listed.json()["total"] == 1


@pytest.mark.parametrize(
    ("data", "name", "said"),
    [
        (b"<html>no book</html>", "a.fb2", "This is not an FB2 book"),
        (
            zipped({"a.fb2": FB2, "b.fb2": FB2}),
            "a.fb2.zip",
            "The archive has more than one book in it",
        ),
    ],
)
async def test_what_is_no_fb2_is_refused(admin_client, library_id, data, name, said):
    before = stored_files()
    response = await _upload(admin_client, library_id, data, name)
    assert response.status_code == 400
    assert response.json()["detail"] == said
    assert stored_files() == before
