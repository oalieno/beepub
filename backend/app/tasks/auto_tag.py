"""Celery task for AI auto-tagging books via Gemini."""

from __future__ import annotations

import logging
import uuid

from app.celeryapp import celery

logger = logging.getLogger(__name__)


async def _run_auto_tag_book(book_id: str) -> None:
    """Generate AI tags for the given book."""
    from sqlalchemy import text

    from app.database import create_task_engine
    from app.services.settings import get_all_settings
    from app.services.tags import generate_ai_tags, save_ai_tags

    async with create_task_engine() as (_engine, session_factory):
        async with session_factory() as db:
            # Get book metadata
            result = await db.execute(
                text(
                    "SELECT id, epub_title, epub_authors, epub_description, epub_language, "
                    "title, authors, description, tags "
                    "FROM books WHERE id = :id"
                ),
                {"id": book_id},
            )
            row = result.mappings().one_or_none()
            if not row:
                logger.warning(f"Book {book_id} not found, skipping auto-tag")
                return

            if row["tags"] is not None:
                logger.info(f"Book {book_id} has tags of its own, skipping auto-tag")
                return

            display_title = row["title"] or row["epub_title"]
            if not display_title:
                logger.info(f"Book {book_id} has no title, skipping auto-tag")
                return

            display_authors = row["authors"] or row["epub_authors"]
            display_description = row["description"] or row["epub_description"]
            language = row["epub_language"]

            # Get reviews from external metadata
            reviews_result = await db.execute(
                text(
                    "SELECT reviews FROM external_metadata "
                    "WHERE book_id = :book_id AND reviews IS NOT NULL"
                ),
                {"book_id": book_id},
            )
            reviews = []
            for r in reviews_result.fetchall():
                if r[0]:
                    reviews.extend(r[0])

            # Generate tags via LLM
            db_settings = await get_all_settings(db)
            tags = await generate_ai_tags(
                title=display_title,
                authors=display_authors,
                description=display_description,
                language=language,
                reviews=reviews or None,
                db_settings=db_settings,
                book_id=uuid.UUID(book_id),
                session_factory=session_factory,
            )

            if not tags:
                logger.warning(f"No valid AI tags generated for book {book_id}")
                return

            # Save tags and update status flag
            await save_ai_tags(db, uuid.UUID(book_id), tags)
            await db.execute(
                text("UPDATE books SET has_tags = true WHERE id = :id"),
                {"id": book_id},
            )
            await db.commit()
            logger.info(
                f"Auto-tagged book {book_id} with {len(tags)} tags: {[t['tag'] for t in tags]}"
            )


@celery.task(name="app.tasks.auto_tag.auto_tag_book", bind=True, max_retries=2)
def auto_tag_book(self, book_id: str) -> None:
    """Celery task: generate AI tags for a book."""
    try:
        from app.celeryapp import run_async

        run_async(_run_auto_tag_book(book_id))
    except Exception as exc:
        logger.exception(f"auto_tag_book failed for book {book_id}")
        raise self.retry(exc=exc, countdown=60 * (self.request.retries + 1)) from exc
