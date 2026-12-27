"""Which libraries and books a user may see, and whose text they may
rewrite.

The one place the rule is written. Every way into the data — the web
API, OPDS, kosync, MCP, device sync — asks here, so a new one cannot
get it subtly different.

The rule: an admin sees everything. Anyone else sees every library they
have not been excluded from (``user_library_exclusions``), and a book
when it is in at least one such library.

A book's file is shared, so rewriting its text (as Traditional Chinese)
is for an admin and for whoever added the book, while they may upload.
"""

import uuid

from fastapi import HTTPException
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors
from app.models.book import Book
from app.models.library import Library, LibraryBook, UserLibraryExclusion
from app.models.user import User, UserRole


def accessible_libraries_condition(user: User):
    """A WHERE condition on ``Library`` rows the user may see — or
    ``True`` for an admin, who needs no filter."""
    if user.role == UserRole.admin:
        return True
    return ~exists(
        select(UserLibraryExclusion.library_id).where(
            UserLibraryExclusion.user_id == user.id,
            UserLibraryExclusion.library_id == Library.id,
        )
    )


def accessible_library_ids_select(user: User):
    """SELECT of the ids of the libraries the user may see."""
    stmt = select(Library.id)
    cond = accessible_libraries_condition(user)
    if cond is not True:
        stmt = stmt.where(cond)
    return stmt


def accessible_book_ids_select(user: User):
    """SELECT of the ids of the books the user may see.

    Every list and search builds on this instead of writing the
    exclusion filter again.
    """
    stmt = select(LibraryBook.book_id).join(
        Library, Library.id == LibraryBook.library_id
    )
    cond = accessible_libraries_condition(user)
    if cond is not True:
        stmt = stmt.where(cond)
    return stmt


async def get_accessible_library(
    library_id: uuid.UUID, user: User, db: AsyncSession
) -> Library:
    """The library, or 404 when there is none and 403 when it is not
    the user's to see."""
    library = (
        await db.execute(select(Library).where(Library.id == library_id))
    ).scalar_one_or_none()
    if not library:
        raise errors.LIBRARY_NOT_FOUND()
    if user.role == UserRole.admin:
        return library
    excluded = await db.scalar(
        select(
            exists().where(
                UserLibraryExclusion.library_id == library_id,
                UserLibraryExclusion.user_id == user.id,
            )
        )
    )
    if excluded:
        raise errors.ACCESS_DENIED()
    return library


async def can_access_book(book_id: uuid.UUID, user: User, db: AsyncSession) -> bool:
    if user.role == UserRole.admin:
        return True
    # (EXISTS, not a fetched row: a book can be in several libraries.)
    return bool(
        await db.scalar(
            select(
                accessible_book_ids_select(user)
                .where(LibraryBook.book_id == book_id)
                .exists()
            )
        )
    )


async def get_accessible_book(book_id: uuid.UUID, user: User, db: AsyncSession) -> Book:
    """The book, or 404 when there is none and 403 when it is not the
    user's to see."""
    book = (
        await db.execute(select(Book).where(Book.id == book_id))
    ).scalar_one_or_none()
    if not book:
        raise errors.BOOK_NOT_FOUND()
    if not await can_access_book(book_id, user, db):
        raise errors.ACCESS_DENIED()
    return book


def may_convert_book(book: Book, user: User) -> bool:
    """Whether this user may convert the book to Traditional Chinese. About
    the user only: that they see the book, and that it is of a kind that
    can be converted, is asked elsewhere.

    Who added it is the book's own column. The one on its place in a library
    (``LibraryBook.added_by``) names the admin once one has moved the book.
    """
    if user.role == UserRole.admin:
        return True
    # (Nobody's once the account that added it is gone: an admin's then.)
    return user.can_upload and book.added_by == user.id


async def get_books(db: AsyncSession, ids: list[uuid.UUID]) -> list[Book]:
    """The books, in the order asked; 404 naming any that do not exist.
    No access check: for the admin's bulk actions."""
    found = {b.id: b for b in await db.scalars(select(Book).where(Book.id.in_(ids)))}
    missing = [str(i) for i in ids if i not in found]
    if missing:
        raise HTTPException(
            status_code=404, detail=f"Books not found: {', '.join(missing)}"
        )
    return [found[i] for i in ids]
