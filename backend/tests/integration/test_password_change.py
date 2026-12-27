"""Changing a password shuts everyone else out: what was opened with the
old one ends, and the device that did the changing notices nothing."""

import asyncio
import hashlib

import bcrypt
import pytest
from sqlalchemy import func, select

from app.database import AsyncSessionLocal
from app.models.api_token import ApiToken
from app.models.session import UserSession
from app.models.user import User
from tests.integration.conftest import ADMIN_CREDENTIALS, USER_CREDENTIALS, _api_client

pytestmark = pytest.mark.integration

READER = USER_CREDENTIALS["username"]
OLD = USER_CREDENTIALS["password"]
NEW = "a-new-password-456"


@pytest.fixture(autouse=True)
def cheap_hashes(monkeypatch):
    salt = bcrypt.gensalt
    monkeypatch.setattr(bcrypt, "gensalt", lambda: salt(4))


async def _me(client, **kwargs) -> int:
    return (await client.get("/api/auth/me", **kwargs)).status_code


async def _opds(client, password: str) -> int:
    return (await client.get("/opds", auth=(READER, password))).status_code


async def _kosync(client, password: str) -> int:
    key = hashlib.md5(password.encode()).hexdigest()
    headers = {"x-auth-user": READER, "x-auth-key": key}
    return (await client.get("/kosync/users/auth", headers=headers)).status_code


