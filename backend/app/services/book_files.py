"""What a book's row owns on disk and in the tables derived from its file."""

import asyncio
import os
import uuid

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.book import Book
from app.models.book_text import BookTextChunk
from app.services.pdf_pages import make_page_epub
from app.services.pdf_reading import make_reading_copy, mark_read
from app.services.storage import get_page_epub_path, get_reading_pdf_path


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


async def contents_epub(book: Book) -> str:
    """The EPUB to read what is in the book from: its file, or for a PDF
    the one made of its pages — which is made again should it be gone."""
    if book.format != "pdf":
        return book.file_path
    path = get_page_epub_path(book.id)
    if not os.path.exists(path):
        title = book.display_title or ""
        await asyncio.to_thread(make_page_epub, book.file_path, path, title)
    return path


async def reading_pdf(book: Book) -> str:
    """The PDF to read a PDF book from: the copy laid out for it, or the
    book's file when there can be none."""
    path = get_reading_pdf_path(book.id)
    if not os.path.exists(path):
        await asyncio.to_thread(make_reading_copy, book.file_path, path)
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
