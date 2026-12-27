"""The reading companion reads a book itself when its text is not in the
database: never on the event loop, and only when there is an AI to tell."""

import asyncio
import threading
import time
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.book import Book
from app.services import companion
from app.services.llm import LLMNotConfiguredError


@pytest.fixture
def book(monkeypatch) -> Book:
    monkeypatch.setattr(
        companion, "_build_context_from_chunks", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(companion, "contents_epub", AsyncMock(return_value="a.epub"))
    return Book(id=uuid.uuid4(), format="epub", epub_title="海霧")


async def test_a_book_is_read_beside_the_event_loop(book, monkeypatch):
    readers, at_once, most = set(), 0, 0

    def read(path, cfi, max_chars):
        nonlocal at_once, most
        at_once += 1
        most = max(most, at_once)
        readers.add(threading.current_thread())
        time.sleep(0.3)
        at_once -= 1
        return f"{path} {cfi} {max_chars}"

    monkeypatch.setattr(companion, "extract_text_up_to", read)
    began = time.monotonic()
    asked = [
        asyncio.create_task(
            companion.build_system_prompt(MagicMock(), book, uuid.uuid4(), "/6/4")
        )
        for _ in range(4)
    ]
    await asyncio.sleep(0.05)
    assert time.monotonic() - began < 0.25  # it was not waited for here
    for prompt in await asyncio.gather(*asked):
        assert "a.epub /6/4 16000" in prompt
    assert threading.main_thread() not in readers
    assert most == 2


async def test_a_book_that_cannot_be_read_is_still_answered_about(book, monkeypatch):
    monkeypatch.setattr(
        companion, "extract_text_up_to", MagicMock(side_effect=ValueError)
    )
    prompt = await companion.build_system_prompt(MagicMock(), book, uuid.uuid4(), None)
    assert "Book text unavailable" in prompt


async def test_without_an_ai_nothing_is_read_or_stored(book, monkeypatch):
    read = MagicMock()
    monkeypatch.setattr(companion, "extract_text_up_to", read)
    monkeypatch.setattr(companion, "get_all_settings", AsyncMock(return_value={}))
    db = MagicMock(commit=AsyncMock())
    with pytest.raises(LLMNotConfiguredError):
        await companion.stream_companion_response(
            db, book, MagicMock(), "Who is he?", None, None, "/6/4", uuid.uuid4()
        )
    db.add.assert_not_called()
    db.commit.assert_not_called()
    read.assert_not_called()
