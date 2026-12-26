"""Celery task for generating chapter summaries using a cheap LLM."""

from __future__ import annotations

import logging
import re
import uuid

import httpx

from app.celeryapp import celery

logger = logging.getLogger(__name__)

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")
_KANA_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")


def _detect_language(text: str) -> str:
    """Detect language from text content using character ratios."""
    sample = text[:5000]
    total = max(len(sample), 1)
    cjk = len(_CJK_RE.findall(sample))
    kana = len(_KANA_RE.findall(sample))
    hangul = len(_HANGUL_RE.findall(sample))

    if kana / total > 0.05:
        return "Japanese (日本語)"
    if hangul / total > 0.05:
        return "Korean (한국어)"
    if cjk / total > 0.1:
        # Detect Traditional vs Simplified by checking common traditional-only chars
        trad_chars = len(
            re.findall(r"[們個這種與對實經過點後發現問題讓說還將從關]", sample)
        )
        if trad_chars > 10:
            return "Traditional Chinese (繁體中文)"
        return "Chinese (中文)"
    return "the same language as the text"


SUMMARY_PROMPT = """\
Summarize this book chapter/section in 2-4 sentences. Focus on key events, \
character actions, and important details. Keep it factual and concise.

Recount the events directly, starting with a character, event, or fact. \
Never open with meta framing about the text itself — no "這段文字描述了", \
"本章節描述", "This section describes" or similar.

CRITICAL: You MUST write the summary in {language}. Do NOT translate to English.

Text:
{text}"""


