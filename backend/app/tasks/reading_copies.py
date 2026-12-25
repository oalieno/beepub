"""Celery task: delete the copies PDFs are read from once nobody reads them."""

import logging

from app.celeryapp import celery

logger = logging.getLogger(__name__)


@celery.task(name="app.tasks.reading_copies.remove_unread")
def remove_unread() -> None:
    from app.config import settings
    from app.services.pdf_reading import remove_unread_copies

    if removed := remove_unread_copies(settings.books_dir):
        logger.info(f"Removed {removed} reading copies of PDFs unread for a week")
