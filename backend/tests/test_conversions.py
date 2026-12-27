"""Books are converted two at a time, by threads that do nothing else."""

import asyncio
import threading
import time
import uuid
from pathlib import Path

import pytest

from app.config import settings
from app.models.book import Book
from app.services import book_files
from app.services.book_files import reading_pdf
from app.services.conversions import AT_ONCE, run_conversion
from app.services.storage import get_reading_pdf_path


class Work:
    """A conversion that goes on until it is let go."""

    def __init__(self) -> None:
        self.go_on = threading.Event()
        self.calls: list[tuple] = []
        self.running = self.most = 0
        self._lock = threading.Lock()

    def __call__(self, *args) -> None:
        with self._lock:
            self.calls.append(args)
            self.running += 1
            self.most = max(self.most, self.running)
        self.go_on.wait(10)
        with self._lock:
            self.running -= 1


@pytest.fixture
def work():
    work = Work()
    yield work
    work.go_on.set()


async def _until(true) -> None:
    for _ in range(500):
        if true():
            return
        await asyncio.sleep(0.01)
    pytest.fail("It never came to that")


async def test_everything_else_goes_on_while_books_wait(work):
    asked = [asyncio.create_task(run_conversion(work, i)) for i in range(40)]
    await _until(lambda: work.running == AT_ONCE)
    # What serves a chapter, as often as a reader asks.
    began = time.monotonic()
    for _ in range(50):
        assert await asyncio.to_thread(int, "1") == 1
    assert time.monotonic() - began < 2
    assert work.running == AT_ONCE
    work.go_on.set()
    await asyncio.gather(*asked)
    assert work.most == AT_ONCE
    assert sorted(work.calls) == [(i,) for i in range(40)]


async def test_what_goes_wrong_is_told_to_who_asked():
    def fail(why, *, how):
        raise ValueError(f"{why} {how}")

    with pytest.raises(ValueError, match="this so"):
        await run_conversion(fail, "this", how="so")
    assert await run_conversion(int, "11", base=2) == 3


async def test_one_reading_copy_for_all_who_ask(tmp_path, monkeypatch, work):
    monkeypatch.setattr(settings, "books_dir", str(tmp_path))
    book = Book(id=uuid.uuid4(), format="pdf", file_path=str(tmp_path / "a.pdf"))
    copy = Path(get_reading_pdf_path(book.id))

    def make(pdf_path: str, path: str) -> None:
        work(pdf_path, path)
        Path(path).write_bytes(b"copy")

    monkeypatch.setattr(book_files, "make_reading_copy", make)
    asked = [asyncio.create_task(reading_pdf(book)) for _ in range(20)]
    await _until(lambda: work.running)
    asked[0].cancel()  # One who gives up does not end it for the others.
    await asyncio.sleep(0.05)
    work.go_on.set()
    assert set(await asyncio.gather(*asked[1:])) == {str(copy)}
    assert work.calls == [(book.file_path, str(copy))]
    # There now, it is not made again; gone, it is.
    assert await reading_pdf(book) == str(copy)
    assert len(work.calls) == 1
    copy.unlink()
    assert await reading_pdf(book) == str(copy)
    assert len(work.calls) == 2


async def test_a_reading_copy_that_failed_is_tried_again(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "books_dir", str(tmp_path))
    book = Book(id=uuid.uuid4(), format="pdf", file_path=str(tmp_path / "a.pdf"))
    tries = []

    def fail(*_):
        tries.append(1)
        raise OSError("no room")

    monkeypatch.setattr(book_files, "make_reading_copy", fail)
    for _ in range(2):
        with pytest.raises(OSError, match="no room"):
            await reading_pdf(book)
    assert len(tries) == 2
