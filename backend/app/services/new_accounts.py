"""Libraries kept from new accounts.

Who sees a library is set user by user (``UserLibraryExclusion``; the
rule is ``access.py``), and an account starts out seeing them all — but
for those with ``open_to_new_users`` off, which it starts out excluded
from. A library created with the switch off is closed to the ordinary
accounts there are as well.

The switch says how accounts and libraries start, and nothing else reads
it: turned later, it changes nothing for an account that exists.
"""

from sqlalchemy import func, insert, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.library import Library, UserLibraryExclusion
from app.models.user import User, UserRole

# The advisory lock below: any number nothing else in the app locks.
_LOCK = 72


async def one_at_a_time(db: AsyncSession) -> None:
    """Wait for whoever is creating an account or a closed library, and
    make the next one wait until this transaction ends. Otherwise two made
    at the same moment do not see each other, and the account is left with
    access to the library."""
    await db.execute(select(func.pg_advisory_xact_lock(_LOCK)))


async def start_account(user: User, db: AsyncSession) -> None:
    """Exclude an account being created from the libraries closed to new
    ones. Before the commit that creates it."""
    await db.flush()
    if user.role == UserRole.admin:
        return
    await one_at_a_time(db)
    await db.execute(
        insert(UserLibraryExclusion).from_select(
            ["user_id", "library_id"],
            select(literal(user.id), Library.id).where(
                Library.open_to_new_users.is_(False)
            ),
        )
    )


async def start_library(library: Library, admin: User, db: AsyncSession) -> None:
    """Exclude the ordinary accounts there are from a library being created
    closed. Before the commit that creates it."""
    await db.flush()
    if library.open_to_new_users:
        return
    await one_at_a_time(db)
    await db.execute(
        insert(UserLibraryExclusion).from_select(
            ["user_id", "library_id", "excluded_by"],
            select(User.id, literal(library.id), literal(admin.id)).where(
                User.role != UserRole.admin
            ),
        )
    )
