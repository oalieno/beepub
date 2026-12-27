"""Checking a password, and setting one.

Every place a password is given asks here: the login form, OPDS,
KOReader's sync, and the form that changes it. So one limit on guessing
(services/login_throttle.py) holds for all of them together, and three
things are true of each:

- Hashing happens in two threads of its own. It takes a good part of a
  second, and everything else goes on meanwhile.
- No database connection is held while it does, or while a check waits
  for its turn. (Each function here that waits gives the caller's back
  first, by committing: call it with nothing half done.)
- A wrong password is answered after the same time whether or not there
  is an account of that name. For a name nobody has nothing is hashed,
  only waited, so made-up names cost no work.
"""

import asyncio
import enum
import ipaddress
import statistics
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.config import settings
from app.models.api_token import ApiToken
from app.models.user import User
from app.schemas.auth import MAX_USERNAME_LENGTH
from app.services import sessions
from app.services.auth import (
    derive_kosync_key_hash,
    hash_password,
    kosync_key,
    verify_password,
)
from app.services.login_throttle import Count, count_for, digest

_threads = ThreadPoolExecutor(max_workers=2, thread_name_prefix="password")


async def _in_a_thread[T](function: Callable[..., T], *args: str) -> T:
    return await asyncio.get_running_loop().run_in_executor(_threads, function, *args)


# --- Checking ---------------------------------------------------------------


class Answer(enum.Enum):
    RIGHT = enum.auto()
    WRONG = enum.auto()
    # Not looked at: too many different wrong ones lately.
    LOCKED = enum.auto()


async def check(
    db: AsyncSession,
    user: User | None,
    username: str,
    secret: str,
    *,
    key: bool = False,
    device: str | None = None,
    when_right: Callable[[], None] | None = None,
) -> Answer:
    """Whether ``secret`` is this account's password (with ``key``, the
    key KOReader makes of it). ``user`` is None when nobody has the name.

    ``device`` names one that has signed in to the account before: it has
    a count of its own. Right only means right for ``user`` as it was
    read — ask ``unchanged`` before acting on it.
    """
    await db.commit()
    count = _count_for(user, username, secret, key, device)
    password = digest("key" if key else "password", secret)
    checking = count.checking.get(password)
    if checking is None:
        if count.used_up():
            return Answer.LOCKED
        if count.is_wrong(password):
            return Answer.WRONG
        stored = None
        if user is not None:
            stored = user.kosync_key_hash if key else user.password_hash
        # A task of its own: the check goes on, and counts, even if whoever
        # asked has gone. And the same password asked again meanwhile (a
        # page of covers, all at once) waits for this one.
        checking = asyncio.create_task(
            _check(count, password, secret, stored, when_right)
        )
        count.checking[password] = checking
    return Answer.RIGHT if await asyncio.shield(checking) else Answer.WRONG


async def _check(
    count: Count,
    password: str,
    secret: str,
    stored: str | None,
    when_right: Callable[[], None] | None,
) -> bool:
    try:
        async with count.turn:
            started = time.monotonic()
            if stored is not None and await _compare(secret, stored):
                if when_right is not None:
                    when_right()
                return True
            count.record_wrong(password)
            await asyncio.sleep(started + await _answer_time() - time.monotonic())
            return False
    finally:
        del count.checking[password]


# How long the latest comparisons took, in seconds.
_took: deque[float] = deque(maxlen=20)
_ANSWER_SECONDS = 0.5
# The hash of a password nobody has; something to time a comparison with.
_NOBODYS_HASH = "$2b$12$UJDkCkPN7Vyn459OyaKtd.W//FT0KD5asfzLK5O9sBkbk2bwZCjF."


async def _compare(secret: str, stored: str) -> bool:
    started = time.monotonic()
    right = await _in_a_thread(verify_password, secret, stored)
    _took.append(time.monotonic() - started)
    return right


async def _answer_time() -> float:
    """How long a wrong password is given: longer than a comparison takes
    here, so that the answer does not show whether there was one."""
    if not _took:
        await _compare("", _NOBODYS_HASH)
    return max(_ANSWER_SECONDS, 1.5 * statistics.median(_took))


def _count_for(
    user: User | None, username: str, secret: str, key: bool, device: str | None
) -> Count:
    if user is not None and _published(user, secret, key):
        # Everyone knows it, so there is nothing to guess: it does not
        # wait, or stop, for what others have tried.
        device = "whoever read the login page"
    return count_for(user, username, device)


def _published(user: User, secret: str, key: bool) -> bool:
    """Whether this is the demo account's password, as the login page
    shows it to everyone."""
    known = settings.demo_password
    return (
        settings.demo_mode
        and bool(known)
        and user.username == settings.demo_username
        and secret == (kosync_key(known) if key else known)
    )


