"""Each edition is a book of its own; only the grouped library folds them."""

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import text

from tests.integration.conftest import BACKEND_DIR
from tests.integration.util import create_library, upload_epub

pytestmark = pytest.mark.integration


async def _put(client, book_id: str, path: str, body: dict) -> None:
    response = await client.put(f"/api/books/{book_id}/{path}", json=body)
    assert response.status_code in (200, 204), (path, response.text)


async def _mark(client, book_id: str, status: str | None) -> None:
    await _put(client, book_id, "reading-status", {"reading_status": status})


async def _read_to(client, book_id: str, percentage: float) -> None:
    body = {"cfi": "epubcfi(/6/4!/4/2/1:7)", "percentage": percentage}
    await _put(client, book_id, "progress", body)


async def _work(client, editions: int = 2, **epub) -> tuple[str, list[str]]:
    """Editions in one Work; returns (primary, the others)."""
    library_id = await create_library(client)
    ids = [
        (await upload_epub(client, library_id, title=f"燈塔看守人 {n}", **epub))["id"]
        for n in range(editions)
    ]
    response = await client.post("/api/works", json={"book_ids": ids})
    assert response.status_code == 201, response.text
    primary = response.json()["primary_book_id"]
    return primary, [i for i in ids if i != primary]


async def _mine(client, **params) -> dict[str, dict]:
    response = await client.get("/api/books/me", params=params)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == len(body["items"])
    return {b["id"]: b for b in body["items"]}


async def test_only_the_edition_being_read_is_listed(admin_client):
    _, [other] = await _work(admin_client)
    await _mark(admin_client, other, "currently_reading")
    await _read_to(admin_client, other, 41.0)

    mine = await _mine(admin_client, status="currently_reading")

    assert list(mine) == [other]
    assert mine[other]["reading_percentage"] == 41.0


async def test_two_being_read_are_two_cards_last_read_first(admin_client):
    primary, [other] = await _work(admin_client)
    for book_id, percentage in ((primary, 12.0), (other, 63.0)):
        await _mark(admin_client, book_id, "currently_reading")
        await _read_to(admin_client, book_id, percentage)

    mine = await _mine(admin_client, status="currently_reading")

    assert list(mine) == [other, primary]
    assert [b["reading_percentage"] for b in mine.values()] == [63.0, 12.0]


async def test_wanting_one_edition_does_not_want_the_others(admin_client):
    primary, [other] = await _work(admin_client)
    await _mark(admin_client, other, "want_to_read")
    assert list(await _mine(admin_client, status="want_to_read")) == [other]

    await _mark(admin_client, primary, "want_to_read")
    assert set(await _mine(admin_client, status="want_to_read")) == {primary, other}


async def test_a_favorite_is_one_edition(admin_client):
    _, [other] = await _work(admin_client)
    await _put(admin_client, other, "favorite", {"is_favorite": True})
    assert list(await _mine(admin_client, favorite="true")) == [other]


async def test_another_edition_can_be_read_after_one_is_finished(admin_client):
    primary, [other] = await _work(admin_client)
    await _mark(admin_client, primary, "read")
    # The reader marks a book as being read only if it has no status yet.
    response = await admin_client.get(f"/api/books/{other}/interaction")
    assert response.json()["reading_status"] is None
    await _mark(admin_client, other, "currently_reading")

    reading = await _mine(admin_client, status="currently_reading")
    finished = await _mine(admin_client, status="read")
    assert list(reading) == [other]
    assert reading[other]["reading_status"] == "currently_reading"
    assert list(finished) == [primary]


async def test_a_device_sync_marks_one_edition(admin_client):
    _, [other] = await _work(admin_client)
    now = datetime.now(UTC).isoformat()
    response = await admin_client.post(
        f"/api/books/{other}/sync",
        json={
            "interaction": {
                "reading_status": "want_to_read",
                "status_updated_at": now,
                "is_favorite": True,
                "favorite_updated_at": now,
            }
        },
    )
    assert response.status_code == 200, response.text
    assert list(await _mine(admin_client)) == [other]


