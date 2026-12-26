"""The page EPUB of a PDF, asked for by those who read the book: made again
when it is from an earlier version, once, and without losing the old one."""

import asyncio
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import errors
from app.config import settings
from app.models.book import Book
from app.services import book_files
from app.services.book_files import contents_epub
from app.services.pdf_pages import PdfError, device_copy, is_current, make_page_epub
from app.services.storage import get_page_epub_path
from app.tasks.page_epubs import make_all
from tests.factories.pdf import build_pdf


def _is_old(path: str) -> bool:
    with zipfile.ZipFile(path) as epub:
        return "OEBPS/p0001.xhtml" in epub.namelist()


@pytest.fixture
def book(tmp_path, monkeypatch) -> Book:
    """A PDF whose page EPUB is as they were before they had text.json."""
    monkeypatch.setattr(settings, "books_dir", str(tmp_path))
    source = tmp_path / "lamps.pdf"
    source.write_bytes(build_pdf())
    book = Book(id=uuid.uuid4(), format="pdf", file_path=str(source))
    with zipfile.ZipFile(get_page_epub_path(book.id), "w") as epub:
        epub.writestr("OEBPS/p0001.xhtml", "<p>Page one.</p>")
    return book


@pytest.fixture
def made(monkeypatch) -> list[str]:
    """The page EPUBs made, each taking a moment."""
    calls = []

    def make(pdf_path: str, out_path: str, title: str) -> None:
        calls.append(out_path)
        time.sleep(0.2)
        make_page_epub(pdf_path, out_path, title)

    monkeypatch.setattr(book_files, "make_page_epub", make)
    return calls


async def test_an_old_one_is_made_again_once(book, made):
    asked = [contents_epub(book, current=True) for _ in range(10)]
    paths = await asyncio.gather(*asked)
    assert set(paths) == {get_page_epub_path(book.id)}
    assert is_current(paths[0])
    assert not _is_old(paths[0])
    await contents_epub(book)
    assert len(made) == 1


async def test_a_reader_does_not_wait_for_it(book, made):
    before = time.monotonic()
    for _ in range(5):
        assert _is_old(await contents_epub(book))
    assert time.monotonic() - before < 0.1
    assert is_current(await contents_epub(book, current=True))
    assert len(made) == 1


async def test_it_is_finished_though_who_asked_first_has_gone(book, made):
    first = asyncio.create_task(contents_epub(book, current=True))
    second = asyncio.create_task(contents_epub(book, current=True))
    await asyncio.sleep(0.05)
    first.cancel()
    assert is_current(await second)
    assert first.cancelled()
    assert len(made) == 1


def test_two_processes_do_not_both_make_it(book, made):
    # (The lock is on the open file, so threads stand for processes.)
    path = get_page_epub_path(book.id)
    with ThreadPoolExecutor(4) as pool:
        for _ in range(4):
            pool.submit(book_files.make_pages, book.file_path, path, "Lamps")
    assert is_current(path)
    assert len(made) == 1


async def test_one_that_cannot_be_made_again_stays(book, monkeypatch):
    tried = []

    def fail(*args):
        tried.append(args)
        raise PdfError(errors.PDF_INVALID)

    monkeypatch.setattr(book_files, "make_page_epub", fail)
    for _ in range(3):
        assert _is_old(await contents_epub(book, current=True))
    assert len(tried) == 1


async def test_a_lost_one_that_cannot_be_made_is_an_error(book, tmp_path):
    (tmp_path / f"{book.id}.pages.epub").unlink()
    (tmp_path / "lamps.pdf").write_bytes(b"not a PDF")
    with pytest.raises(PdfError):
        await contents_epub(book)


async def test_the_copy_for_a_device_is_as_current(book, tmp_path):
    path = await contents_epub(book, current=True)
    with device_copy(book.file_path, path, str(tmp_path)) as copy:
        kept = tmp_path / "device.epub"
        copy.seek(0)
        kept.write_bytes(copy.read())
    assert is_current(str(kept))


def test_all_are_made_when_the_worker_starts(book, made, tmp_path):
    old = (book.file_path, get_page_epub_path(book.id), "Lamps")
    gone = (str(tmp_path / "gone.pdf"), str(tmp_path / "gone.pages.epub"), "Gone")
    assert make_all([gone, old]) == 1
    assert is_current(old[1])
    made.clear()
    assert make_all([old]) == 0
    assert made == []