async def _new_token(client, name: str = "assistant") -> str:
    response = await client.post("/api/tokens", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["token"]


async def _token_works(client, token: str) -> bool:
    response = await client.get(
        "/api/tokens/verify", headers={"Authorization": f"Bearer {token}"}
    )
    return response.status_code == 200


async def _change(client, old: str = OLD, new: str = NEW, **more):
    return await client.put(
        "/api/auth/change-password",
        json={"current_password": old, "new_password": new, **more},
    )


async def _reset(admin_client, user_client, new: str = NEW):
    me = (await user_client.get("/api/auth/me")).json()
    return await admin_client.put(
        f"/api/admin/users/{me['id']}/password", json={"new_password": new}
    )


async def _logins(username: str = READER) -> int:
    async with AsyncSessionLocal() as db:
        return await db.scalar(
            select(func.count(UserSession.id))
            .join(User, User.id == UserSession.user_id)
            .where(User.username == username)
        )


@pytest.mark.parametrize("by", ["the user", "an admin"])
async def test_nothing_opened_with_the_old_password_stays_open(
    admin_client, user_client, by
):
    copied = dict(user_client.cookies)
    token = await _new_token(user_client)
    async with _api_client() as phone, _api_client() as thief:
        login = await phone.post("/api/auth/login", data=USER_CREDENTIALS)
        assert login.status_code == 200
        thief.cookies.update(copied)
        assert await _me(thief) == 200
        # Checked once, and so remembered.
        assert await _opds(thief, OLD) == 200
        assert await _kosync(thief, OLD) == 200

        if by == "the user":
            changed = await _change(user_client)
        else:
            changed = await _reset(admin_client, user_client)
        assert changed.status_code == 200, changed.text

        assert await _me(phone) == 401
        assert await _me(thief) == 401
        assert (await thief.post("/api/auth/refresh")).status_code == 401
        assert not await _token_works(thief, token)
        assert await _opds(thief, OLD) == 401
        assert await _kosync(thief, OLD) == 401
        assert await _opds(thief, NEW) == 200
        assert await _kosync(thief, NEW) == 200


async def test_the_device_that_changed_it_stays_signed_in(user_client):
    before = dict(user_client.cookies)
    changed = await _change(user_client)
    assert changed.status_code == 200, changed.text
    # A browser, by its cookies — and its other tabs, which share them.
    assert user_client.cookies["token"] != before["token"]
    assert await _me(user_client) == 200
    assert (await user_client.post("/api/auth/refresh")).status_code == 200
    # The app, by the answer.
    tokens = changed.json()
    async with _api_client() as app:
        bearer = {"Authorization": f"Bearer {tokens['access_token']}"}
        assert await _me(app, headers=bearer) == 200
        renewed = await app.post(
            "/api/auth/refresh", headers={"X-Refresh-Token": tokens["refresh_token"]}
        )
        assert renewed.status_code == 200
    assert await _logins() == 1


async def test_a_wrong_current_password_ends_nothing(user_client):
    token = await _new_token(user_client)
    assert (await _change(user_client, old="not-it")).status_code == 400
    assert await _me(user_client) == 200
    assert await _token_works(user_client, token)


async def test_api_tokens_are_kept_when_asked(admin_client, user_client):
    kept = await _new_token(user_client)
    changed = await _change(user_client, revoke_api_tokens=False)
    assert changed.status_code == 200, changed.text
    assert await _token_works(user_client, kept)


async def test_only_that_account_s_tokens_and_logins_end(admin_client, user_client):
    theirs = await _new_token(admin_client)
    assert (await _change(user_client)).status_code == 200
    assert await _token_works(admin_client, theirs)
    assert await _me(admin_client) == 200


@pytest.mark.parametrize("by", ["the user", "an admin"])
async def test_a_login_under_way_does_not_outlive_the_change(
    admin_client, user_client, by
):
    """Logins with the old password, sent just before, during and after."""

    async def login(password: str, after: float) -> dict | None:
        await asyncio.sleep(after)
        async with _api_client() as client:
            answer = await client.post(
                "/api/auth/login", data={"username": READER, "password": password}
            )
            return dict(client.cookies) if answer.status_code == 200 else None

    for old, new in [(OLD, NEW), (NEW, OLD), (OLD, NEW)]:
        if by == "the user":
            change = _change(user_client, old=old, new=new)
        else:
            change = _reset(admin_client, user_client, new=new)
        changed, *logins = await asyncio.gather(
            change, *[login(old, after=n * 0.004) for n in range(12)]
        )
        assert changed.status_code == 200, changed.text
        for cookies in filter(None, logins):
            async with _api_client() as client:
                client.cookies.update(cookies)
                assert await _me(client) == 401
        if by == "an admin":
            assert await _logins() == 0
            user_client.cookies.update(await login(new, after=0))
        assert await _logins() == 1


async def test_a_token_made_during_the_change_does_not_outlive_it(user_client):
    """By somebody with a copy of the login."""
    async with _api_client() as thief:
        for round_ in range(3):
            old, new = (OLD, NEW) if round_ % 2 == 0 else (NEW, OLD)
            thief.cookies.clear()
            thief.cookies.update(dict(user_client.cookies))

            async def make(n: int, round_=round_):
                await asyncio.sleep(n * 0.003)
                return await thief.post("/api/tokens", json={"name": f"{round_} {n}"})

            changed, *made = await asyncio.gather(
                _change(user_client, old=old, new=new), *[make(n) for n in range(15)]
            )
            assert changed.status_code == 200, changed.text
            assert {r.status_code for r in made} <= {201, 401}
            async with AsyncSessionLocal() as db:
                assert await db.scalar(select(func.count(ApiToken.id))) == 0


async def test_two_changes_at_once_leave_one_password_and_one_login(user_client):
    async with _api_client() as phone:
        await phone.post("/api/auth/login", data=USER_CREDENTIALS)
        here, there = await asyncio.gather(
            _change(user_client, new="from-the-browser"),
            _change(phone, new="from-the-phone-1"),
        )
        # The later one finds that the password it knew is not it any more
        # — or that it has been signed out.
        statuses = sorted([here.status_code, there.status_code])
        assert statuses[0] == 200 and statuses[1] in (400, 401)
        assert await _logins() == 1
        won = "from-the-browser" if here.status_code == 200 else "from-the-phone-1"
        async with _api_client() as client:
            answer = await client.post(
                "/api/auth/login", data={"username": READER, "password": won}
            )
            assert answer.status_code == 200


async def test_a_request_of_a_login_that_just_ended_is_no_server_error(user_client):
    """The other tabs go on asking while the password is changed. Those
    that are too late are told so (401), and ask again with the new
    cookies."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    old_tab = {"Authorization": f"Bearer {user_client.cookies['token']}"}
    long_ago = datetime.now(UTC) - timedelta(days=1)
    async with AsyncSessionLocal() as db:
        # (Not used for a day, so each request notes that it is now.)
        await db.execute(update(UserSession).values(last_used_at=long_ago))
        await db.commit()

    async def tab(after: float) -> int:
        await asyncio.sleep(after)
        async with _api_client() as client:
            return await _me(client, headers=old_tab)

    changed, *tabs = await asyncio.gather(
        _change(user_client), *[tab(n * 0.003) for n in range(20)]
    )
    assert changed.status_code == 200, changed.text
    assert set(tabs) <= {200, 401}
    assert await _me(user_client) == 200


async def test_the_admin_signed_in_is_not_affected_by_a_reset(
    admin_client, user_client
):
    mine = await _new_token(admin_client)
    assert (await _reset(admin_client, user_client)).status_code == 200
    assert await _me(admin_client) == 200
    assert await _token_works(admin_client, mine)
    missing = "00000000-0000-0000-0000-000000000000"
    response = await admin_client.put(
        f"/api/admin/users/{missing}/password", json={"new_password": NEW}
    )
    assert response.status_code == 404
    assert response.json()["code"] == "user_not_found"
    admin = ADMIN_CREDENTIALS
    async with _api_client() as client:
        response = await client.post("/api/auth/login", data=admin)
        assert response.status_code == 200
