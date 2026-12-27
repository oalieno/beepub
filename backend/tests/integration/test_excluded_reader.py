"""What is left of a library for a reader who has been kept out of it.

The rule is services/access.py: once excluded, a reader sees nothing of
the library's books. They may still have rows of their own that point at
those books (a shelf, a reading status, a highlight), and each of those
is a way back in. So: a reader uses a book in every way there is, is then
excluded, and asks every GET route there is.
"""

import hashlib
import json
import uuid

import pytest
from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.book import Book
from app.models.book_embedding import BookEmbeddingChunk
from app.models.book_text import BookTextChunk
from app.models.companion import CompanionConversation, CompanionMessage
from app.models.illustration import Illustration
from tests.integration.conftest import USER_CREDENTIALS
from tests.integration.util import create_library, upload_epub

pytestmark = pytest.mark.integration

HIDDEN_TITLE = "Annex of Moths"
HIDDEN_SERIES = "Ledger Cycle"
HIDDEN_LIBRARY = "Closed Stacks"
# (Not "Moths": the searches below ask for it, and an answer may repeat
# the question.)
MARKERS = ("Annex", HIDDEN_SERIES, HIDDEN_LIBRARY)

# The reader's own rows, which name the book by its id and say nothing
# else about it. What they wrote stays theirs to read.
OWN_ROWS = {
    "/api/highlights",
    "/api/books/{book_id}/companion",
    "/api/books/{book_id}/companion/{conversation_id}",
}


async def _user_id(admin_client) -> str:
    users = (await admin_client.get("/api/admin/users")).json()
    return next(u["id"] for u in users if u["username"] == USER_CREDENTIALS["username"])


async def _exclude(admin_client, *library_ids: str) -> None:
    response = await admin_client.put(
        f"/api/admin/users/{await _user_id(admin_client)}/library-access",
        json={"excluded_library_ids": list(library_ids)},
    )
    assert response.status_code == 200, response.text


async def _ok(response):
    assert response.status_code in (200, 201), response.text
    return response.json()


async def _shelved(admin_client, user_client) -> dict:
    """A closed library with one book, in a series, that the reader has put
    on a shelf both by itself and as the series."""
    closed = await create_library(admin_client, HIDDEN_LIBRARY)
    book = await upload_epub(
        admin_client, closed, title=HIDDEN_TITLE, authors=("Ida Quill",)
    )
    await _ok(
        await admin_client.put(
            f"/api/books/{book['id']}/metadata",
            json={"series": HIDDEN_SERIES, "series_index": 2},
        )
    )
    shelf = await _ok(await user_client.post("/api/bookshelves", json={"name": "Mine"}))
    await _ok(
        await user_client.post(
            f"/api/bookshelves/{shelf['id']}/books", json={"book_id": book["id"]}
        )
    )
    await _ok(
        await user_client.post(
            f"/api/bookshelves/{shelf['id']}/series",
            json={"series_name": HIDDEN_SERIES, "library_id": closed},
        )
    )
    return {"library": closed, "book": book["id"], "shelf": shelf["id"]}


async def test_a_shelf_leaves_out_books_the_reader_is_kept_from(
    admin_client, user_client
):
    placed = await _shelved(admin_client, user_client)
    lib_open = await create_library(admin_client, "Open Stacks")
    kept = await upload_epub(admin_client, lib_open, title="Lantern Season")
    await _ok(
        await user_client.post(
            f"/api/bookshelves/{placed['shelf']}/books", json={"book_id": kept["id"]}
        )
    )

    async def shown() -> tuple[list, dict]:
        items = await user_client.get(f"/api/bookshelves/{placed['shelf']}/items")
        (shelf,) = await _ok(await user_client.get("/api/bookshelves"))
        return await _ok(items), shelf

    items, shelf = before = await shown()
    assert [item["type"] for item in items] == ["book", "series", "book"]
    assert shelf["book_count"] == 3
    assert shelf["preview_book_ids"] == [placed["book"], placed["book"], kept["id"]]

    await _exclude(admin_client, placed["library"])
    items, shelf = await shown()
    assert [item["book"]["id"] for item in items] == [kept["id"]]
    assert shelf["book_count"] == 1
    assert shelf["preview_book_ids"] == [kept["id"]]

    # Let back in, the shelf is as it was: nothing was taken off it.
    await _exclude(admin_client)
    assert await shown() == before


async def test_a_shelf_does_not_name_a_volume_added_after_the_exclusion(
    admin_client, user_client
):
    """The shelf's picture of a series is its first volume's cover: one
    added later, which the reader never saw, must not turn up there."""
    placed = await _shelved(admin_client, user_client)
    await _exclude(admin_client, placed["library"])
    first = await upload_epub(
        admin_client,
        placed["library"],
        title="Annex, Volume One",
        identifier="urn:uuid:00000000-0000-4000-8000-000000000501",
    )
    await _ok(
        await admin_client.put(
            f"/api/books/{first['id']}/metadata",
            json={"series": HIDDEN_SERIES, "series_index": 1},
        )
    )
    (shelf,) = (await user_client.get("/api/bookshelves")).json()
    assert first["id"] not in shelf["preview_book_ids"]


