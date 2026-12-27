from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin

if TYPE_CHECKING:
    from app.models.bookshelf import BookshelfBook
    from app.models.library import LibraryBook
    from app.models.reading import Highlight, UserBookInteraction
    from app.models.tag import BookTag
    from app.models.user import User
    from app.models.work import Work


def _search_fold(expression: str):
    """A stored generated column holding ``expression`` (see Book)."""
    return mapped_column(Text, Computed(expression, persisted=True), deferred=True)


class Book(Base, TimestampMixin):
    __tablename__ = "books"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # NULL file_path = physical book (format="physical"): a paper copy
    # tracked for status/rating/notes only. Everything that opens the file
    # must gate on file_path being present.
    file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    format: Mapped[str] = mapped_column(String(10), nullable=False, default="epub")
    cover_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # KOReader's kosync document digest of file_path (services/partial_md5).
    partial_md5: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Books uploaded in another format (mobi, azw3, fb2, txt, cbz, cbr, cb7) are
    # converted to an EPUB at ingest — that EPUB is file_path, so every
    # consumer stays EPUB-only. The uploaded source is kept here for download.
    original_path: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # EPUB original metadata
    epub_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    epub_authors: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    epub_publisher: Mapped[str | None] = mapped_column(String(255), nullable=True)
    epub_language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    epub_isbn: Mapped[str | None] = mapped_column(String(20), nullable=True)
    epub_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    epub_published_date: Mapped[str | None] = mapped_column(String(50), nullable=True)
    epub_series: Mapped[str | None] = mapped_column(String(500), nullable=True)
    epub_series_index: Mapped[float | None] = mapped_column(Float, nullable=True)
    epub_tags: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)

    # Manual overrides (take priority in display)
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    authors: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    publisher: Mapped[str | None] = mapped_column(String(255), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_date: Mapped[str | None] = mapped_column(String(50), nullable=True)
    series: Mapped[str | None] = mapped_column(String(500), nullable=True)
    series_index: Mapped[float | None] = mapped_column(Float, nullable=True)
    tags: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    # Where each override's current value came from — {"description":
    # "readmoo", "title": "manual", ...}; a cleared override loses its key.
    field_sources: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Search-folded copies of the search columns (migration 065): stored
    # generated columns, so beepub_norm() runs when a book is written and
    # never while searching — its Traditional→Simplified map makes it far
    # too slow to evaluate per row. Trigram-indexed; read only inside SQL
    # (services/book_search.py), hence deferred. The expressions here
    # document the columns; the migration is what defines them.
    title_norm: Mapped[str | None] = _search_fold("beepub_norm(title)")
    epub_title_norm: Mapped[str | None] = _search_fold("beepub_norm(epub_title)")
    authors_norm: Mapped[str | None] = _search_fold(
        "beepub_norm(beepub_join_authors(authors))"
    )
    epub_authors_norm: Mapped[str | None] = _search_fold(
        "beepub_norm(beepub_join_authors(epub_authors))"
    )
    series_norm: Mapped[str | None] = _search_fold("beepub_norm(series)")
    epub_series_norm: Mapped[str | None] = _search_fold("beepub_norm(epub_series)")
    tags_norm: Mapped[str | None] = _search_fold(
        "beepub_norm(beepub_join_authors(tags))"
    )
    epub_tags_norm: Mapped[str | None] = _search_fold(
        "beepub_norm(beepub_join_authors(epub_tags))"
    )
    # What identifies the book's series within a library: the name shown,
    # trimmed (of the full-width space too) and lower-cased; NULL for a
    # book in no series. Stored and indexed (migration 068, which defines
    # it) so every query reads one definition. For SQL only, hence
    # deferred: in Python use services.series.series_key_of.
    series_key: Mapped[str | None] = mapped_column(
        Text,
        Computed(
            "nullif(lower(btrim(coalesce(series, epub_series))), '')", persisted=True
        ),
        deferred=True,
    )
    # All eight, newline-separated — one column for the substring tiers to
    # read. A folded string never contains whitespace, so a pattern
    # cannot match across two fields.
    search_norm: Mapped[str | None] = _search_fold(
        " || E'\\n' || ".join(
            f"coalesce({expr}, '')"
            for expr in (
                "beepub_norm(title)",
                "beepub_norm(epub_title)",
                "beepub_norm(beepub_join_authors(authors))",
                "beepub_norm(beepub_join_authors(epub_authors))",
                "beepub_norm(series)",
                "beepub_norm(epub_series)",
                "beepub_norm(beepub_join_authors(tags))",
                "beepub_norm(beepub_join_authors(epub_tags))",
            )
        )
    )

    word_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_image_book: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    # Job status flags — maintained by Celery tasks, used by /api/admin/jobs
    has_text: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    is_summarized: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    has_embedding: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    has_tags: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    metadata_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    # (Indexed by migration 037, descending.)
    popularity_score: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )

    # Work grouping (editions of the same logical work)
    work_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("works.id", ondelete="SET NULL"), nullable=True
    )

    calibre_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    calibre_added_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # mtime of the EPUB file at last sync — used to detect Calibre edits
    # (cover/xhtml changes) so we can re-extract text and bust caches.
    epub_mtime: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Who added the book, wherever it is moved: they may convert it
    # (access.may_convert_book). Nulled when that user is deleted.
    added_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # Relationships
    work: Mapped[Work | None] = relationship(
        "Work", back_populates="books", foreign_keys=[work_id]
    )
    uploader: Mapped[User] = relationship("User", foreign_keys=[added_by])
    library_books: Mapped[list[LibraryBook]] = relationship(
        "LibraryBook", back_populates="book", cascade="all, delete-orphan"
    )
    external_metadata: Mapped[list[ExternalMetadata]] = relationship(
        "ExternalMetadata", back_populates="book", cascade="all, delete-orphan"
    )
    interactions: Mapped[list[UserBookInteraction]] = relationship(
        "UserBookInteraction", back_populates="book", cascade="all, delete-orphan"
    )
    highlights: Mapped[list[Highlight]] = relationship(
        "Highlight", back_populates="book", cascade="all, delete-orphan"
    )
    bookshelf_books: Mapped[list[BookshelfBook]] = relationship(
        "BookshelfBook", back_populates="book", cascade="all, delete-orphan"
    )
    book_tags: Mapped[list[BookTag]] = relationship(
        "BookTag",
        back_populates="book",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    @property
    def has_original(self) -> bool:
        """A copy as uploaded exists apart from the EPUB that is read."""
        return self.original_path is not None

    @property
    def display_title(self) -> str | None:
        return self.title or self.epub_title

    @property
    def display_authors(self) -> list[str] | None:
        return self.authors or self.epub_authors

    @property
    def display_series(self) -> str | None:
        return self.series or self.epub_series

    @property
    def display_series_index(self) -> float | None:
        if self.series is not None:
            return self.series_index
        return self.epub_series_index

    @property
    def display_tags(self) -> list[str] | None:
        """The owner's tags, else the file's. What the pages show for a
        book with none of its own is ``book_tags``."""
        return self.tags if self.tags is not None else self.epub_tags


class ExternalMetadata(Base):
    __tablename__ = "external_metadata"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    book_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("books.id", ondelete="CASCADE"), nullable=False
    )
    # Plugin name (drop-in plugins mean no DB enum — the registry is the
    # source of truth for valid values).
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # SQL consumers (popularity, the ratings UI) keep real columns; the
    # rest of the plugin's BookRecord lives in `record`. record NULL =
    # "searched, not found" marker.
    rating: Mapped[float | None] = mapped_column(Numeric(3, 2), nullable=True)
    rating_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    readers_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reviews: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    record: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # Relationships
    book: Mapped[Book] = relationship("Book", back_populates="external_metadata")

    __table_args__ = (
        __import__("sqlalchemy").UniqueConstraint(
            "book_id", "source", name="uq_external_metadata_book_source"
        ),
    )
