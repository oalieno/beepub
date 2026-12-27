"""Who gets to register, and what as."""

import asyncio

import pytest
from sqlalchemy import select

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.user import User, UserRole
from tests.integration.conftest import ADMIN_CREDENTIALS

pytestmark = pytest.mark.integration


async def _register(client, name: str, after: float = 0):
    await asyncio.sleep(after)
    return await client.post(
        "/api/auth/register", json={"username": name, "password": "long-enough-1"}
    )


async def _roles() -> list[UserRole]:
    async with AsyncSessionLocal() as db:
        return list(await db.scalars(select(User.role)))


@pytest.mark.parametrize("apart", [0, 0.005, 0.02, 0.05])
async def test_two_who_register_at_once_do_not_both_become_admin(client, apart):
    answers = await asyncio.gather(
        *[_register(client, f"user-{n}", after=n * apart) for n in range(4)]
    )
    assert await _roles() == [UserRole.admin]
    assert sorted(a.status_code for a in answers) == [201, 403, 403, 403]
    refused = next(a for a in answers if a.status_code == 403)
    assert refused.json()["code"] == "registration_closed"


async def test_the_same_name_twice_at_once_is_taken(admin_client, client):
    await admin_client.put("/api/admin/settings", json={"registration_enabled": "true"})
    answers = await asyncio.gather(*[_register(client, "twin") for _ in range(4)])
    assert sorted(a.status_code for a in answers) == [201, 400, 400, 400]
    refused = next(a for a in answers if a.status_code == 400)
    assert refused.json()["code"] == "username_exists"

    # An admin adding the name at that moment is told the same.
    made, registered = await asyncio.gather(
        admin_client.post(
            "/api/admin/users", json={"username": "both", "password": "long-enough-1"}
        ),
        _register(client, "both"),
    )
    assert {made.status_code, registered.status_code} in ({201, 400}, {201, 409})


async def test_nobody_registers_with_a_demo(client, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    # Not even the first one, who would be its admin; and nothing says that
    # there is no one yet.
    status = (await client.get("/api/auth/registration-status")).json()
    assert status["first_user"] is False
    assert status["registration_enabled"] is False
    response = await _register(client, "visitor")
    assert response.status_code == 403
    assert response.json()["code"] == "registration_closed"
    assert await _roles() == []


async def test_a_demo_stays_closed_whatever_its_settings_say(
    admin_client, client, monkeypatch
):
    await admin_client.put("/api/admin/settings", json={"registration_enabled": "true"})
    monkeypatch.setattr(settings, "demo_mode", True)
    status = (await client.get("/api/auth/registration-status")).json()
    assert status["registration_enabled"] is False
    assert (await _register(client, "visitor")).status_code == 403
    # Its admin can still sign in, and add people.
    login = await client.post("/api/auth/login", data=ADMIN_CREDENTIALS)
    assert login.status_code == 200
    made = await client.post(
        "/api/admin/users", json={"username": "demo", "password": "long-enough-1"}
    )
    assert made.status_code == 201


@pytest.mark.parametrize(
    ("forwarded", "secure"),
    [
        ("https", True),
        ("https, http", True),  # two proxies, the outer one with TLS
        ("http, https", False),
        ("http", False),
        ("", True),  # none: as the request itself came
    ],
)
async def test_cookies_follow_the_scheme_the_browser_used(
    admin_client, client, forwarded, secure
):
    response = await client.post(
        "/api/auth/login",
        data=ADMIN_CREDENTIALS,
        headers={"X-Forwarded-Proto": forwarded} if forwarded else {},
    )
    cookies = response.headers.get_list("set-cookie")
    assert len(cookies) >= 2
    assert all(("secure" in c.lower()) is secure for c in cookies)
