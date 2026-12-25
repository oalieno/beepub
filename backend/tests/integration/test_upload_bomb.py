"""An upload built to unpack without end is refused before it is unpacked."""

import pytest

from app.services import archive_limits
from tests.factories.archives import pack_7z, pack_rar5, pack_zip
from tests.integration.util import create_library, stored_files, upload_epub

pytestmark = pytest.mark.integration

MB = 1024 * 1024
# (They pack to almost nothing.)
ZEROS = {"OEBPS/chapter.xhtml": bytes(16 * MB)}


@pytest.mark.parametrize(
    ("name", "bomb"),
    [
        ("book.epub", pack_zip(ZEROS)),
        ("book.cbz", pack_zip(ZEROS)),
        ("book.cb7", pack_7z(ZEROS)),
        # (No RAR here is compressed: one that only says how large it gets.)
        ("book.cbr", pack_rar5({"1.jpg": b"page"}, declared={"1.jpg": 16 * MB})),
    ],
)
async def test_an_archive_that_unpacks_too_large_is_refused(
    admin_client, monkeypatch, name, bomb
):
    library_id = await create_library(admin_client)
    # (The real limits are gigabytes; the rule is the same at 8 MB.)
    monkeypatch.setattr(archive_limits, "MAX_UNPACKED_SIZE", 8 * MB)
    before = stored_files()
    assert len(bomb) < 64 * 1024

    response = await admin_client.post(
        "/api/books",
        files={"file": (name, bomb, "application/zip")},
        data={"library_id": library_id},
    )

    assert response.status_code == 413, response.text
    assert stored_files() == before  # nothing of it is kept


async def test_an_ordinary_book_is_not(admin_client, monkeypatch):
    library_id = await create_library(admin_client)
    monkeypatch.setattr(archive_limits, "MAX_UNPACKED_SIZE", 8 * MB)
    book = await upload_epub(admin_client, library_id)
    assert book["id"]
