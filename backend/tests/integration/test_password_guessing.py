"""The limit on guessing a password (services/passwords.py, login_throttle.py):
that it holds, whom it stops, and what checking a password costs others."""

import asyncio
import hashlib
import statistics
import time

import bcrypt
import pytest

from app.config import settings
from app.database import engine
from app.services import login_throttle, passwords
from tests.integration.conftest import ADMIN_CREDENTIALS, USER_CREDENTIALS, _api_client

pytestmark = pytest.mark.integration

LIMIT = 10
NEW_PASSWORD = "a-new-password-456"
READER = USER_CREDENTIALS["username"]
RIGHT = USER_CREDENTIALS["password"]


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    """Cheap hashes and prompt answers, for the tests that are not about
    how long it takes."""
    salt = bcrypt.gensalt
    monkeypatch.setattr(bcrypt, "gensalt", lambda: salt(4))
    monkeypatch.setattr(passwords, "_ANSWER_SECONDS", 0)
    passwords._took.clear()
    passwords._took.append(0.01)


@pytest.fixture
def checked(monkeypatch):
    """Every password that was compared with a hash."""
    seen: list[bytes] = []
    real = bcrypt.checkpw

    def compare(password, hashed):
        seen.append(password)
        return real(password, hashed)

    monkeypatch.setattr(bcrypt, "checkpw", compare)
    return seen


# --- The three ways in -------------------------------------------------------


async def web(client, name, password, **headers):
    response = await client.post(
        "/api/auth/login",
        data={"username": name, "password": password},
        headers=headers,
    )
    return response.status_code


async def opds(client, name, password, **headers):
    response = await client.get("/opds", auth=(name, password), headers=headers)
    return response.status_code


async def kosync(client, name, password, **headers):
    key = hashlib.md5(password.encode()).hexdigest()
    credentials = {"x-auth-user": name, "x-auth-key": key}
    response = await client.get(
        "/kosync/users/auth", headers={**credentials, **headers}
    )
    return response.status_code


WAYS = [web, opds, kosync]


async def use_up_the_guesses(client, name=READER, **headers):
    for n in range(LIMIT):
        assert await opds(client, name, f"wrong-{n}", **headers) == 401


KOBO = {"X-Forwarded-For": "192.0.2.7", "User-Agent": "KOReader/2026.10"}
STRANGER = {"X-Forwarded-For": "198.51.100.9", "User-Agent": "curl/8"}


# --- The limit holds ---------------------------------------------------------


@pytest.mark.parametrize("way", WAYS)
async def test_guesses_sent_at_once_are_limited_too(user_client, client, checked, way):
    checked.clear()
    guesses = [f"guess-{n}" for n in range(40)]
    guesses[30] = RIGHT
    answers = await asyncio.gather(*[way(client, READER, g) for g in guesses])
    assert 200 not in answers
    assert len(checked) <= LIMIT


async def test_the_three_ways_in_share_one_limit(user_client, client):
    for n in range(4):
        assert await web(client, READER, f"web-{n}") == 401
        assert await opds(client, READER, f"opds-{n}") == 401
    for n in range(2):
        assert await kosync(client, READER, f"kosync-{n}") == 401
    assert await web(client, READER, RIGHT) == 429
    assert await opds(client, READER, RIGHT) == 401
    assert await kosync(client, READER, RIGHT) == 401


async def test_made_up_names_do_not_make_room_for_more_guesses(
    user_client, client, monkeypatch, checked
):
    monkeypatch.setattr(login_throttle, "_MAX_NAMES", 5)
    await use_up_the_guesses(client)
    checked.clear()
    for n in range(20):
        assert await opds(client, f"nobody-{n}", "x") == 401
    assert checked == []  # they cost nothing either
    assert len(login_throttle._names) == 5
    assert await web(client, READER, RIGHT) == 429


