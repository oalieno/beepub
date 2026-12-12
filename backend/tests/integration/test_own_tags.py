"""One list of tags per book: automatic until the owner edits it, theirs
from then on — none at all if they want none — and automatic again when
they say so."""

import uuid

import pytest
from sqlalchemy import select, update

from app.database import AsyncSessionLocal
from app.models.book import Book, ExternalMetadata
from app.models.tag import BookTag, TagSource
from app.services.job_queue import _missing_filters
from app.services.tag_mapping import generate_tags_from_metadata
from app.services.tags import save_ai_tags
from tests.integration.util import create_library

pytestmark = pytest.mark.integration


async def _book(client, title: str, store_tags: list[str]) -> str:
    """A book a store has given tags to, mapped as the fetch task does."""
    library_id = await create_library(client, "Own Tags Shelf")
    response = await client.post(
        "/api/books/physical", json={"library_id": library_id, "title": title}
    )
    assert response.status_code == 201, response.text
    book_id = response.json()["id"]
    async with AsyncSessionLocal() as db:
        db.add(
            ExternalMetadata(
                book_id=uuid.UUID(book_id),
                source="readmoo",
                record={"tags": store_tags},
            )
        )
        await db.flush()
        await generate_tags_from_metadata(db, uuid.UUID(book_id))
        await db.commit()
    return book_id


async def _curated(client, book_id: str) -> set[str]:
    book = (await client.get(f"/api/books/{book_id}")).json()
    return {t["tag"] for t in book["book_tags"]}


async def _fetch_again(book_id: str) -> None:
    async with AsyncSessionLocal() as db:
        await generate_tags_from_metadata(db, uuid.UUID(book_id))
        await save_ai_tags(
            db,
            uuid.UUID(book_id),
            [{"tag": "horror", "category": "genre", "confidence": 0.9}],
        )
        await db.commit()


async def _put(client, book_id: str, tags: list[str] | None) -> dict:
    response = await client.put(f"/api/books/{book_id}/metadata", json={"tags": tags})
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_wrong_tag_taken_off_stays_off(admin_client):
    book_id = await _book(admin_client, "霧中燈塔", ["恐怖", "科幻"])
    assert await _curated(admin_client, book_id) == {"horror", "science fiction"}

    saved = await _put(admin_client, book_id, ["科幻", "讀書會選書"])
    assert saved["tags"] == ["科幻", "讀書會選書"]
    assert [(t["tag"], t["source"]) for t in saved["book_tags"]] == [
        ("science fiction", "manual")
    ]

    # Neither a new fetch nor the AI job brings it back.
    await _fetch_again(book_id)
    assert await _curated(admin_client, book_id) == {"science fiction"}

    # The filters follow the owner's list, curated tags and their own.
    for tag, found in (("horror", 0), ("science fiction", 1), ("讀書會選書", 1)):
        listed = await admin_client.get("/api/books", params={"tag": tag})
        assert [b["id"] for b in listed.json()["items"]].count(book_id) == found, tag


async def test_a_book_can_have_no_tags(admin_client):
    book_id = await _book(admin_client, "空白頁", ["恐怖"])
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(Book)
            .where(Book.id == uuid.UUID(book_id))
            .values(epub_tags=["鬼故事"])
        )
        await db.commit()

    async def found(path: str) -> bool:
        listed = await admin_client.get(path, params={"tag": "鬼故事"})
        assert listed.status_code == 200, listed.text
        return book_id in listed.text

    assert await found("/api/books") and await found("/api/books/grouped")
    saved = await _put(admin_client, book_id, [])
    assert saved["tags"] == [] and saved["book_tags"] == []
    await _fetch_again(book_id)
    assert await _curated(admin_client, book_id) == set()
    # Nor is it found by a tag only its file still has.
    assert not await found("/api/books")
    assert not await found("/api/books/grouped")


async def test_a_book_goes_back_to_automatic_tags(admin_client):
    book_id = await _book(admin_client, "潮汐表", ["奇幻"])
    await _put(admin_client, book_id, ["散文"])
    assert await _curated(admin_client, book_id) == {"essay"}
    # What it would go back to is there to see beforehand.
    offered = (await admin_client.get(f"/api/books/{book_id}/tags/automatic")).json()
    assert [(t["tag"], t["label"]) for t in offered] == [("fantasy", "奇幻")]

    back = await _put(admin_client, book_id, None)
    assert back["tags"] is None
    assert [(t["tag"], t["source"]) for t in back["book_tags"]] == [
        ("fantasy", "external")
    ]


async def test_other_edits_leave_automatic_tags_alone(admin_client):
    book_id = await _book(admin_client, "鹽田記事", ["奇幻"])
    response = await admin_client.put(
        f"/api/books/{book_id}/metadata", json={"publisher": "海風社", "tags": None}
    )
    assert response.status_code == 200, response.text
    async with AsyncSessionLocal() as db:
        rows = (
            await db.scalars(
                select(BookTag).where(BookTag.book_id == uuid.UUID(book_id))
            )
        ).all()
    assert [(r.tag, r.source) for r in rows] == [("fantasy", TagSource.external)]


async def test_every_tag_the_owner_typed_counts(admin_client):
    # Automatic genres stop at two; the owner's do not, and synonyms count.
    book_id = await _book(admin_client, "四則", [])
    await _put(admin_client, book_id, ["科幻小說", "Fantasy", "恐怖", "推理"])
    assert await _curated(admin_client, book_id) == {
        "science fiction",
        "fantasy",
        "horror",
        "mystery",
    }


@pytest.mark.parametrize(
    "locale,kept", [("zh-Hant", "科幻"), ("en", "Science Fiction")]
)
async def test_a_batch_tag_joins_what_the_book_shows(admin_client, locale, kept):
    book_id = await _book(admin_client, "星圖", ["科幻"])
    response = await admin_client.patch(
        "/api/books/metadata",
        json={"book_ids": [book_id], "tags_add": ["待讀"], "locale": locale},
    )
    assert response.status_code == 200, response.text
    [book] = response.json()
    assert book["tags"] == [kept, "待讀"]
    assert [t["tag"] for t in book["book_tags"]] == ["science fiction"]


async def test_the_ai_job_passes_over_books_with_their_own_tags(admin_client):
    mine = uuid.UUID(await _book(admin_client, "甲", []))
    free = uuid.UUID(await _book(admin_client, "乙", []))
    empty = uuid.UUID(await _book(admin_client, "丙", []))
    async with AsyncSessionLocal() as db:
        await db.execute(update(Book).where(Book.id == mine).values(tags=["散文"]))
        await db.execute(update(Book).where(Book.id == empty).values(tags=[]))
        await db.commit()
        missing, _ = _missing_filters("auto_tag")
        waiting = set(await db.scalars(select(Book.id).where(*missing)))
    assert free in waiting and not {mine, empty} & waiting