async def _run_summarize_chunks(
    book_id: str, up_to_spine_index: int | None = None
) -> None:
    """Generate summaries for book text chunks that don't have one yet.

    If up_to_spine_index is None, summarizes all chunks.
    Otherwise, summarizes chunks with spine_index <= up_to_spine_index.
    Does NOT auto-trigger embed_book_summary — caller decides follow-up.
    """
    import redis.asyncio as aioredis
    from sqlalchemy import func as sa_func
    from sqlalchemy import select, update

    from app.config import settings
    from app.database import create_task_engine
    from app.models.book import Book
    from app.models.book_text import BookTextChunk
    from app.services.llm import LLMNotConfiguredError, get_tag_provider
    from app.services.llm_usage import log_llm_usage
    from app.services.settings import get_all_settings
    from app.services.text_chunking import (
        META_ECHO_SQL_PATTERN,
        is_backmatter_title,
        is_meta_echo_summary,
    )

    # Prevent duplicate summarization of the same book. The timeout must
    # cover the whole per-book runtime (large books × LLM latency).
    client = aioredis.from_url(settings.redis_url)
    lock = client.lock(f"summarize:{book_id}", timeout=2400)
    if not await lock.acquire(blocking=False):
        logger.info(f"Summarize already running for book {book_id}, skipping")
        await client.aclose()
        return

    try:
        async with create_task_engine() as (_engine, session_factory):
            bid = uuid.UUID(book_id)

            # Phase 1: read everything up front in one short session. The
            # LLM loop below must NOT hold a session — the task pool is tiny
            # (2+1) and a multi-minute open transaction starves other tasks.
            async with session_factory() as db:
                # Skip image books — no meaningful text to summarize
                img_result = await db.execute(
                    select(Book.is_image_book, Book.format).where(Book.id == bid)
                )
                is_image, book_format = img_result.one_or_none() or (None, None)
                # A PDF's chunks are its pages: following the reader would
                # be an LLM call for every page turned, and nothing shows
                # the summary of a page.
                if book_format == "pdf" and up_to_spine_index is not None:
                    return
                if is_image is True:
                    logger.info(
                        f"Book {book_id} is an image book, skipping summarization"
                    )
                    return

                # Get book language for summary prompt
                book_result = await db.execute(
                    select(Book.epub_language).where(Book.id == bid)
                )
                epub_lang = book_result.scalar_one_or_none()
                if epub_lang and epub_lang.startswith("zh"):
                    book_lang = "Traditional Chinese (繁體中文)"
                elif epub_lang and epub_lang.startswith("ja"):
                    book_lang = "Japanese (日本語)"
                elif epub_lang and epub_lang.startswith("ko"):
                    book_lang = "Korean (한국어)"
                elif epub_lang:
                    book_lang = epub_lang
                else:
                    book_lang = None  # will detect per-chunk below

                # Get chunks that need summaries. Archived prompt echo
                # counts as missing — older runs stored it, and a fresh
                # generation overwrites it (self-healing, no manual
                # cleanup pass).
                filters = [
                    BookTextChunk.book_id == bid,
                    BookTextChunk.summary.is_(None)
                    | BookTextChunk.summary.op("~*")(META_ECHO_SQL_PATTERN),
                ]
                if up_to_spine_index is not None:
                    filters.append(BookTextChunk.spine_index <= up_to_spine_index)
                result = await db.execute(
                    select(
                        BookTextChunk.id,
                        BookTextChunk.spine_index,
                        BookTextChunk.text,
                        BookTextChunk.section_title,
                    )
                    .where(*filters)
                    .order_by(BookTextChunk.spine_index)
                )
                chunk_data = result.all()

                if not chunk_data:
                    return

                db_settings = await get_all_settings(db)

            try:
                provider = get_tag_provider(db_settings)
            except LLMNotConfiguredError:
                logger.warning("Tag AI not configured, skipping summarization")
                return

            # Phase 2: LLM loop with no session held. Each summary commits
            # individually, so progress is durable and a retried/re-run task
            # resumes where it left off (via the summary IS NULL filter).
            summarized = 0
            for chunk_id, spine_index, chunk_text, section_title in chunk_data:
                stripped = chunk_text.strip()
                usage = None
                if len(stripped) < 1000 or is_backmatter_title(section_title):
                    # Short/non-content sections — and backmatter
                    # (endnotes can run to 170k chars; summarizing
                    # apparatus is pure LLM waste). Store the verbatim
                    # head so the row counts as done.
                    summary = stripped[:200]
                else:
                    # Truncate very long sections for the summary prompt
                    text = chunk_text
                    if len(text) > 12_000:
                        text = text[:12_000] + "\n\n[...truncated...]"

                    try:
                        lang = book_lang or _detect_language(text)
                        result = await provider.generate(
                            SUMMARY_PROMPT.format(language=lang, text=text),
                        )
                        summary = result.text.strip()
                        usage = result.usage
                    except httpx.HTTPStatusError as e:
                        if e.response.status_code == 429:
                            # Rate-limited: every remaining chunk would 429
                            # too, and hammering on only deepens the
                            # cooldown. Stop the run — chunks stay NULL
                            # and the next run resumes here.
                            logger.warning(
                                f"LLM rate limited, stopping summarize run for "
                                f"book {book_id} at spine {spine_index}"
                            )
                            break
                        logger.warning(
                            f"Failed to summarize chunk {chunk_id} (spine {spine_index}) of book {book_id}",
                            exc_info=True,
                        )
                        continue
                    except Exception:
                        logger.warning(
                            f"Failed to summarize chunk {chunk_id} (spine {spine_index}) of book {book_id}",
                            exc_info=True,
                        )
                        # Don't fail the whole task — skip this chunk
                        continue

                    if not summary or is_meta_echo_summary(summary):
                        # The model echoed the instructions instead of
                        # summarizing — treat like a failure: leave NULL
                        # so the next run retries instead of archiving
                        # garbage.
                        logger.warning(
                            f"Meta-echo summary for chunk {chunk_id} "
                            f"(spine {spine_index}) of book {book_id}, skipping"
                        )
                        continue

                async with session_factory() as db:
                    await db.execute(
                        update(BookTextChunk)
                        .where(BookTextChunk.id == chunk_id)
                        .values(summary=summary)
                    )
                    await db.commit()
                summarized += 1

                if usage is not None:
                    # Log usage (fire-and-forget)
                    await log_llm_usage(
                        feature="summarize",
                        provider=db_settings.get("tag_provider", ""),
                        model=db_settings.get("tag_model", ""),
                        usage=usage,
                        book_id=bid,
                        session_factory=session_factory,
                    )

            logger.info(
                f"Summarized {summarized}/{len(chunk_data)} chunks for book {book_id} (up to spine {up_to_spine_index})"
            )

            # Phase 3: check if all chunks are now summarized and update flag
            async with session_factory() as db:
                unsummarized_result = await db.execute(
                    select(sa_func.count())
                    .select_from(BookTextChunk)
                    .where(
                        BookTextChunk.book_id == bid,
                        BookTextChunk.summary.is_(None),
                    )
                )
                if unsummarized_result.scalar() == 0:
                    await db.execute(
                        update(Book).where(Book.id == bid).values(is_summarized=True)
                    )
                    await db.commit()
    finally:
        try:
            await lock.release()
        except Exception:
            pass
        await client.aclose()


@celery.task(
    name="app.tasks.summarize.summarize_chunks",
    bind=True,
    max_retries=2,
)
def summarize_chunks(self, book_id: str, up_to_spine_index: int | None = None) -> None:
    """Celery wrapper for _run_summarize_chunks.

    Also auto-triggers embed_book_summary after completion.
    """
    try:
        from app.celeryapp import run_async

        run_async(_run_summarize_chunks(book_id, up_to_spine_index))

        # Auto-embed book summary after summarization completes
        from app.tasks.embed import embed_book_summary

        embed_book_summary.delay(book_id)
    except Exception as exc:
        logger.exception(f"summarize_chunks failed for book {book_id}")
        raise self.retry(exc=exc, countdown=60 * (self.request.retries + 1)) from exc
