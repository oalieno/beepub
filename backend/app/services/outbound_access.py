"""Where the server may connect beyond public addresses, and where it was
kept from connecting.

The list is the admins' and holds for everything that goes through
app.outbound: OPDS catalogs, covers and book data sources. It is read for
each piece of work, so a change counts from the next request on.

Being blocked is told to whoever asked, and kept here for the admins for a
week: work done in the background has nobody else to tell. Redis is enough
for that; losing it loses only the notes.
"""

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import redis.asyncio as aioredis
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors
from app.config import settings as app_config
from app.models.settings import AppSetting
from app.outbound import (
    ALLOWLIST_SETTING,
    Allowlist,
    Blocked,
    EntryError,
    EntryProblem,
    Reason,
    normal_entry,
)

logger = logging.getLogger(__name__)

_NOTES_KEY = "beepub:outbound:blocked"
_NOTES_KEPT = timedelta(days=7)
_MOST_NOTES = 50

Wanted = Literal["catalog", "cover", "source"]


class WantedBy(BaseModel):
    kind: Wanted
    # The catalog's name, or the source's.
    name: str | None = None


class BlockedHost(BaseModel):
    host: str
    reason: Reason
    addresses: list[str]
    wanted_by: list[WantedBy]
    at: datetime


# --------------------------------------------------------------------------
# The list
# --------------------------------------------------------------------------


async def _stored(db: AsyncSession, *, lock: bool = False) -> AppSetting | None:
    query = select(AppSetting).where(AppSetting.key == ALLOWLIST_SETTING)
    return await db.scalar(query.with_for_update() if lock else query)


async def allowed_entries(db: AsyncSession) -> list[str]:
    setting = await _stored(db)
    return setting.value.split("\n") if setting and setting.value else []


async def get_allowlist(db: AsyncSession) -> Allowlist:
    return Allowlist.parse("\n".join(await allowed_entries(db)))


async def allow(db: AsyncSession, text: str) -> list[str]:
    """Add an entry. Raises, in the reader's words, for what cannot be one."""
    try:
        entry = normal_entry(text)
    except EntryError as exc:
        raise {
            EntryProblem.INVALID: errors.ALLOWLIST_INVALID,
            EntryProblem.NOT_PRIVATE: errors.ALLOWLIST_NOT_PRIVATE,
            EntryProblem.NEVER: errors.ALLOWLIST_NEVER,
        }[exc.problem]() from None
    setting = await _stored(db, lock=True)
    if setting is None:
        db.add(AppSetting(key=ALLOWLIST_SETTING, value=entry))
    elif entry not in setting.value.split("\n"):
        setting.value = f"{setting.value}\n{entry}".strip()
    await db.commit()
    return await allowed_entries(db)


async def disallow(db: AsyncSession, entry: str) -> list[str]:
    setting = await _stored(db, lock=True)
    if setting is not None:
        kept = [line for line in setting.value.split("\n") if line != entry]
        setting.value = "\n".join(kept)
    await db.commit()
    return await allowed_entries(db)


# --------------------------------------------------------------------------
# What was blocked
# --------------------------------------------------------------------------


@asynccontextmanager
async def _redis() -> AsyncIterator[aioredis.Redis]:
    client = aioredis.from_url(app_config.redis_url, decode_responses=True)
    try:
        yield client
    finally:
        await client.aclose()


def blocked_error(exc: Blocked, **options: Any) -> errors.ApiError:
    """What the one who asked is told: the host, and why."""
    return errors.OUTBOUND_BLOCKED(
        **{
            "detail": str(exc),
            "about": {"host": exc.host, "reason": exc.reason},
            **options,
        }
    )


async def note_blocked(exc: Blocked, kind: Wanted, name: str | None = None) -> None:
    """Keep it for the admins. Never raises: the one who asked is told
    either way."""
    note = {
        "host": exc.host,
        "reason": exc.reason,
        "addresses": exc.addresses,
        "kind": kind,
        "name": name,
        "at": datetime.now(UTC).isoformat(),
    }
    field = f"{kind}|{name or ''}|{exc.host}"
    try:
        async with _redis() as client:
            await client.hset(_NOTES_KEY, field, json.dumps(note))
            await client.expire(_NOTES_KEY, _NOTES_KEPT)
            # A redirect can name any host: the oldest make room.
            if await client.hlen(_NOTES_KEY) > _MOST_NOTES:
                notes = await client.hgetall(_NOTES_KEY)
                by_age = sorted(notes, key=lambda f: json.loads(notes[f])["at"])
                await client.hdel(_NOTES_KEY, *by_age[:-_MOST_NOTES])
    except Exception:
        logger.exception("Could not note that %s was blocked", exc.host)


async def _notes(allowed: Allowlist) -> list[dict[str, Any]]:
    """The notes that still hold, newest first: not those of a host that has
    been allowed since."""
    try:
        async with _redis() as client:
            notes = [json.loads(note) for note in await client.hvals(_NOTES_KEY)]
    except Exception:
        logger.exception("Could not read what was blocked")
        return []
    since = (datetime.now(UTC) - _NOTES_KEPT).isoformat()
    notes = [
        note
        for note in notes
        if note["at"] > since
        and (
            note["reason"] == Reason.NEVER
            or not allowed.has(note["host"], note["addresses"])
        )
    ]
    return sorted(notes, key=lambda note: note["at"], reverse=True)


async def recently_blocked(allowed: Allowlist) -> list[BlockedHost]:
    """By host, with all that wanted it."""
    hosts: dict[str, BlockedHost] = {}
    for note in await _notes(allowed):
        wanted = WantedBy(kind=note["kind"], name=note["name"])
        if host := hosts.get(note["host"]):
            host.wanted_by.append(wanted)
        else:
            hosts[note["host"]] = BlockedHost(**note, wanted_by=[wanted])
    return list(hosts.values())


async def blocked_sources(allowed: Allowlist) -> dict[str, BlockedHost]:
    """The last host that each book data source was kept from."""
    sources: dict[str, BlockedHost] = {}
    for note in await _notes(allowed):
        if note["kind"] == "source" and note["name"] not in sources:
            sources[note["name"]] = BlockedHost(**note, wanted_by=[])
    return sources


async def forget_source(name: str) -> None:
    """A source has answered: what kept the server from it is over."""
    try:
        async with _redis() as client:
            fields = await client.hkeys(_NOTES_KEY)
            if over := [f for f in fields if f.startswith(f"source|{name}|")]:
                await client.hdel(_NOTES_KEY, *over)
    except Exception:
        logger.debug("Could not clear the notes on %s", name)
