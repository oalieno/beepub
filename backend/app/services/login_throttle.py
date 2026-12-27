"""A limit on guessing an account's password: ten different wrong ones in
fifteen minutes. The count is kept here; services/passwords.py does the
checking, for every place a password is given.

Counted per account, not per address: the address a request claims is
the client's to write (X-Forwarded-For), an account is not. And counted
in *different* wrong passwords, not in attempts: an e-reader left with an
old password repeats one wrong value all day and must not lock its owner
out of the web, while someone guessing has to try a new value each time.
A value already known to be wrong is refused without being checked again,
so repeating it costs no password hashing either.

A count belongs to the password it was about. When the password is
changed, or an admin resets it, the count starts from nothing: that lifts
a lock, and what was wrong before may be the right one now.

A device that has signed in to the account before counts by itself, so
strangers who use up their guesses lock out only strangers. A few devices
at a time, so that somebody who once knew the password cannot have
collected a hundred of them to guess with; one more counts with the
strangers.

In memory, per process: a restart forgets, which only ever errs towards
letting someone try again.
"""

import asyncio
import hashlib
import time
import uuid
from collections import OrderedDict

from app.models.user import User

WINDOW_SECONDS = 15 * 60
MAX_WRONG_PASSWORDS = 10
_MAX_DEVICES = 10
_MAX_NAMES = 10_000


def digest(*parts: str) -> str:
    return hashlib.sha256(
        "\x00".join(parts).encode("utf-8", "surrogatepass")
    ).hexdigest()


class Count:
    """What was tried on one account by one device, or by all strangers
    together. Passwords are named by their digest."""

    def __init__(self) -> None:
        # The wrong ones → when each was tried, the longest ago first.
        self._wrong: OrderedDict[str, float] = OrderedDict()
        # The ones being checked now. They count: each may turn out
        # wrong, and a hundred sent at once are a hundred guesses.
        self.checking: dict[str, asyncio.Task[bool]] = {}
        # Held by the one whose turn it is.
        self.turn = asyncio.Lock()

    def _forget_the_old(self) -> None:
        cutoff = time.monotonic() - WINDOW_SECONDS
        while self._wrong and next(iter(self._wrong.values())) < cutoff:
            self._wrong.popitem(last=False)

    def record_wrong(self, password: str) -> None:
        self._wrong[password] = time.monotonic()
        self._wrong.move_to_end(password)

    def is_wrong(self, password: str) -> bool:
        self._forget_the_old()
        return password in self._wrong

    def used_up(self) -> bool:
        self._forget_the_old()
        return len(self._wrong.keys() | self.checking.keys()) >= MAX_WRONG_PASSWORDS

    def in_use(self) -> bool:
        self._forget_the_old()
        return bool(self._wrong or self.checking)


class _Account:
    def __init__(self, hashes: tuple[str, str | None]) -> None:
        self.hashes = hashes
        self.strangers = Count()
        self.devices: dict[str, Count] = {}

    def count(self, device: str | None) -> Count:
        if device is None:
            return self.strangers
        if device not in self.devices:
            self.devices = {d: c for d, c in self.devices.items() if c.in_use()}
            if len(self.devices) >= _MAX_DEVICES:
                return self.strangers
            self.devices[device] = Count()
        return self.devices[device]


# By account id. There are only as many as there are accounts, so none
# ever has to make room for another.
_accounts: dict[uuid.UUID, _Account] = {}
# The names nobody has, by digest (they are whatever was sent), the one
# tried longest ago first. Counted so that they are answered as accounts
# are; the oldest go when there are too many.
_names: OrderedDict[str, Count] = OrderedDict()


def count_for(user: User | None, username: str, device: str | None = None) -> Count:
    """The count that an attempt to sign in as ``user`` — None: nobody has
    this name — goes to. ``device`` names one that has signed in to the
    account before."""
    if user is None:
        return _count_for_nobody(username)
    # (Both hashes. An account from before KOReader's sync gets the second
    # at its next login, and what KOReader sent until then was refused
    # without being wrong.)
    hashes = (user.password_hash, user.kosync_key_hash)
    account = _accounts.get(user.id)
    if account is None or account.hashes != hashes:
        account = _accounts[user.id] = _Account(hashes)
    return account.count(device)


def _count_for_nobody(username: str) -> Count:
    name = digest(username)
    count = _names.pop(name, None) or Count()
    while _names:
        oldest = next(iter(_names.values()))
        if len(_names) < _MAX_NAMES and oldest.in_use():
            break
        _names.popitem(last=False)
    _names[name] = count
    return count


def forget_everything() -> None:
    _accounts.clear()
    _names.clear()
