"""Syncing a linked Calibre library: what one bad book, and a Calibre
that suddenly lists nothing, may and may not do to the rest."""

import shutil
import sqlite3
import uuid
from pathlib import Path

import pytest

from app.services import calibre
from tests.integration.test_calibre_copy import (
    TITLES,
    _books,
    _calibre_library,
    _linked,
    storage,  # noqa: F401  (fixture)
)

pytestmark = pytest.mark.integration


async def _sync(admin_client, root: Path, library_id: str) -> dict:
    me = (await admin_client.get("/api/auth/me")).json()
    await calibre.sync_calibre_library(
        str(root), uuid.UUID(library_id), uuid.UUID(me["id"])
    )
    status = await calibre.get_sync_status(uuid.UUID(library_id))
    assert status is not None
    return status


def _titles(books: list[dict]) -> list[str]:
    return sorted(b["display_title"] for b in books)


async def test_a_book_the_database_refuses_does_not_cost_the_others(
    admin_client,
    tmp_path,
    storage,  # noqa: F811
):
    root = _calibre_library(tmp_path / "calibre")
    # Postgres will not store a NUL in text: this row cannot be written.
    db = sqlite3.connect(root / "metadata.db")
    db.execute("UPDATE books SET title = ? WHERE id = 2", ("候鳥\x00郵局",))
    db.commit()
    db.close()

    library_id, books = await _linked(admin_client, root)

    assert _titles(books) == sorted([TITLES[0], TITLES[2]])
    status = await calibre.get_sync_status(uuid.UUID(library_id))
    assert status["status"] == "completed"
    assert (status["added"], status["skipped"]) == (2, 1)


async def test_a_book_gone_from_calibre_is_removed(admin_client, tmp_path, storage):  # noqa: F811
    root = _calibre_library(tmp_path / "calibre")
    library_id, books = await _linked(admin_client, root)
    assert _titles(books) == sorted(TITLES)

    # As Calibre does it: the row and the book's folder both go.
    db = sqlite3.connect(root / "metadata.db")
    db.execute("DELETE FROM data WHERE book = 3")
    db.execute("DELETE FROM books WHERE id = 3")
    db.commit()
    db.close()
    shutil.rmtree(root / f"Misaki/{TITLES[2]} (3)")

    status = await _sync(admin_client, root, library_id)
    assert status["removed"] == 1
    assert _titles(await _books(admin_client, library_id)) == sorted(TITLES[:2])


async def test_a_book_missing_from_the_list_but_still_on_disk_is_kept(
    admin_client,
    tmp_path,
    storage,  # noqa: F811
):
    root = _calibre_library(tmp_path / "calibre")
    library_id, books = await _linked(admin_client, root)

    # The list loses a book the folder still has: they disagree.
    db = sqlite3.connect(root / "metadata.db")
    db.execute("DELETE FROM data WHERE book = 3")
    db.execute("DELETE FROM books WHERE id = 3")
    db.commit()
    db.close()

    status = await _sync(admin_client, root, library_id)
    assert status["removed"] == 0
    assert any("still on disk" in e for e in status["errors"])
    assert _titles(await _books(admin_client, library_id)) == sorted(TITLES)


async def test_a_calibre_that_lists_nothing_removes_nothing(
    admin_client,
    tmp_path,
    storage,  # noqa: F811
):
    root = _calibre_library(tmp_path / "calibre")
    library_id, books = await _linked(admin_client, root)
    marked = books[0]["id"]
    response = await admin_client.put(
        f"/api/books/{marked}/notes", json={"notes": "kept through the outage"}
    )
    assert response.status_code == 200, response.text

    # An unmounted folder, or a metadata.db caught half-written.
    db = sqlite3.connect(root / "metadata.db")
    db.execute("DELETE FROM data")
    db.commit()
    db.close()

    status = await _sync(admin_client, root, library_id)
    assert status["removed"] == 0
    assert any("lists no books" in e for e in status["errors"])
    assert _titles(await _books(admin_client, library_id)) == sorted(TITLES)
    interaction = (await admin_client.get(f"/api/books/{marked}/interaction")).json()
    assert interaction["notes"] == "kept through the outage"


