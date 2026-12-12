"""A book's tags are one list: the owner's own, once they have edited it,
else the automatic ones.

``books.tags`` holds the owner's list as they wrote it, NULL until they
do; an empty list is a book they want no tags on. ``book_tags``
holds the curated vocabulary that filters, the tag pages and the
recommendations read. While a book has tags of its own, its ``book_tags``
are made from those and nothing automatic is written for it, so a wrong
tag taken off stays off. Set back to NULL, the book is on automatic tags
again.
"""

import re
import uuid
from typing import Literal

from sqlalchemy import ColumnElement, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.book import Book
from app.models.tag import BookTag, TagSource
from app.services.tag_mapping import (
    generate_tags_from_metadata,
    map_raw_tags,
    split_raw_tags,
)
from app.services.tags import TAG_LABELS, TAG_LABELS_HANS, TAG_TO_CATEGORY

Locale = Literal["en", "zh-Hant", "zh-Hans"]

# What the interface shows for a curated tag, back to the tag.
_BY_LABEL: dict[str, str] = {
    shown.lower(): slug
    for labels in (TAG_LABELS_HANS, TAG_LABELS)
    for slug, label in labels.items()
    for shown in (label, slug)
}


# Written in capitals in the English interface (frontend lib/tags.ts).
_ACRONYMS = {"ai", "bl", "cjk", "lgbtq", "rpg", "sf", "vr", "ya"}


def follows_automatic_tags() -> ColumnElement[bool]:
    """Books with no tags of their own."""
    return Book.tags.is_(None)


def curated_from_own(tags: list[str]) -> list[tuple[str, str]]:
    """The curated tags an owner's list amounts to, as (category, slug).
    All of them: the caps on automatic tags are there for noise, and what
    the owner typed is none."""
    found: dict[str, str] = {}
    for tag in tags:
        slug = _BY_LABEL.get(tag.strip().lower())
        if slug:
            found.setdefault(slug, TAG_TO_CATEGORY[slug])
            continue
        for category, mapped in map_raw_tags(split_raw_tags([tag]), capped=False):
            found.setdefault(mapped, category)
    return [(category, slug) for slug, category in found.items()]


def _label(slug: str, locale: Locale) -> str:
    if locale == "zh-Hans":
        return TAG_LABELS_HANS.get(slug, slug)
    if locale == "zh-Hant":
        return TAG_LABELS.get(slug, slug)
    return "".join(
        part.upper() if part in _ACRONYMS else part[:1].upper() + part[1:]
        for part in re.split(r"([ -])", slug)
    )


def tags_to_edit(book: Book, locale: Locale) -> list[str]:
    """The list an edit starts from: what the book shows, in the language
    it is shown in. A book no automatic tag was found for starts from its
    file's."""
    if book.tags is not None:
        return list(book.tags)
    if book.book_tags:
        return [_label(t.tag, locale) for t in book.book_tags]
    return list(book.epub_tags or [])


async def apply_own_tags(db: AsyncSession, book: Book) -> None:
    """Bring ``book_tags`` in line after ``book.tags`` changed (no commit)."""
    await db.flush()
    await db.execute(delete(BookTag).where(BookTag.book_id == book.id))
    if book.tags is not None:
        db.add_all(
            BookTag(
                id=uuid.uuid4(),
                book_id=book.id,
                tag=slug,
                category=category,
                source=TagSource.manual,
            )
            for category, slug in curated_from_own(book.tags)
        )
        # AI tags went with the rest: given back, the book is on that
        # job's list again.
        book.has_tags = False
        await db.flush()
    else:
        await generate_tags_from_metadata(db, book.id)
    await db.refresh(book, ["book_tags"])
