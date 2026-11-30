"""What a reader has read: the activity calendar, the yearly numbers and
goal, and the list of the books they have a status for.

Same ``/api/books`` prefix as the rest (the URLs predate the split), and
registered before ``books.router``: these paths are fixed words where
that router has ``/{book_id}``.
"""

import logging
from datetime import date, timedelta
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    Query,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import coalesce

from app import errors
from app.database import get_db
from app.deps import get_current_user
from app.models.book import Book
from app.models.reading import ReadingActivity, UserBookInteraction
from app.models.user import User
from app.schemas.book import (
    PaginatedBooksWithInteraction,
)
from app.schemas.reading import (
    ReadingActivityOut,
    ReadingGoalUpdate,
    ReadingStatsOut,
)
from app.services.access import (
    accessible_book_ids_select,
)
from app.services.book_cards import book_cards
from app.services.settings import today_in_app_timezone

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/books", tags=["books"])


@router.get("/reading-activity", response_model=list[ReadingActivityOut])
async def get_reading_activity(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    year: int = Query(None),
):
    from datetime import date as date_type

    if year is None:
        year = date_type.today().year
    from sqlalchemy import extract

    # One row per date: devices each own their rows, the heatmap shows the sum.
    result = await db.execute(
        select(
            ReadingActivity.date,
            func.sum(ReadingActivity.seconds).label("seconds"),
        )
        .where(
            ReadingActivity.user_id == current_user.id,
            extract("year", ReadingActivity.date) == year,
        )
        .group_by(ReadingActivity.date)
        .order_by(ReadingActivity.date)
    )
    return [{"date": r.date, "seconds": r.seconds} for r in result.all()]


@router.get("/reading-stats", response_model=ReadingStatsOut)
async def get_reading_stats(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Get reading streak and goal progress for the current user."""
    today = await today_in_app_timezone(db)

    # Fetch all reading days ordered by date desc. Summed across devices —
    # the streak helpers require DISTINCT dates (a duplicate date would
    # reset the longest-streak walk).
    result = await db.execute(
        select(
            ReadingActivity.date,
            func.sum(ReadingActivity.seconds).label("seconds"),
        )
        .where(ReadingActivity.user_id == current_user.id)
        .group_by(ReadingActivity.date)
        .having(func.sum(ReadingActivity.seconds) > 0)
        .order_by(ReadingActivity.date.desc())
    )
    rows = result.all()

    today_seconds = 0
    dates_with_reading: list[date] = []
    for row in rows:
        if row.date == today:
            today_seconds = row.seconds
        dates_with_reading.append(row.date)

    # Compute current streak (Duolingo-style: grace if not read today yet)
    current_streak = _compute_streak(dates_with_reading, today)

    # Compute longest streak
    longest_streak = _compute_longest_streak(dates_with_reading)

    return ReadingStatsOut(
        current_streak=current_streak,
        longest_streak=max(longest_streak, current_streak),
        today_seconds=today_seconds,
        goal_seconds=current_user.daily_reading_goal_seconds,
    )


def _compute_streak(dates: list[date], today: date) -> int:
    """Count consecutive days with reading, starting from today or yesterday."""
    if not dates:
        return 0

    # Start from today; if no reading today, try yesterday (grace period)
    expected = today
    if dates[0] != today:
        expected = today - timedelta(days=1)

    streak = 0
    for d in dates:
        if d == expected:
            streak += 1
            expected -= timedelta(days=1)
        elif d < expected:
            break
    return streak


def _compute_longest_streak(dates: list[date]) -> int:
    """Find the longest consecutive run in a desc-sorted list of dates."""
    if not dates:
        return 0

    longest = 1
    current = 1
    for i in range(1, len(dates)):
        if dates[i] == dates[i - 1] - timedelta(days=1):
            current += 1
            longest = max(longest, current)
        else:
            current = 1
    return longest


@router.put("/reading-goal", response_model=ReadingStatsOut)
async def update_reading_goal(
    body: ReadingGoalUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Set, update, or remove the daily reading goal."""
    if body.goal_seconds is not None and (
        body.goal_seconds < 60 or body.goal_seconds > 86400
    ):
        raise errors.GOAL_OUT_OF_RANGE()

    current_user.daily_reading_goal_seconds = body.goal_seconds
    await db.commit()

    # Return updated stats
    return await get_reading_stats(current_user, db)


@router.get("/me", response_model=PaginatedBooksWithInteraction)
async def list_my_books(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    reading_status: str | None = Query(None, alias="status"),
    favorite: bool | None = Query(None),
    sort: str = Query("last_read_at"),
    order: str = Query("desc"),
    limit: int = Query(60, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """The books this reader has a status, favorite or place for.

    Each edition of a Work is a book of its own here, with its own status
    and progress: two being read are two cards, and each opens at its own
    place. Only the library's grouped list folds editions together.
    """
    if sort not in {"last_read_at", "updated_at", "display_title"}:
        sort = "last_read_at"
    if order not in {"asc", "desc"}:
        order = "desc"

    mine = (
        select(Book)
        .join(UserBookInteraction, UserBookInteraction.book_id == Book.id)
        .where(
            UserBookInteraction.user_id == current_user.id,
            Book.id.in_(accessible_book_ids_select(current_user)),
        )
    )
    if reading_status is not None:
        mine = mine.where(UserBookInteraction.reading_status == reading_status)
    if favorite is not None:
        mine = mine.where(UserBookInteraction.is_favorite == favorite)

    total = (
        await db.execute(
            select(func.count()).select_from(mine.with_only_columns(Book.id).subquery())
        )
    ).scalar() or 0
    if total == 0:
        return PaginatedBooksWithInteraction(items=[], total=0)

    if sort == "last_read_at":
        sort_col = UserBookInteraction.reading_progress["last_read_at"].astext
    elif sort == "updated_at":
        sort_col = UserBookInteraction.updated_at
    else:
        sort_col = coalesce(Book.title, Book.epub_title)
    sort_expr = sort_col.desc() if order == "desc" else sort_col.asc()

    books = (
        await db.scalars(
            mine.order_by(sort_expr.nullslast(), Book.id).limit(limit).offset(offset)
        )
    ).all()
    items = await book_cards(db, current_user.id, books)

    return PaginatedBooksWithInteraction(items=items, total=total)