async def test_an_account_of_a_similar_name_does_not_clear_the_count(
    admin_client, user_client, client
):
    """Names are told apart by case, so "reader" and "Reader" are two
    people, and one signing in says nothing about the other's guesses."""
    other = {"username": READER.upper(), "password": "another-password-1"}
    created = await admin_client.post("/api/admin/users", json=other)
    assert created.status_code == 201, created.text
    for n in range(LIMIT):
        assert await web(client, READER, f"guess-{n}") == 401
        assert await web(client, other["username"], other["password"]) == 200
    assert await web(client, READER, "one-more") == 429


async def test_signing_in_elsewhere_does_not_clear_the_count(user_client, client):
    for n in range(LIMIT - 1):
        assert await web(client, READER, f"guess-{n}") == 401
    async with _api_client() as phone:
        assert await web(phone, READER, RIGHT) == 200
    async with _api_client() as thief:
        assert await web(thief, READER, "guess-9") == 401
        assert await web(thief, READER, "guess-10") == 429


@pytest.mark.parametrize("way", [opds, kosync])
async def test_a_remembered_password_cannot_be_guessed(user_client, client, way):
    """An e-reader's password is remembered, so as not to be hashed for
    every cover. Whoever sends it from elsewhere is still guessing."""
    assert await way(client, READER, RIGHT, **KOBO) == 200
    for n in range(LIMIT):
        assert await way(client, READER, f"guess-{n}", **STRANGER) == 401
    assert await way(client, READER, RIGHT, **STRANGER) == 401


async def test_imitating_an_e_reader_gives_ten_guesses_and_no_more(
    user_client, client, checked
):
    assert await opds(client, READER, RIGHT, **KOBO) == 200
    checked.clear()
    guesses = [f"guess-{n}" for n in range(40)]
    guesses[30] = RIGHT
    answers = await asyncio.gather(*[opds(client, READER, g, **KOBO) for g in guesses])
    assert 200 not in answers
    assert len(checked) <= LIMIT


async def test_a_few_devices_count_by_themselves_and_no_more(
    user_client, client, monkeypatch
):
    """Somebody who once had the password signed in many times over, and
    now guesses with every device it was given."""
    monkeypatch.setattr(login_throttle, "_MAX_DEVICES", 2)
    devices = []
    for _ in range(4):
        response = await client.post("/api/auth/login", data=USER_CREDENTIALS)
        devices.append({"X-Device-Token": response.json()["device_token"]})
    answers = [
        await web(client, READER, f"guess-{d}-{n}", **device)
        for d, device in enumerate(devices)
        for n in range(LIMIT)
    ]
    assert answers.count(401) == 3 * LIMIT  # two devices, and the strangers


async def test_the_current_password_cannot_be_guessed_without_end(user_client, checked):
    async def change(current):
        response = await user_client.put(
            "/api/auth/change-password",
            json={"current_password": current, "new_password": NEW_PASSWORD},
        )
        return response.status_code, response.json().get("code")

    checked.clear()
    for n in range(LIMIT):
        assert await change(f"guess-{n}") == (400, "wrong_password")
    assert await change("one-more") == (429, "too_many_attempts")
    assert await change(RIGHT) == (429, "too_many_attempts")
    assert len(checked) == LIMIT


async def test_a_guess_is_counted_even_if_nobody_waits_for_the_answer(
    user_client, client, monkeypatch
):
    monkeypatch.setattr(passwords, "_ANSWER_SECONDS", 0.2)
    for n in range(LIMIT):
        attempt = asyncio.create_task(web(client, READER, f"guess-{n}"))
        await asyncio.sleep(0.05)
        attempt.cancel()
        await asyncio.gather(attempt, return_exceptions=True)
    assert await web(client, READER, RIGHT) == 429


# --- Real devices are not in the way of it ------------------------------------