async def test_recommendations_are_not_made_from_a_book_the_reader_is_kept_from(
    admin_client, user_client
):
    """One comes with the title of the book it was made from."""
    closed = await create_library(admin_client, HIDDEN_LIBRARY)
    lib_open = await create_library(admin_client, "Open Stacks")
    for number, (library_id, title, author, liked) in enumerate(
        (
            (closed, HIDDEN_TITLE, "Ida Quill", True),
            (lib_open, "Lantern Season", "Ida Quill", False),
            (lib_open, "Harbour Notes", "Ben Arrow", True),
            (lib_open, "Tide Tables", "Ben Arrow", False),
        )
    ):
        book = await upload_epub(
            admin_client,
            library_id,
            title=title,
            authors=(author,),
            identifier=f"urn:uuid:00000000-0000-4000-8000-00000000060{number}",
        )
        if liked:
            await _ok(
                await user_client.put(
                    f"/api/books/{book['id']}/favorite", json={"is_favorite": True}
                )
            )

    async def recommended() -> dict[str, str]:
        books = await _ok(await user_client.get("/api/books/discover/recommendations"))
        return {b["display_title"]: b["seed_book_title"] for b in books}

    assert await recommended() == {
        "Lantern Season": HIDDEN_TITLE,
        "Tide Tables": "Harbour Notes",
    }
    await _exclude(admin_client, closed)
    assert await recommended() == {"Tide Tables": "Harbour Notes"}


async def _use_in_every_way(admin_client, user_client) -> dict:
    placed = await _shelved(admin_client, user_client)
    book_id = placed["book"]
    # A book the reader keeps, by the same author: what a recommendation
    # made from the hidden one would be.
    lib_open = await create_library(admin_client, "Open Stacks")
    await upload_epub(
        admin_client,
        lib_open,
        title="Lantern Season",
        authors=("Ida Quill",),
        identifier="urn:uuid:00000000-0000-4000-8000-000000000502",
    )
    path = f"/api/books/{book_id}"
    for verb, body in (
        ("favorite", {"is_favorite": True}),
        ("reading-status", {"reading_status": "read"}),
        ("rating", {"rating": 5}),
        ("notes", {"notes": "mine"}),
        ("progress", {"cfi": "epubcfi(/6/4!/4/2/1:0)", "percentage": 40}),
    ):
        await _ok(await user_client.put(f"{path}/{verb}", json=body))
    await _ok(
        await user_client.post(
            f"{path}/highlights",
            json={"cfi_range": "epubcfi(/6/4!/4/2,/1:0,/1:4)", "text": "The quick"},
        )
    )
    await _ok(
        await user_client.put(
            "/api/series/rating",
            json={
                "series_name": HIDDEN_SERIES,
                "library_id": placed["library"],
                "rating": 4,
            },
        )
    )
    await _ok(
        await user_client.post(f"{path}/reports", json={"issue_type": "cant_open"})
    )
    user_id = uuid.UUID(await _user_id(admin_client))
    conversation = CompanionConversation(
        id=uuid.uuid4(), book_id=uuid.UUID(book_id), user_id=user_id, title="A question"
    )
    illustration = Illustration(
        id=uuid.uuid4(),
        user_id=user_id,
        book_id=uuid.UUID(book_id),
        cfi_range="epubcfi(/6/4!/4/2,/1:0,/1:4)",
        text="The quick",
        image_path="/nonexistent.png",
        status="completed",
    )
    async with AsyncSessionLocal() as db:
        # (What the worker would have extracted; it does not run here.)
        chapter = BookTextChunk(
            id=uuid.uuid4(),
            book_id=uuid.UUID(book_id),
            spine_index=0,
            section_title="The Annex",
            text="The quick brown fox waits in the Annex. " * 40,
            char_offset=0,
            summary="A fox waits in the Annex.",
        )
        passage = BookEmbeddingChunk(
            id=uuid.uuid4(),
            book_id=uuid.UUID(book_id),
            spine_index=0,
            chunk_index=0,
            char_offset_start=0,
            char_offset_end=39,
            text="The quick brown fox waits in the Annex.",
            book_text_chunk_id=chapter.id,
            embedding=[0.1] * 1024,
            embedding_model="none",
        )
        db.add_all([conversation, illustration, chapter])
        await db.flush()
        db.add(passage)
        db.add(
            CompanionMessage(
                conversation_id=conversation.id, role="user", content="Who is it?"
            )
        )
        placed["conversation"] = str(conversation.id)
        placed["illustration"] = str(illustration.id)
        placed["digest"] = await db.scalar(
            select(Book.partial_md5).where(Book.id == uuid.UUID(book_id))
        )
        await db.commit()
    return placed


