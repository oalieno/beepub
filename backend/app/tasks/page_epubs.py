"""The pages of the PDFs, made again after an upgrade that adds to them.

A PDF's page EPUB is made as the book comes in (services/pdf_pages.py). One
from an earlier version still opens but lacks what was added since, and is
made again when the book is next read. So that nobody has to wait for that,
the bulk worker does it for all of them when it starts, as for the covers'
thumbnails (covers.py). Where all are current it reads the last few bytes
of each, and writes nothing.
"""

import logging

from celery.signals import worker_ready

from app.celeryapp import celery, run_async

logger = logging.getLogger(__name__)

# (Some twenty seconds for a long book. A walk cut short is resumed at the
# next start.)
SOFT_LIMIT_S = 6 * 3600


async def _pdf_books() -> list[tuple[str, str, str]]:
    """Every PDF's file, its page EPUB, and its title."""
    from sqlalchemy import select

    from app.database import create_task_engine
    from app.models.book import Book
    from app.services.storage import get_page_epub_path

    async with create_task_engine() as (_engine, session_factory):
        async with session_factory() as db:
            books = await db.scalars(
                select(Book).where(Book.format == "pdf", Book.file_path.isnot(None))
            )
            return [
                (book.file_path, get_page_epub_path(book.id), book.display_title or "")
                for book in books
            ]


@celery.task(
    name="app.tasks.page_epubs.make_outdated_pages",
    soft_time_limit=SOFT_LIMIT_S,
    time_limit=SOFT_LIMIT_S + 300,
)
def make_outdated_pages() -> None:
    # (Two walks at once do no harm: a book is made by whoever has its file
    # locked, and is current to the other. A lock on the walk itself would
    # outlive a worker stopped in the middle of it.)
    made = make_all(run_async(_pdf_books()))
    if made:
        logger.info(f"PDF pages: made again for {made} books")


def make_all(books: list[tuple[str, str, str]]) -> int:
    """Make what is not current. A book that fails keeps what it has."""
    import os

    from app.services.book_files import make_pages
    from app.services.pdf_pages import is_current

    made = 0
    for pdf_path, path, title in books:
        if os.path.exists(path) and is_current(path):
            continue
        try:
            make_pages(pdf_path, path, title)
        except Exception as exc:
            logger.warning(f"PDF pages: could not make those of {pdf_path}: {exc}")
            continue
        made += is_current(path)
    return made


@worker_ready.connect
def _start_on_bulk_worker(sender=None, **_kwargs) -> None:
    """Queue the walk once per start, from the bulk worker only."""
    hostname = getattr(sender, "hostname", "") or ""
    if not hostname.startswith("bulk@"):
        return
    try:
        make_outdated_pages.apply_async(queue="bulk")
    except Exception:
        logger.warning("PDF pages: could not queue the walk", exc_info=True)