@pytest.mark.parametrize("way", [opds, kosync])
async def test_a_page_of_covers_is_one_check(user_client, client, checked, way):
    checked.clear()
    burst = [way(client, READER, RIGHT, **KOBO) for _ in range(50)]
    assert set(await asyncio.gather(*burst)) == {200}
    assert len(checked) == 1
    # The next page needs none.
    assert await way(client, READER, RIGHT, **KOBO) == 200
    assert len(checked) == 1


async def test_an_e_reader_with_an_old_password_is_one_wrong_one(
    user_client, client, checked
):
    checked.clear()
    burst = [opds(client, READER, "the-old-one", **KOBO) for _ in range(50)]
    assert set(await asyncio.gather(*burst)) == {401}
    for _ in range(20):
        assert await opds(client, READER, "the-old-one", **KOBO) == 401
        assert await kosync(client, READER, "the-old-one", **KOBO) == 401
    assert len(checked) == 2  # (KOReader's key is another value)
    assert await web(client, READER, RIGHT) == 200


async def test_an_e_reader_is_not_forgotten_on_another_network(user_client, client):
    """Its address says nothing about whether the password is right."""
    for n in range(60):
        away = {**KOBO, "X-Forwarded-For": f"203.0.113.{n}"}
        assert await opds(client, READER, RIGHT, **away) == 200
    assert await opds(client, READER, RIGHT, **KOBO) == 200


# --- Nobody can lock someone else out ------------------------------------------


async def test_strangers_lock_out_only_strangers(user_client, client):
    async with _api_client() as browser:
        assert await web(browser, READER, RIGHT) == 200
        await browser.post("/api/auth/logout")
        assert await opds(client, READER, RIGHT, **KOBO) == 200
        assert await kosync(client, READER, RIGHT, **KOBO) == 200

        await use_up_the_guesses(client, **STRANGER)

        # Somebody at a device nobody has signed in with waits.
        assert await web(client, READER, RIGHT) == 429
        # The browser, the e-reader and its sync do not.
        assert await web(browser, READER, RIGHT) == 200
        assert await opds(client, READER, RIGHT, **KOBO) == 200
        assert await kosync(client, READER, RIGHT, **KOBO) == 200


async def test_the_app_says_in_a_header_that_it_was_here_before(user_client, client):
    response = await client.post("/api/auth/login", data=USER_CREDENTIALS)
    device = {"X-Device-Token": response.json()["device_token"]}
    client.cookies.clear()
    await use_up_the_guesses(client, **STRANGER)
    assert await web(client, READER, RIGHT) == 429
    assert await web(client, READER, RIGHT, **device) == 200


async def test_a_device_is_known_to_the_account_it_signed_in_to(user_client, client):
    """Having an account of one's own is no way past another's limit; nor
    is another kind of token."""
    response = await client.post("/api/auth/login", data=ADMIN_CREDENTIALS)
    client.cookies.clear()
    tokens = response.json()
    await use_up_the_guesses(client, **STRANGER)
    for token in (tokens["device_token"], tokens["access_token"], "made-up"):
        assert await web(client, READER, RIGHT, **{"X-Device-Token": token}) == 429


async def test_a_device_token_opens_nothing(user_client, client):
    response = await client.post("/api/auth/login", data=USER_CREDENTIALS)
    client.cookies.clear()
    token = response.json()["device_token"]
    for headers in (
        {"Authorization": f"Bearer {token}"},
        {"Cookie": f"token={token}; refresh_token={token}"},
        {"X-Refresh-Token": token},
    ):
        assert (await client.get("/api/auth/me", headers=headers)).status_code == 401
        refreshed = await client.post("/api/auth/refresh", headers=headers)
        assert refreshed.status_code == 401


async def test_a_browser_signed_in_since_before_is_known_once_it_signs_out(
    user_client, client
):
    """Logins older than this: the browser has no device cookie."""
    for cookie in list(user_client.cookies.jar):
        if cookie.name.startswith("device_"):
            user_client.cookies.jar.clear(cookie.domain, cookie.path, cookie.name)
    assert (await user_client.post("/api/auth/logout")).status_code == 200
    await use_up_the_guesses(client, **STRANGER)
    assert await web(user_client, READER, RIGHT) == 200