async def _told_by_every_get_route(user_client, placed: dict) -> set[tuple[str, str]]:
    """Ask every GET route in the schema, new ones included, about the
    book: which of them gave its title, its series, its library's name or
    (but for the reader's own rows) its id, as ``(path, what)``. (An
    ordinary reader is refused every route that would ask another site.)"""
    from app.main import app

    nothing = str(uuid.uuid4())
    values = {
        "book_id": placed["book"],
        "library_id": placed["library"],
        "shelf_id": placed["shelf"],
        "conversation_id": placed["conversation"],
        "illustration_id": placed["illustration"],
        "document": placed["digest"],
        "path": "OEBPS/chapter1.xhtml",
        "catalog_id": nothing,
        "work_id": nothing,
        "user_id": nothing,
        "q": "Moths",
        "name": HIDDEN_SERIES,
        "category": "genre",
        "provider": "openai",
        "title": "Moths",
        "url": "https://books.example.org/",
    }
    # The one that searches what is in the books, not what they are called.
    in_the_text = {"/api/search/keyword": {"q": "quick brown"}}
    username, password = USER_CREDENTIALS["username"], USER_CREDENTIALS["password"]
    kosync = {
        "x-auth-user": username,
        "x-auth-key": hashlib.md5(password.encode()).hexdigest(),
    }
    told: set[tuple[str, str]] = set()
    for path, operations in app.openapi()["paths"].items():
        if "get" not in operations:
            continue
        required = [
            p for p in operations["get"].get("parameters", []) if p.get("required")
        ]
        # (A route with a parameter this test does not know fails here: say
        # above what to ask it for.)
        url = path.format(
            **{p["name"]: values[p["name"]] for p in required if p["in"] == "path"}
        )
        params = {p["name"]: values[p["name"]] for p in required if p["in"] == "query"}
        params |= in_the_text.get(path, {})
        response = await user_client.get(
            url,
            params=params,
            headers=kosync if path.startswith("/kosync") else None,
            auth=(username, password) if path.startswith("/opds") else None,
        )
        # (A question put wrongly would be answered with silence.)
        assert response.status_code != 422, f"{path}: {response.text}"
        told |= {(path, marker) for marker in MARKERS if marker in response.text}
        if placed["book"] in response.text and path not in OWN_ROWS:
            told.add((path, "the book's id"))
    return told


async def test_no_route_tells_an_excluded_reader_about_the_book(
    admin_client, user_client
):
    placed = await _use_in_every_way(admin_client, user_client)
    # (That the questions do find the book, while the reader may see it.)
    told = {path for path, _ in await _told_by_every_get_route(user_client, placed)}
    assert told >= {
        "/api/books",
        "/api/books/grouped",
        "/api/books/me",
        "/api/books/random",
        "/api/books/discover/recommendations",
        "/api/books/{book_id}",
        "/api/bookshelves",
        "/api/bookshelves/{shelf_id}/items",
        "/api/libraries",
        "/api/search/keyword",
        "/api/series/rated",
        "/opds",
        "/opds/all",
        "/opds/search",
    }

    await _exclude(admin_client, placed["library"])
    assert await _told_by_every_get_route(user_client, placed) == set()


async def _told_by_every_mcp_tool(client, token: str, book: str) -> list[str]:
    told: list[str] = []
    for tool, arguments in (
        ("search_books", {"query": "Moths"}),
        ("search_books", {"status": "read"}),
        ("search_books", {"similar_to": book}),
        ("get_book", {"book": book, "spoilers": "all"}),
        ("get_chapter", {"book": book, "chapter": 0}),
        ("search_passages", {"query": "quick brown", "match": "exact"}),
        ("search_passages", {"query": "quick", "book": book, "match": "exact"}),
        ("get_highlights", {}),
        ("get_highlights", {"book": book}),
    ):
        response = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            headers={
                "Accept": "application/json, text/event-stream",
                "Authorization": f"Bearer {token}",
            },
        )
        assert response.status_code == 200, response.text
        answer = json.dumps(response.json(), ensure_ascii=False)
        if any(marker in answer for marker in (*MARKERS, "The quick")):
            told.append(f"{tool} {arguments}")
    return told


async def test_no_mcp_tool_tells_an_excluded_reader_about_the_book(
    admin_client, user_client
):
    from app.main import mcp_endpoint

    placed = await _use_in_every_way(admin_client, user_client)
    created = await _ok(await user_client.post("/api/tokens", json={"name": "t"}))
    token = created["token"]
    try:
        # Every one of them answers while the reader may see the book.
        assert (
            len(await _told_by_every_mcp_tool(user_client, token, placed["book"])) == 9
        )
        await _exclude(admin_client, placed["library"])
        assert await _told_by_every_mcp_tool(user_client, token, placed["book"]) == []
    finally:
        await mcp_endpoint.aclose()
