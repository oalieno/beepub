"""A request that brings something is asked for its login first
(app/sign_in_first.py): without one it is answered before what it brings
is read, and nobody who has one, of whatever kind, is turned away."""

import base64
import hashlib
import re
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.config import settings
from app.main import app
from app.services.auth import ALGORITHM
from tests.factories.epub import build_epub
from tests.integration.conftest import ADMIN_CREDENTIALS
from tests.integration.util import create_library, upload_epub

pytestmark = pytest.mark.integration

MB = 1024 * 1024
APP_ORIGIN = "capacitor://localhost"

# Every route that is sent something, from the API's own description.
BODY_ROUTES = [
    (
        method.upper(),
        re.sub(r"\{\w+\}", str(uuid.UUID(int=1)), path),
        next(iter(operation["requestBody"]["content"])),
    )
    for path, operations in app.openapi()["paths"].items()
    for method, operation in operations.items()
    if "requestBody" in operation
]
# The ones that see to who is asking themselves.
OWN_CHECK = ("/api/auth/", "/kosync/")
SIGNED_IN_ROUTES = [r for r in BODY_ROUTES if not r[1].startswith(OWN_CHECK)]


class Body:
    """A request's body that knows how much of it the server took."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.taken = 0

    async def __aiter__(self):
        for start in range(0, len(self.data), 64 * 1024):
            piece = self.data[start : start + 64 * 1024]
            self.taken += len(piece)
            yield piece


def _token(client, **changes) -> str:
    """The client's own access token, signed again with some claims changed."""
    claims = jwt.decode(
        client.cookies["token"], settings.secret_key, algorithms=[ALGORITHM]
    )
    return jwt.encode({**claims, **changes}, settings.secret_key, algorithm=ALGORITHM)


def _expired(client) -> str:
    return _token(client, exp=datetime.now(UTC) - timedelta(minutes=1))


def _book_form(library_id: str, epub: bytes) -> tuple[bytes, str]:
    boundary = "a-boundary"
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="library_id"\r\n\r\n'
        f"{library_id}\r\n--{boundary}\r\nContent-Disposition: form-data; "
        'name="file"; filename="book.epub"\r\n'
        "Content-Type: application/epub+zip\r\n\r\n"
    )
    return (
        head.encode() + epub + f"\r\n--{boundary}--\r\n".encode(),
        f"multipart/form-data; boundary={boundary}",
    )