async def find_account(db: AsyncSession, username: str) -> User | None:
    if len(username) > MAX_USERNAME_LENGTH or "\x00" in username:
        # Nobody can have such a name, and the database would not take it.
        return None
    result = await db.execute(select(User).where(User.username == username))
    return result.scalar_one_or_none()


async def unchanged(
    db: AsyncSession, user: User, *, lock: Literal["share", "change"] | None = None
) -> bool:
    """Read the account again: whether it is still there, with the password
    it had when ``user`` was read. ``user`` is brought up to date.

    ``lock`` keeps it that way until the caller commits: "share" for a
    login about to be written down, which a change of password then waits
    for (and ends); "change" for the change itself."""
    password_hash = user.password_hash
    query = (
        select(User).where(User.id == user.id).execution_options(populate_existing=True)
    )
    if lock is not None:
        query = query.with_for_update(read=lock == "share", key_share=lock == "change")
    current = (await db.execute(query)).scalar_one_or_none()
    return current is not None and current.password_hash == password_hash


# --- E-readers ---------------------------------------------------------------
#
# An e-reader sends its password with every request: a page of a catalog
# and its covers is fifty of them. Once checked, the password is known
# again without hashing — but only from the e-reader that gave it, and
# only while that one has not been guessing. If a remembered password were
# known from anybody, anybody could try as many as they liked.
#
# What tells e-readers apart is where they ask from and what they call
# themselves. That can be imitated; it earns the imitator a count of its
# own, and nothing else.

_MAX_READERS = 50

# account → e-reader → what it gave, and the hash it was right for
_readers: dict[uuid.UUID, OrderedDict[str, str]] = {}


def _reader(request: Request, key: bool) -> str:
    address = request.client.host if request.client else ""
    try:
        ip = ipaddress.ip_address(address)
        if isinstance(ip, ipaddress.IPv6Address) and not ip.ipv4_mapped:
            # A device changes the second half of its address daily.
            address = str(ipaddress.ip_network((ip, 64), strict=False))
    except ValueError:
        pass
    return digest(
        "key" if key else "password", address, request.headers.get("User-Agent", "")
    )


async def account_for_e_reader(
    request: Request, db: AsyncSession, username: str, secret: str, *, key: bool = False
) -> User | None:
    """The account an e-reader's request signs in to, if it does."""
    user = await find_account(db, username)
    if user is None:
        await check(db, None, username, secret, key=key)
        return None
    reader = _reader(request, key)
    readers = _readers.setdefault(user.id, OrderedDict())
    right = _right_for(user, secret, key)

    def device() -> str | None:
        return f"e-reader {reader}" if reader in readers else None

    def remembered() -> bool:
        if readers.get(reader) != right:
            return False
        return not _count_for(user, username, secret, key, device()).used_up()

    def remember() -> None:
        readers[reader] = right
        while len(readers) > _MAX_READERS:
            readers.popitem(last=False)

    if not remembered():
        await db.commit()
        # (Asked again: another cover of the same page may have been first.)
        if not remembered():
            answer = await check(
                db,
                user,
                username,
                secret,
                key=key,
                device=device(),
                when_right=remember,
            )
            if answer is not Answer.RIGHT or not await unchanged(db, user):
                return None
    if reader in readers:
        readers.move_to_end(reader)
    return user if user.is_active else None


def _right_for(user: User, secret: str, key: bool) -> str:
    return digest((user.kosync_key_hash if key else user.password_hash) or "", secret)


def forget_e_readers() -> None:
    _readers.clear()


# --- Setting -----------------------------------------------------------------


def _hashes(password: str) -> tuple[str, str]:
    return hash_password(password), derive_kosync_key_hash(password)


async def hashes_of(db: AsyncSession, password: str) -> tuple[str, str]:
    """What an account keeps of its password: ``password_hash`` and
    ``kosync_key_hash``."""
    await db.commit()
    return await _in_a_thread(_hashes, password)


async def kosync_key_hash_of(db: AsyncSession, password: str) -> str:
    await db.commit()
    return await _in_a_thread(derive_kosync_key_hash, password)


async def replace(
    db: AsyncSession, user: User, hashes: tuple[str, str], *, revoke_api_tokens: bool
) -> None:
    """Give the account a new password and end what the old one opened:
    every login and, if asked, every API token. The caller has the account
    locked (``unchanged``), and commits."""
    user.password_hash, user.kosync_key_hash = hashes
    await sessions.end_all_sessions(db, user.id)
    if revoke_api_tokens:
        await db.execute(delete(ApiToken).where(ApiToken.user_id == user.id))
