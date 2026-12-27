"""The hosts the server may reach on its private network (admins only)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import require_admin
from app.models.user import User
from app.outbound import Allowlist
from app.plugins.metadata import registry
from app.services.outbound_access import (
    BlockedHost,
    allow,
    allowed_entries,
    disallow,
    recently_blocked,
)

router = APIRouter(prefix="/api/admin/outbound", tags=["admin"])


class OutboundAccessOut(BaseModel):
    allowed: list[str]
    # What the server was kept from lately, and may still not reach.
    blocked: list[BlockedHost]


class AllowIn(BaseModel):
    # A host name, an IP address or a network.
    entry: str = Field(min_length=1, max_length=300)


async def _out(entries: list[str]) -> OutboundAccessOut:
    blocked = await recently_blocked(Allowlist.parse("\n".join(entries)))
    for host in blocked:
        for wanted in host.wanted_by:
            if wanted.kind == "source":
                plugin = registry.get_plugin_class(wanted.name or "")
                wanted.name = plugin.label if plugin else wanted.name
    return OutboundAccessOut(allowed=entries, blocked=blocked)


@router.get("", response_model=OutboundAccessOut)
async def get_outbound_access(
    _admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await _out(await allowed_entries(db))


@router.post("/allowed", response_model=OutboundAccessOut)
async def allow_host(
    body: AllowIn,
    _admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await _out(await allow(db, body.entry))


@router.delete("/allowed", response_model=OutboundAccessOut)
async def disallow_host(
    _admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    entry: Annotated[str, Query(max_length=300)],
):
    return await _out(await disallow(db, entry))