@pytest.mark.parametrize(("method", "path", "content_type"), SIGNED_IN_ROUTES)
async def test_nothing_is_read_without_a_login(client, method, path, content_type):
    # Both ways of sending a body: its length said first, or not at all.
    for headers in ({"Content-Length": str(MB // 2)}, {}):
        body = Body(b"x" * (MB // 2))
        response = await client.request(
            method,
            path,
            content=body,
            headers={
                "Origin": APP_ORIGIN,
                "Content-Type": f"{content_type}; boundary=x",
                **headers,
            },
        )
        assert response.status_code == 401
        assert body.taken == 0
        assert response.json() == {"detail": "Could not validate credentials"}
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.headers["access-control-allow-origin"] == APP_ORIGIN


async def test_every_route_lets_a_login_through(admin_client, client):
    """By cookie, as the web does, and by header, as the app does."""
    bearer = {"Authorization": f"Bearer {admin_client.cookies['token']}"}
    for method, path, _ in SIGNED_IN_ROUTES:
        by_cookie = await admin_client.request(method, path, json={})
        by_header = await client.request(method, path, json={}, headers=bearer)
        assert by_cookie.status_code != 401, (method, path)
        assert by_header.status_code != 401, (method, path)


async def test_an_upload_with_a_login_that_ran_out_can_be_sent_again(
    admin_client, client
):
    """The app's way through: 401 — not 413, not a dropped connection —
    then a new access token, then the same upload."""
    library_id = await create_library(admin_client)
    data, content_type = _book_form(library_id, build_epub())
    padded, _ = _book_form(library_id, b"x" * 3 * MB)

    async def upload(token: str, payload: bytes, **headers):
        body = Body(payload)
        response = await client.post(
            "/api/books",
            content=body,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": content_type,
                "Origin": APP_ORIGIN,
                **headers,
            },
        )
        return response, body

    response, body = await upload(_expired(admin_client), padded)
    assert (response.status_code, body.taken) == (401, 0)
    # Even one larger than a book may be: first the login, then the size.
    response, body = await upload(
        _expired(admin_client), padded, **{"Content-Length": str(600 * MB)}
    )
    assert (response.status_code, body.taken) == (401, 0)

    renewed = await client.post(
        "/api/auth/refresh",
        headers={"X-Refresh-Token": admin_client.cookies["refresh_token"]},
    )
    assert renewed.status_code == 200, renewed.text
    client.cookies.clear()
    response, _ = await upload(renewed.json()["access_token"], data)
    assert response.status_code == 201, response.text


async def test_what_does_not_count_as_a_login(admin_client, client):
    cases = {
        "nothing in it": "",
        "not a token": "x",
        "signed by someone else": jwt.encode(
            {"sub": str(uuid.uuid4()), "type": "access"}, "k" * 64, ALGORITHM
        ),
        "ran out": _expired(admin_client),
        "a refresh token": admin_client.cookies["refresh_token"],
        "nobody's": _token(admin_client, sub=None),
    }
    for name, token in cases.items():
        body = Body(b"{}")
        response = await client.post(
            "/api/bookshelves",
            content=body,
            headers={"Authorization": f"Bearer {token}"},
        )
        assert (response.status_code, body.taken) == (401, 0), name


async def test_a_login_that_was_ended_is_still_refused_by_the_route(
    admin_client, client
):
    """The signature is all that is looked at up front; whether the login
    still stands is the route's to say, as before."""
    bearer = {"Authorization": f"Bearer {admin_client.cookies['token']}"}
    assert (await admin_client.post("/api/auth/logout")).status_code == 200
    response = await client.post(
        "/api/bookshelves", json={"name": "Shelf"}, headers=bearer
    )
    assert response.status_code == 401


async def test_a_proxys_own_password_does_not_hide_the_cookie(admin_client):
    """A proxy in front may ask for a password of its own; the browser
    then sends that in Authorization, beside BeePub's cookie."""
    response = await admin_client.post(
        "/api/bookshelves",
        json={"name": "Shelf"},
        headers={"Authorization": "Basic cHJveHk6cGFzc3dvcmQ="},
    )
    assert response.status_code == 201, response.text


async def test_kosync_signs_in_its_own_way(admin_client, client):
    library_id = await create_library(admin_client)
    await upload_epub(admin_client, library_id)
    key = hashlib.md5(ADMIN_CREDENTIALS["password"].encode()).hexdigest()
    response = await client.put(
        "/kosync/syncs/progress",
        json={"document": "d" * 32, "progress": "/body", "percentage": 0.5},
        headers={"x-auth-user": ADMIN_CREDENTIALS["username"], "x-auth-key": key},
    )
    assert response.status_code == 200, response.text
    # KOReader shows this answer's message to a person trying to register.
    response = await client.post(
        "/kosync/users/create", json={"username": "someone", "password": key}
    )
    assert response.status_code == 403
    assert "BeePub" in response.json()["message"]


async def test_reading_over_opds_is_not_asked_for_a_token(admin_client, client):
    pair = f"{ADMIN_CREDENTIALS['username']}:{ADMIN_CREDENTIALS['password']}"
    basic = {"Authorization": "Basic " + base64.b64encode(pair.encode()).decode()}
    for path in ("/opds", "/api/opds"):
        response = await client.get(path, headers=basic)
        assert response.status_code == 200, response.text


async def test_mcp_signs_in_with_its_own_token(admin_client, client):
    from app.main import mcp_endpoint

    created = await admin_client.post("/api/tokens", json={"name": "mcp"})
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    try:
        for path in ("/mcp", "/mcp/"):
            response = await client.post(
                path,
                json=call,
                headers={
                    "Authorization": f"Bearer {created.json()['token']}",
                    "Accept": "application/json, text/event-stream",
                },
            )
            assert response.status_code == 200, response.text
    finally:
        await mcp_endpoint.aclose()


async def test_signing_in_and_out_need_no_login(client):
    created = await client.post("/api/auth/register", json=ADMIN_CREDENTIALS)
    assert created.status_code == 201, created.text
    signed_in = await client.post("/api/auth/login", data=ADMIN_CREDENTIALS)
    assert signed_in.status_code == 200, signed_in.text
    client.cookies.delete("token")
    renewed = await client.post("/api/auth/refresh")
    assert renewed.status_code == 200, renewed.text
    client.cookies.clear()
    assert (await client.post("/api/auth/logout")).status_code == 200


async def test_a_request_that_brings_nothing_is_the_routes_to_answer(client):
    """No body, nothing to protect: these go on as before."""
    path = f"/api/bookshelves/{uuid.UUID(int=1)}"
    assert (await client.delete(path)).status_code == 401
    assert (await client.post("/api/health")).status_code == 405
    assert (await client.get("/api/health")).status_code == 200
