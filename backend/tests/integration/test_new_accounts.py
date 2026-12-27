"""A library can be closed to new accounts: they start out excluded from
it. What an account that exists may see is changed on its own page only."""

import asyncio
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import select, text

from app.database import AsyncSessionLocal
from app.models.library import Library, UserLibraryExclusion
from app.models.user import User, UserRole
from app.services.new_accounts import start_account, start_library
from tests.integration.conftest import _api_client

pytestmark = pytest.mark.integration


async def _ok(response):
    assert response.status_code in (200, 201), response.text
    return response.json()


async def _library(admin_client, name: str, **fields) -> str:
    created = await admin_client.post("/api/libraries", json={"name": name, **fields})
    return (await _ok(created))["id"]


def _credentials(username: str) -> dict[str, str]:
    return {"username": username, "password": f"{username}-password-123"}


async def _create(admin_client, username: str) -> str:
    made = await admin_client.post("/api/admin/users", json=_credentials(username))
    return (await _ok(made))["id"]


async def _register(admin_client, username: str) -> str:
    """An account made by its owner, with registration open."""
    await _ok(
        await admin_client.put(
            "/api/admin/settings", json={"registration_enabled": "true"}
        )
    )
    async with _api_client() as visitor:
        made = await visitor.post("/api/auth/register", json=_credentials(username))
    return (await _ok(made))["id"]


async def _sees(username: str) -> set[str]:
    async with _api_client() as client:
        await _ok(await client.post("/api/auth/login", data=_credentials(username)))
        return {lib["name"] for lib in await _ok(await client.get("/api/libraries"))}


async def test_a_library_is_open_to_everyone_unless_told_otherwise(admin_client):
    await _create(admin_client, "before")
    library = await _ok(await admin_client.post("/api/libraries", json={"name": "A"}))
    assert library["open_to_new_users"] is True
    await _create(admin_client, "after")
    assert await _sees("before") == await _sees("after") == {"A"}


@pytest.mark.parametrize("arrive", [_create, _register])
async def test_a_new_account_starts_out_without_a_closed_library(admin_client, arrive):
    await _library(admin_client, "Open")
    closed = await _library(admin_client, "Closed", open_to_new_users=False)
    user_id = await arrive(admin_client, "newcomer")
    assert await _sees("newcomer") == {"Open"}

    # The admin sees which it is, in the lists and on the user's page...
    listed = await _ok(await admin_client.get("/api/libraries"))
    assert {lib["name"]: lib["open_to_new_users"] for lib in listed} == {
        "Open": True,
        "Closed": False,
    }
    access = f"/api/admin/users/{user_id}/library-access"
    assert {
        lib["library_name"]: (lib["excluded"], lib["open_to_new_users"])
        for lib in await _ok(await admin_client.get(access))
    } == {"Open": (False, True), "Closed": (True, False)}

    # ...and opens it to them there.
    await _ok(await admin_client.put(access, json={"excluded_library_ids": []}))
    assert await _sees("newcomer") == {"Open", "Closed"}
    # Theirs only: the next account starts out without it.
    await arrive(admin_client, "another")
    assert await _sees("another") == {"Open"}
    assert (await admin_client.get(f"/api/libraries/{closed}")).status_code == 200


async def test_a_library_created_closed_is_closed_to_the_accounts_there_are(
    admin_client,
):
    await _create(admin_client, "reader")
    second_admin = await _create(admin_client, "librarian")
    await _ok(
        await admin_client.put(
            f"/api/admin/users/{second_admin}/role", json={"role": "admin"}
        )
    )
    await _library(admin_client, "Open")
    await _library(admin_client, "Closed", open_to_new_users=False)
    assert await _sees("reader") == {"Open"}
    assert await _sees("librarian") == {"Open", "Closed"}