async def test_strangers_cannot_keep_the_owner_from_changing_the_password(
    user_client, client
):
    await use_up_the_guesses(client, **STRANGER)
    response = await user_client.put(
        "/api/auth/change-password",
        json={"current_password": RIGHT, "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 200, response.text
    # And with the new password the count starts from nothing.
    assert await web(client, READER, NEW_PASSWORD) == 200


async def test_an_admin_reset_lifts_the_lock(admin_client, user_client, client):
    await use_up_the_guesses(client, **STRANGER)
    assert await web(client, READER, RIGHT) == 429
    me = (await user_client.get("/api/auth/me")).json()
    response = await admin_client.put(
        f"/api/admin/users/{me['id']}/password", json={"new_password": NEW_PASSWORD}
    )
    assert response.status_code == 200, response.text
    assert await web(client, READER, NEW_PASSWORD) == 200


async def test_a_password_tried_before_it_was_the_right_one_works(
    admin_client, user_client, client
):
    """Entered in KOReader first and on the web second, or reset by an
    admin to one of those the user had tried."""
    for way in WAYS:
        assert await way(client, READER, NEW_PASSWORD) == 401
    response = await user_client.put(
        "/api/auth/change-password",
        json={"current_password": RIGHT, "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 200, response.text
    for way in WAYS:
        assert await way(client, READER, NEW_PASSWORD) == 200

    assert await opds(client, READER, "the-next-one") == 401
    me = (await user_client.get("/api/auth/me")).json()
    await admin_client.put(
        f"/api/admin/users/{me['id']}/password", json={"new_password": "the-next-one"}
    )
    for way in WAYS:
        assert await way(client, READER, "the-next-one") == 200


async def test_a_key_that_came_before_there_was_one_works_after_signing_in(
    user_client, client
):
    """An account from before KOReader's sync gets its key at the next
    login in a browser. What KOReader sent until then was not wrong."""
    from sqlalchemy import update

    from app.database import AsyncSessionLocal
    from app.models.user import User

    async with AsyncSessionLocal() as db:
        await db.execute(update(User).values(kosync_key_hash=None))
        await db.commit()
    assert await kosync(client, READER, RIGHT, **KOBO) == 401
    assert await web(client, READER, RIGHT) == 200
    assert await kosync(client, READER, RIGHT, **KOBO) == 200


async def test_the_demo_account_cannot_be_locked(
    user_client, client, monkeypatch, checked
):
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "demo_username", READER)
    monkeypatch.setattr(settings, "demo_password", RIGHT)
    # Visitors who only say they look like the one who signed in.
    assert await opds(client, READER, RIGHT, **KOBO) == 200
    for headers in (STRANGER, KOBO):
        await use_up_the_guesses(client, **headers)
    for way in WAYS:
        async with _api_client() as visitor:
            assert await way(visitor, READER, RIGHT) == 200
            await visitor.post("/api/auth/logout")
            # Nothing is left in a visitor's browser to know it by.
            assert not [c for c in visitor.cookies if c.startswith("device_")]
            assert await way(visitor, READER, RIGHT, **KOBO) == 200
    # Others in the demo are ordinary accounts, and other passwords
    # ordinary guesses.
    checked.clear()
    assert await web(client, READER, "guess") == 429
    await use_up_the_guesses(client, name=ADMIN_CREDENTIALS["username"])
    admin = ADMIN_CREDENTIALS
    assert await web(client, admin["username"], admin["password"]) == 429
    assert len(checked) == LIMIT


# --- What it costs others -------------------------------------------------------


@pytest.fixture
def slow(monkeypatch):
    """Hashing that takes long enough to be noticed, and what was going on
    while it did: database connections in use."""
    connections: list[int] = []
    check, make = bcrypt.checkpw, bcrypt.hashpw

    def slowly(function):
        def run(*args):
            time.sleep(0.4)
            connections.append(engine.pool.checkedout())
            return function(*args)

        return run

    monkeypatch.setattr(bcrypt, "checkpw", slowly(check))
    monkeypatch.setattr(bcrypt, "hashpw", slowly(make))
    return connections


async def test_checking_a_password_holds_up_nobody(
    admin_client, user_client, client, slow
):
    me = (await user_client.get("/api/auth/me")).json()
    await admin_client.put("/api/admin/settings", json={"registration_enabled": "true"})
    slow.clear()

    places = {
        "login": web(client, READER, RIGHT),
        "wrong login": web(client, READER, "wrong"),
        "opds": opds(client, READER, RIGHT, **KOBO),
        "kosync": kosync(client, READER, RIGHT, **KOBO),
        "register": client.post(
            "/api/auth/register", json={"username": "new", "password": "x" * 12}
        ),
        "create user": admin_client.post(
            "/api/admin/users", json={"username": "made", "password": "x" * 12}
        ),
        "change": user_client.put(
            "/api/auth/change-password",
            json={"current_password": RIGHT, "new_password": NEW_PASSWORD},
        ),
        "reset": admin_client.put(
            f"/api/admin/users/{me['id']}/password", json={"new_password": "y" * 12}
        ),
    }
    for place, request in places.items():
        slow.clear()
        task = asyncio.create_task(request)
        longest = 0.0
        while not task.done():
            started = time.monotonic()
            assert (await admin_client.get("/api/health")).status_code == 200
            await asyncio.sleep(0.01)
            longest = max(longest, time.monotonic() - started)
        answer = await task
        assert getattr(answer, "status_code", answer) in (200, 201, 401), place
        assert slow, place  # (it did hash)
        assert longest < 0.3, f"{place} held up another request for {longest:.2f}s"
        assert set(slow) == {0}, f"{place} kept a connection while hashing"


async def test_many_waiting_for_a_check_keep_no_connection(
    user_client, client, monkeypatch
):
    monkeypatch.setattr(passwords, "_ANSWER_SECONDS", 60)
    names = (READER, "nobody")
    waiting = [
        asyncio.create_task(opds(client, name, f"guess-{n}"))
        for n in range(9)
        for name in names
    ]
    checks: list[asyncio.Task] = []
    for _ in range(1000):
        accounts = [a.strangers for a in login_throttle._accounts.values()]
        counts = [*accounts, *login_throttle._names.values()]
        checks = [check for count in counts for check in count.checking.values()]
        if len(checks) == len(waiting):
            break
        await asyncio.sleep(0.01)
    assert len(checks) == len(waiting)
    assert engine.pool.checkedout() == 0

    for task in [*waiting, *checks]:
        task.cancel()
    await asyncio.gather(*waiting, *checks, return_exceptions=True)


@pytest.mark.parametrize("way", WAYS)
async def test_the_time_an_answer_takes_does_not_tell_whether_an_account_exists(
    user_client, client, monkeypatch, slow, way
):
    monkeypatch.setattr(passwords, "_ANSWER_SECONDS", 0.6)

    async def seconds(name, guesses):
        started = time.monotonic()
        await asyncio.gather(*[way(client, name, guess) for guess in guesses])
        return time.monotonic() - started

    there, nobody = [], []
    for n in range(3):
        there.append(await seconds(READER, [f"one-{n}"]))
        nobody.append(await seconds("nobody", [f"one-{n}"]))
    assert abs(statistics.median(there) - statistics.median(nobody)) < 0.1

    # Nor do several at once, which wait for one another.
    several = [f"several-{n}" for n in range(3)]
    difference = await seconds(READER, several) - await seconds("nobody", several)
    assert abs(difference) < 0.3