async def test_what_is_edited_in_calibre_arrives(
    admin_client,
    tmp_path,
    storage,  # noqa: F811
):
    root = _calibre_library(tmp_path / "calibre")
    library_id, books = await _linked(admin_client, root)
    assert books[0]["epub_publisher"] is None

    # (The row keeps its old last_modified: what an earlier version of
    # BeePub left behind is made up for as well.)
    db = sqlite3.connect(root / "metadata.db")
    db.executescript("""
        UPDATE books SET title = '鹽田日誌（修訂版）', pubdate = '2024-03-09T00:00:00+00:00'
          WHERE id = 1;
        INSERT INTO publishers VALUES (1, '海風社');
        INSERT INTO books_publishers_link VALUES (1, 1);
        INSERT INTO comments VALUES (1, '曬鹽人的一年。');
        INSERT INTO identifiers VALUES (1, 'isbn', '9780306406157');
        INSERT INTO series VALUES (1, '半島三書');
        INSERT INTO books_series_link VALUES (1, 1);
        INSERT INTO tags VALUES (1, '散文');
        INSERT INTO books_tags_link VALUES (1, 1);
    """)
    db.commit()
    db.close()

    status = await _sync(admin_client, root, library_id)
    assert (status["updated"], status["unchanged"]) == (1, 2)
    edited = next(
        b for b in await _books(admin_client, library_id) if b["calibre_id"] == 1
    )
    assert {
        field: edited[f"epub_{field}"]
        for field in (
            "title",
            "authors",
            "publisher",
            "description",
            "published_date",
            "isbn",
            "series",
            "tags",
        )
    } == {
        "title": "鹽田日誌（修訂版）",
        "authors": ["岬野千尋"],
        "publisher": "海風社",
        "description": "曬鹽人的一年。",
        "published_date": "2024-03-09",
        "isbn": "9780306406157",
        "series": "半島三書",
        "tags": ["散文"],
    }

    status = await _sync(admin_client, root, library_id)
    assert (status["updated"], status["unchanged"]) == (0, 3)


async def test_a_library_whose_admin_is_gone_still_syncs(
    admin_client,
    tmp_path,
    storage,  # noqa: F811
    monkeypatch,
):
    from sqlalchemy import update

    from app.database import AsyncSessionLocal
    from app.models.library import Library
    from app.tasks import calibre_sync

    root = _calibre_library(tmp_path / "calibre")
    library_id, books = await _linked(admin_client, root)
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(Library)
            .where(Library.id == uuid.UUID(library_id))
            .values(created_by=None, last_synced_at=None)
        )
        await db.commit()

    asked = []
    monkeypatch.setattr(
        calibre_sync.sync_calibre_library, "delay", lambda *args: asked.append(args)
    )
    await calibre_sync._check_and_sync_calibre()
    assert asked == [(str(root), library_id, None)]

    # A book that is new since then: added by nobody in particular.
    db = sqlite3.connect(root / "metadata.db")
    folder = f"Misaki/{TITLES[0]} (1)"
    db.execute(
        "INSERT INTO books VALUES (4, '燈塔月報', ?, 0, NULL, ?, ?, 1.0)",
        (folder, "2026-02-01 08:00:00+00:00", "2026-02-01 08:00:00+00:00"),
    )
    db.execute("INSERT INTO data VALUES (4, 4, 'EPUB', ?, 1000)", (TITLES[0],))
    db.commit()
    db.close()
    await calibre.sync_calibre_library(str(root), uuid.UUID(library_id), None)
    assert "燈塔月報" in _titles(await _books(admin_client, library_id))
