"""What a book's row owns on disk and in the tables derived from its file."""

import asyncio
import contextlib
import fcntl
import logging
import os
import uuid
from collections.abc import Callable

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.book import Book
from app.models.book_text import BookTextChunk
from app.services.conversions import run_conversion
from app.services.pdf_pages import PdfError, is_current, make_page_epub
from app.services.pdf_reading import make_reading_copy, mark_read
from app.services.storage import get_page_epub_path, get_reading_pdf_path

logger = logging.getLogger(__name__)


def made_from_pdf(book_id: uuid.UUID) -> list[str]:
    """What is kept beside a PDF. Made from it, and made again when gone."""
    return [get_page_epub_path(book_id), get_reading_pdf_path(book_id)]


def book_files(book: Book) -> list[str]:
    """The files a book's row owns: to be removed, after the commit, when
    the row is deleted. A Calibre book's own file is on a read-only mount
    and stays; a physical book has no file at all."""
    paths = []
    if book.calibre_id is None and book.file_path:
        paths.append(book.file_path)
    if book.format == "pdf":
        paths += made_from_pdf(book.id)
    if book.original_path:
        paths.append(book.original_path)
    if book.cover_path:
        paths.append(book.cover_path)
    return paths


def file_type(book: Book) -> tuple[str, str]:
    """The media type and the extension of the book's file."""
    if book.format == "pdf":
        return "application/pdf", ".pdf"
    return "application/epub+zip", ".epub"


async def contents_epub(book: Book, *, current: bool = False) -> str:
    """The EPUB to read what is in the book from: its file, or for a PDF
    the one made of its pages — which is made again should it be gone.

    One from before something was added to them is made again too, which
    takes a long book some twenty seconds: meanwhile the old one is as good
    as it was, unless the caller asks for the ``current`` one."""
    if book.format != "pdf":
        return book.file_path
    path = get_page_epub_path(book.id)
    exists = os.path.exists(path)
    if exists and (path in _left_as_they_are or is_current(path)):
        return path
    # The reader asks for many parts of a book at once: they wait for one
    # and the same making of it, which goes on should a request be dropped.
    title = book.display_title or ""
    making = _make_once(path, make_pages, book.file_path, path, title)
    if current or not exists:
        await asyncio.shield(making)
    return path


_being_made: dict[str, asyncio.Task[None]] = {}


def _make_once(path: str, make: Callable[..., None], *args: str) -> asyncio.Task[None]:
    """The making of the file at ``path``: begun now, unless it is under way."""
    making = _being_made.get(path)
    if making is None:
        making = asyncio.create_task(run_conversion(make, *args))
        _being_made[path] = making
        making.add_done_callback(lambda _: _being_made.pop(path, None))
    return making


# Page EPUBs of an earlier make that could not be made again. The book is
# read from them as before, and it is not tried on every request.
_left_as_they_are: set[str] = set()


def make_pages(pdf_path: str, path: str, title: str) -> None:
    """Make a PDF's page EPUB, unless there is a current one."""
    try:
        old = open(path, "rb")
    except FileNotFoundError:
        make_page_epub(pdf_path, path, title)
        return
    with old:
        # Another process may be at it: whoever holds the old file makes the
        # new one. (A file system without locks: at worst it is made twice.)
        with contextlib.suppress(OSError):
            fcntl.flock(old, fcntl.LOCK_EX)
        if is_current(path):
            return
        try:
            make_page_epub(pdf_path, path, title)
        except (PdfError, OSError) as exc:
            logger.warning("The pages of %s stay as they were: %s", pdf_path, exc)
            _left_as_they_are.add(path)


async def reading_pdf(book: Book) -> str:
    """The PDF to read a PDF book from: the copy laid out for it, or the
    book's file when there can be none."""
    path = get_reading_pdf_path(book.id)
    if not os.path.exists(path):
        await asyncio.shield(_make_once(path, make_reading_copy, book.file_path, path))
    mark_read(path)
    return path if os.path.getsize(path) else book.file_path


async def invalidate_derived_text(db: AsyncSession, book: Book) -> None:
    """The book's file has changed: what was extracted from the old one —
    text chunks, and with them the summaries and passage vectors — is
    dropped and the flags that say it exists are reset, so the extraction
    asked for next starts clean instead of finding chunks and stopping.
    The caller commits, then enqueues `extract_book_text`."""
    await db.execute(
        BookTextChunk.__table__.delete().where(BookTextChunk.book_id == book.id)
    )
    book.has_text = False
    book.is_summarized = False
    book.has_embedding = False
    book.word_count = None
    book.is_image_book = None


def require_book_file(book: Book) -> None:
    """A physical book (format="physical") has no file behind it: asking
    for one is a 409, not a missing file."""
    if book.file_path is None:
        raise HTTPException(
            status_code=409, detail="This is a physical book — it has no file"
        )