async def test_the_grouped_card_speaks_for_every_edition(admin_client):
    primary, [other] = await _work(admin_client)
    await _mark(admin_client, other, "currently_reading")
    await _put(admin_client, other, "favorite", {"is_favorite": True})

    grouped = (await admin_client.get("/api/books/grouped")).json()["items"]
    assert [g["book"]["id"] for g in grouped] == [primary]
    assert grouped[0]["book"]["reading_status"] == "currently_reading"
    assert grouped[0]["book"]["is_favorite"] is True

    # Not grouped, each edition says what is its own.
    flat = (await admin_client.get("/api/books")).json()["items"]
    assert {b["id"]: b["reading_status"] for b in flat} == {
        primary: None,
        other: "currently_reading",
    }


async def test_a_series_counts_every_edition_of_a_read_volume(admin_client):
    from app.database import AsyncSessionLocal

    primary, [other] = await _work(admin_client)
    async with AsyncSessionLocal() as db:
        await db.execute(text("UPDATE books SET epub_series = '燈塔'"))
        await db.commit()
    await _mark(admin_client, other, "read")

    response = await admin_client.get("/api/series/detail", params={"name": "燈塔"})
    assert response.status_code == 200, response.text
    assert (response.json()["book_count"], response.json()["read_count"]) == (2, 2)


def _alembic(*args: str) -> None:
    result = subprocess.run(
        [str(Path(sys.executable).parent / "alembic"), *args],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


async def test_migration_071_keeps_one_of_each_set_of_copies(admin_client):
    from app.database import AsyncSessionLocal

    reading, reading_rest = await _work(admin_client, 3)
    wanted, wanted_rest = await _work(admin_client, 3)
    done, done_rest = await _work(admin_client, 2)
    chosen, [also_chosen] = await _work(admin_client, 2)

    # The primary was opened, but another edition was read after it.
    await _read_to(admin_client, reading, 2.0)
    await _read_to(admin_client, reading_rest[0], 31.0)
    # Finished in one, then another looked into.
    await _read_to(admin_client, done, 100.0)
    await _read_to(admin_client, done_rest[0], 12.0)
    # Really marked one after the other: not copies.
    await _mark(admin_client, chosen, "want_to_read")
    await _mark(admin_client, also_chosen, "want_to_read")
    for status, ids in (
        ("currently_reading", [reading, *reading_rest]),
        ("want_to_read", [wanted, *wanted_rest]),
        ("read", [done, *done_rest]),
    ):
        for book_id in ids:
            await _mark(admin_client, book_id, status)
            await _put(admin_client, book_id, "favorite", {"is_favorite": True})
        async with AsyncSessionLocal() as db:
            await db.execute(
                text(
                    "UPDATE user_book_interactions SET"
                    " status_updated_at = '2026-01-02T03:04:05Z',"
                    " favorite_updated_at = '2026-01-02T03:04:05Z'"
                    " WHERE book_id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"ids": ids},
            )
            await db.commit()

    _alembic("stamp", "070")
    _alembic("upgrade", "071")
    _alembic("stamp", "head")

    assert set(await _mine(admin_client, status="currently_reading")) == {
        reading_rest[0]
    }
    assert set(await _mine(admin_client, status="read")) == {done}
    assert set(await _mine(admin_client, status="want_to_read")) == {
        wanted,
        chosen,
        also_chosen,
    }
    # A favorite says nothing of how far: the one read last.
    assert set(await _mine(admin_client, favorite="true")) == {
        reading_rest[0],
        wanted,
        done_rest[0],
    }
    # The place in a cleared edition is still there, and its stamp is new.
    progress = await admin_client.get(f"/api/books/{reading}/progress")
    assert progress.json()["percentage"] == 2.0
    async with AsyncSessionLocal() as db:
        stamp = await db.scalar(
            text(
                "SELECT status_updated_at FROM user_book_interactions"
                " WHERE book_id = CAST(:id AS uuid)"
            ),
            {"id": reading},
        )
    assert (datetime.now(UTC) - stamp).total_seconds() < 600