@pytest.mark.parametrize("mode", ["sync", "copy"])
@pytest.mark.parametrize("open_to_new_users", [True, False, None])
async def test_a_linked_calibre_library_has_the_switch_too(
    admin_client, tmp_path, monkeypatch, mode, open_to_new_users
):
    """Closed before its books come in, whichever way they do."""
    from app.routers import admin as admin_router
    from app.tasks import calibre_sync

    reader_id = await _create(admin_client, "reader")
    started: list[asyncio.Task] = []

    async def closed_to() -> list[str]:
        async with AsyncSessionLocal() as db:
            return [
                str(i) for i in await db.scalars(select(UserLibraryExclusion.user_id))
            ]

    async def sync(*_args) -> None:
        started.append(asyncio.create_task(closed_to()))

    monkeypatch.setattr(admin_router, "sync_calibre_library", sync)
    monkeypatch.setattr(
        calibre_sync.link_and_copy_calibre_library,
        "delay",
        lambda *_args: started.append(asyncio.create_task(closed_to())),
    )
    (tmp_path / "metadata.db").touch()
    body = {"calibre_path": str(tmp_path), "name": "Calibre", "mode": mode}
    if open_to_new_users is not None:
        body["open_to_new_users"] = open_to_new_users
    await _ok(await admin_client.post("/api/admin/calibre/libraries", json=body))
    await asyncio.sleep(0)

    is_open = open_to_new_users is not False
    (closed_at_the_start,) = [await task for task in started]
    assert closed_at_the_start == ([] if is_open else [reader_id])
    await _create(admin_client, "newcomer")
    seen = {"Calibre"} if is_open else set()
    assert await _sees("reader") == await _sees("newcomer") == seen
    (listed,) = await _ok(await admin_client.get("/api/libraries"))
    assert listed["open_to_new_users"] is is_open


async def test_turning_the_switch_changes_nothing_for_the_accounts_there_are(
    admin_client,
):
    await _create(admin_client, "early")
    library_id = await _library(admin_client, "Stacks")

    async def turn(on: bool) -> None:
        changed = await admin_client.put(
            f"/api/libraries/{library_id}", json={"open_to_new_users": on}
        )
        assert (await _ok(changed))["open_to_new_users"] is on

    await turn(False)
    await _create(admin_client, "middle")
    assert await _sees("early") == {"Stacks"}
    assert await _sees("middle") == set()

    await turn(True)
    await _create(admin_client, "late")
    assert await _sees("early") == await _sees("late") == {"Stacks"}
    assert await _sees("middle") == set()


async def test_another_edit_leaves_the_switch_as_it_is(admin_client):
    library_id = await _library(admin_client, "Closed", open_to_new_users=False)
    renamed = await admin_client.put(
        f"/api/libraries/{library_id}", json={"name": "Annex"}
    )
    assert (await _ok(renamed))["open_to_new_users"] is False


@asynccontextmanager
async def _meanwhile(request):
    """Runs a request while the block's own transaction is open: when the
    block ends the request is waiting for that transaction, or is done."""
    async with AsyncSessionLocal() as db:
        yield db
        task = asyncio.create_task(request)
        async with AsyncSessionLocal() as watcher:
            while not task.done() and not await watcher.scalar(
                text(
                    "SELECT count(*) FROM pg_locks"
                    " WHERE locktype = 'advisory' AND NOT granted"
                )
            ):
                await watcher.execute(text("SELECT pg_sleep(0.05)"))
        await db.commit()
    await _ok(await task)


async def test_an_account_made_while_a_closed_library_is_does_not_see_it(admin_client):
    creation = admin_client.post("/api/admin/users", json=_credentials("newcomer"))
    async with _meanwhile(creation) as db:
        admin = await db.scalar(select(User).where(User.role == UserRole.admin))
        library = Library(name="Closed", open_to_new_users=False)
        db.add(library)
        await start_library(library, admin, db)
    assert await _sees("newcomer") == set()


async def test_a_closed_library_made_while_an_account_is_is_closed_to_it(admin_client):
    from app.services.auth import hash_password

    creation = admin_client.post(
        "/api/libraries", json={"name": "Closed", "open_to_new_users": False}
    )
    async with _meanwhile(creation) as db:
        credentials = _credentials("newcomer")
        user = User(
            username=credentials["username"],
            password_hash=hash_password(credentials["password"]),
            role=UserRole.user,
        )
        db.add(user)
        await start_account(user, db)
    assert await _sees("newcomer") == set()
