"""A limit on guessing an account's password — at the login form, and at
OPDS and kosync, which check the same password on every request.

Counted per account, not per address: the address a request claims is
the client's to write (X-Forwarded-For), an account name is not. And
counted in *different* wrong passwords, not in attempts: an e-reader
left with an old password repeats one wrong value all day and must not
lock its owner out of the web, while someone guessing has to try a new
value each time. A value already known to be wrong is refused without
being checked again, so repeating it costs no password hashing either.

In memory, per process: a restart forgets, which only ever errs towards
letting someone try again.
"""

import hashlib
import time
from collections import OrderedDict

WINDOW_SECONDS = 15 * 60
MAX_WRONG_PASSWORDS = 10
_MAX_ACCOUNTS = 10_000

# digest of an account name → {digest of a wrong password: when it was
# tried}, the account tried longest ago first. Digests, because the names
# are whatever was sent: they need not be accounts, nor short.
_wrong: OrderedDict[str, dict[str, float]] = OrderedDict()


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8", "surrogatepass")).hexdigest()


def _account(username: str) -> str:
    return _digest(username.casefold())


def _recent(username: str) -> dict[str, float]:
    key = _account(username)
    tried = _wrong.get(key)
    if not tried:
        return {}
    cutoff = time.monotonic() - WINDOW_SECONDS
    for digest in [d for d, at in tried.items() if at < cutoff]:
        del tried[digest]
    if not tried:
        del _wrong[key]
    return tried


def refused(username: str, secret: str) -> bool:
    """Whether this attempt is turned away without being checked: the
    value is one already found wrong, or the account has had its share of
    wrong ones for now."""
    tried = _recent(username)
    return _digest(secret) in tried or len(tried) >= MAX_WRONG_PASSWORDS


def locked(username: str) -> bool:
    """Whether the account has had its share of wrong passwords for now
    (for telling the person so, rather than "wrong password")."""
    return len(_recent(username)) >= MAX_WRONG_PASSWORDS


def record_wrong(username: str, secret: str) -> None:
    now = time.monotonic()
    key = _account(username)
    _wrong.setdefault(key, {})[_digest(secret)] = now
    _wrong.move_to_end(key)
    _let_go_of_the_oldest(now - WINDOW_SECONDS)


def _let_go_of_the_oldest(cutoff: float) -> None:
    """Drop the accounts whose count has run out, and, past the size the
    table may have, the ones tried longest ago — names that were never
    accounts, most likely."""
    while _wrong:
        tried = next(iter(_wrong.values()))
        if len(_wrong) <= _MAX_ACCOUNTS and max(tried.values()) >= cutoff:
            return
        _wrong.popitem(last=False)


def record_right(username: str) -> None:
    _wrong.pop(_account(username), None)
