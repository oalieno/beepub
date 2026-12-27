"""Simplified-to-Traditional conversion of uploaded books: detected at
upload and asked about, never done unasked; done from the book page,
highlights included, by an admin or by whoever added the book."""

import zipfile
from contextlib import asynccontextmanager
from io import BytesIO

import pytest

from tests.factories.epub import build_epub
from tests.integration.conftest import _api_client
from tests.integration.util import create_library

SIMPLIFIED_EPUB = build_epub(
    title="雾港夜航",
    authors=("陈默",),
    language="zh-CN",
    chapters=[
        ("序", ["没有灯的船在雾里等潮。" * 3]),
        ("第一章", ["他剪了头发，用U盘拷了视频。缆绳解开的时候，软件工程师上了船。"]),
    ],
)
TRADITIONAL_EPUB = build_epub(
    title="潮汐鐘樓手記",
    language="zh",
    chapters=[("第一章", ["退潮之後，沙灘上留著昨夜的腳印。" * 3])],
)


@pytest.fixture
async def library_id(admin_client) -> str:
    return await create_library(admin_client)


async def _upload(client, library_id: str, data: bytes, name="book.epub") -> dict:
    response = await client.post(
        "/api/books",
        files={"file": (name, data, "application/epub+zip")},
        data={"library_id": library_id},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _chapter(client, book_id: str, name="OEBPS/chapter2.xhtml") -> str:
    response = await client.get(f"/api/books/{book_id}/file")
    assert response.status_code == 200
    with zipfile.ZipFile(BytesIO(response.content)) as zf:
        return zf.read(name).decode()


async def test_simplified_upload_is_reported_not_converted(admin_client, library_id):
    book = await _upload(admin_client, library_id, SIMPLIFIED_EPUB)
    assert book["zh_simplified"] is True
    assert book["has_original"] is False
    assert book["epub_title"] == "雾港夜航"
    assert "缆绳" in await _chapter(admin_client, book["id"])
    # Only the upload response carries the flag.
    response = await admin_client.get(f"/api/books/{book['id']}")
    assert response.json()["zh_simplified"] is False


async def test_traditional_upload_is_not_reported(admin_client, library_id):
    book = await _upload(admin_client, library_id, TRADITIONAL_EPUB)
    assert book["zh_simplified"] is False


async def test_conversion_carries_highlights_along(admin_client, library_id):
    book = await _upload(admin_client, library_id, SIMPLIFIED_EPUB)
    book_id = book["id"]
    # A highlight that starts halfway into 头发 and ends inside 视频.
    response = await admin_client.post(
        f"/api/books/{book_id}/highlights",
        json={
            "cfi_range": "epubcfi(/6/4!/4/4,/1:4,/1:13)",
            "text": "发，用U盘拷了视",
            "prefix": "他剪了头",
            "suffix": "频。缆绳解开的时候",
            "section_index": 1,
            "note": "头发这段",
        },
    )
    assert response.status_code in (200, 201), response.text
    highlight_id = response.json()["id"]

    response = await admin_client.get(f"/api/books/{book_id}/zh-conversion")
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["highlights"] == 1
    # The sample is the sentence the phrase option changes too.
    segments = preview["segments"]
    assert "".join(s["before"] for s in segments) == "他剪了头发，用U盘拷了视频。"
    assert "".join(s["phrases"] for s in segments) == "他剪了頭髮，用隨身碟拷了影片。"

    response = await admin_client.post(
        f"/api/books/{book_id}/zh-conversion", json={"mode": "s2twp"}
    )
    assert response.status_code == 200, response.text
    converted = response.json()
    assert converted["epub_language"] == "zh-TW"
    assert converted["has_original"] is True

    chapter = await _chapter(admin_client, book_id)
    assert "他剪了頭髮，用隨身碟拷了影片。" in chapter
    highlights = (await admin_client.get(f"/api/books/{book_id}/highlights")).json()
    (highlight,) = [h for h in highlights if h["id"] == highlight_id]
    assert highlight["text"] == "髮，用隨身碟拷了影"
    assert highlight["text"] in chapter
    assert highlight["prefix"].endswith("他剪了頭")
    assert highlight["suffix"].startswith("片。纜繩")
    assert highlight["note"] == "头发这段"  # the reader's own words stay

    # The upload is kept as it was; a book already Traditional is left be.
    response = await admin_client.get(f"/api/books/{book_id}/original")
    assert response.content == SIMPLIFIED_EPUB
    response = await admin_client.get(f"/api/books/{book_id}/zh-conversion")
    assert response.json()["segments"] is None
    response = await admin_client.post(
        f"/api/books/{book_id}/zh-conversion", json={"mode": "s2twp"}
    )
    assert response.json()["file_size"] == converted["file_size"]


async def test_character_conversion_can_be_followed_by_phrases(
    admin_client, library_id
):
    book = await _upload(admin_client, library_id, SIMPLIFIED_EPUB)
    await admin_client.post(
        f"/api/books/{book['id']}/zh-conversion", json={"mode": "s2tw"}
    )
    assert "軟件工程師" in await _chapter(admin_client, book["id"])
    await admin_client.post(
        f"/api/books/{book['id']}/zh-conversion", json={"mode": "s2twp"}
    )
    assert "軟體工程師" in await _chapter(admin_client, book["id"])
    # The kept copy is still the upload, not the first conversion.
    response = await admin_client.get(f"/api/books/{book['id']}/original")
    assert response.content == SIMPLIFIED_EPUB


async def test_upload_language_is_read_from_the_text(admin_client, library_id):
    epub = build_epub(
        title="潮汐鐘樓手記",
        language="en",
        chapters=[("第一章", ["退潮之後，沙灘上留著昨夜的腳印與鐘聲。" * 20])],
    )
    book = await _upload(admin_client, library_id, epub)
    assert book["epub_language"] == "zh-TW"


async def test_conversion_drops_the_text_extracted_from_the_old_file(
    admin_client, library_id
):
    """Search, the companion's quotes and the summaries are made from the
    extracted text: after a conversion it is extracted again, not kept in
    the script the book no longer has."""
    from sqlalchemy import func, select

    from app.database import AsyncSessionLocal
    from app.models.book_text import BookTextChunk
    from app.tasks.text_extract import _run_extract_book_text

    book = await _upload(admin_client, library_id, SIMPLIFIED_EPUB)
    await _run_extract_book_text(book["id"])

    async def chunks() -> int:
        async with AsyncSessionLocal() as db:
            return await db.scalar(
                select(func.count())
                .select_from(BookTextChunk)
                .where(BookTextChunk.book_id == book["id"])
            )

    assert await chunks() > 0

    response = await admin_client.post(
        f"/api/books/{book['id']}/zh-conversion", json={"mode": "s2twp"}
    )
    assert response.status_code == 200, response.text
    assert await chunks() == 0

    # Extracted anew, it is the converted text.
    await _run_extract_book_text(book["id"])
    async with AsyncSessionLocal() as db:
        text = "".join(
            (
                await db.scalars(
                    select(BookTextChunk.text).where(
                        BookTextChunk.book_id == book["id"]
                    )
                )
            ).all()
        )
    assert "頭髮" in text and "头发" not in text


@asynccontextmanager
async def _signed_in(admin_client, username: str, *, can_upload: bool = True):
    """A new account and a client signed in to it, as ``(client, id)``."""
    credentials = {"username": username, "password": f"{username}-password-123"}
    response = await admin_client.post("/api/admin/users", json=credentials)
    assert response.status_code == 201, response.text
    user_id = response.json()["id"]
    await _permit(admin_client, user_id, can_upload=can_upload)
    async with _api_client() as client:
        response = await client.post("/api/auth/login", data=credentials)
        assert response.status_code == 200, response.text
        yield client, user_id


async def _permit(admin_client, user_id: str, *, can_upload: bool) -> None:
    response = await admin_client.put(
        f"/api/admin/users/{user_id}/permissions", json={"can_upload": can_upload}
    )
    assert response.status_code == 200, response.text


async def _ask(client, book_id: str) -> list:
    """The answers to a preview and to a conversion."""
    path = f"/api/books/{book_id}/zh-conversion"
    return [await client.get(path), await client.post(path, json={"mode": "s2twp"})]


async def _assert_refused(client, book_id: str) -> None:
    for response in await _ask(client, book_id):
        assert response.status_code == 403, response.text
        assert response.json()["code"] == "conversion_not_allowed"


async def _assert_converted(client, book_id: str) -> None:
    preview, converted = await _ask(client, book_id)
    assert preview.status_code == 200, preview.text
    assert converted.status_code == 200, converted.text
    assert converted.json()["epub_language"] == "zh-TW"


async def test_another_uploader_cannot_convert_the_book(admin_client, library_id):
    """The file is everyone's: converting it rewrites it, and the
    highlights of every reader in it."""
    async with (
        _signed_in(admin_client, "adder") as (adder, _),
        _signed_in(admin_client, "uploader") as (uploader, _),
    ):
        book_id = (await _upload(adder, library_id, SIMPLIFIED_EPUB))["id"]
        response = await adder.post(
            f"/api/books/{book_id}/highlights",
            json={
                "cfi_range": "epubcfi(/6/4!/4/4,/1:4,/1:13)",
                "text": "发，用U盘拷了视",
                "prefix": "他剪了头",
                "suffix": "频。缆绳解开的时候",
                "section_index": 1,
            },
        )
        assert response.status_code == 201, response.text

        await _assert_refused(uploader, book_id)
        assert "缆绳" in await _chapter(admin_client, book_id)
        (highlight,) = (await adder.get(f"/api/books/{book_id}/highlights")).json()
        assert highlight["text"] == "发，用U盘拷了视"


async def test_whoever_added_the_book_converts_it(admin_client, library_id):
    async with _signed_in(admin_client, "adder") as (adder, _):
        book = await _upload(adder, library_id, SIMPLIFIED_EPUB)
        await _assert_converted(adder, book["id"])


async def test_a_book_an_admin_moved_is_still_its_uploaders(admin_client, library_id):
    """Moving it changes where it is, not who added it."""
    async with (
        _signed_in(admin_client, "adder") as (adder, _),
        _signed_in(admin_client, "uploader") as (uploader, _),
    ):
        book_id = (await _upload(adder, library_id, SIMPLIFIED_EPUB))["id"]
        moved = await admin_client.put(
            f"/api/books/{book_id}/library",
            json={"library_id": await create_library(admin_client, "Elsewhere")},
        )
        assert moved.json() == {"status": "moved"}, moved.text

        for reader, may in ((adder, True), (uploader, False)):
            page = (await reader.get(f"/api/books/{book_id}")).json()
            assert page["can_convert_zh"] is may
        await _assert_refused(uploader, book_id)
        await _assert_converted(adder, book_id)


async def test_an_admin_converts_a_book_someone_else_added(admin_client, library_id):
    async with _signed_in(admin_client, "adder") as (adder, _):
        book = await _upload(adder, library_id, SIMPLIFIED_EPUB)
    await _assert_converted(admin_client, book["id"])


async def test_a_reader_who_may_not_upload_cannot_convert(admin_client, library_id):
    book = await _upload(admin_client, library_id, SIMPLIFIED_EPUB)
    async with _signed_in(admin_client, "reader", can_upload=False) as (reader, _):
        for response in await _ask(reader, book["id"]):
            assert response.status_code == 403, response.text


async def test_having_added_the_book_is_not_enough_by_itself(admin_client, library_id):
    """The upload permission and access to the library are asked for still."""
    async with _signed_in(admin_client, "adder") as (adder, adder_id):
        book = await _upload(adder, library_id, SIMPLIFIED_EPUB)
        await _permit(admin_client, adder_id, can_upload=False)
        for response in await _ask(adder, book["id"]):
            assert response.status_code == 403, response.text
            assert response.json()["detail"] == "Upload permission required"

        await _permit(admin_client, adder_id, can_upload=True)
        response = await admin_client.put(
            f"/api/admin/users/{adder_id}/library-access",
            json={"excluded_library_ids": [library_id]},
        )
        assert response.status_code == 200, response.text
        for response in await _ask(adder, book["id"]):
            assert response.status_code == 403, response.text
            assert response.json()["code"] == "access_denied"


async def test_a_book_whose_adder_is_gone_is_for_an_admin(admin_client, library_id):
    async with _signed_in(admin_client, "adder") as (adder, adder_id):
        book = await _upload(adder, library_id, SIMPLIFIED_EPUB)
    response = await admin_client.delete(f"/api/admin/users/{adder_id}")
    assert response.status_code == 204, response.text

    async with _signed_in(admin_client, "uploader") as (uploader, _):
        await _assert_refused(uploader, book["id"])
    await _assert_converted(admin_client, book["id"])


async def test_a_book_says_whether_this_user_may_convert_it(admin_client, library_id):
    """What the interface offers the conversion by: the same on the book's
    page and in the lists."""

    async def said(client, book_id: str) -> set[bool]:
        page = (await client.get(f"/api/books/{book_id}")).json()
        listed = (await client.get("/api/books")).json()["items"]
        grouped = (await client.get("/api/books/grouped")).json()["items"]
        books = [page, *listed, *(item["book"] for item in grouped if item["book"])]
        answers = [b["can_convert_zh"] for b in books if b["id"] == book_id]
        assert len(answers) == 3
        return set(answers)

    async with (
        _signed_in(admin_client, "adder") as (adder, adder_id),
        _signed_in(admin_client, "reader", can_upload=False) as (reader, _),
    ):
        own = (await _upload(adder, library_id, SIMPLIFIED_EPUB))["id"]
        admins = (await _upload(admin_client, library_id, TRADITIONAL_EPUB))["id"]

        assert await said(adder, own) == {True}
        assert await said(adder, admins) == {False}
        assert await said(admin_client, own) == {True}
        assert await said(admin_client, admins) == {True}
        assert await said(reader, own) == {False}

        await _permit(admin_client, adder_id, can_upload=False)
        assert await said(adder, own) == {False}
