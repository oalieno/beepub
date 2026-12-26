"""How much a request may send: little by default, more where a book, a
cover or a device's reading state is what is being sent — and what is
answered when it is too much, or cannot be read."""

import uuid

import pytest

from app.services import login_throttle
from app.services.storage import MAX_COVER_DOWNLOAD_SIZE
from tests.factories.epub import build_epub
from tests.integration.conftest import USER_CREDENTIALS
from tests.integration.util import create_library, upload_epub

pytestmark = pytest.mark.integration

KB = 1024
MB = 1024 * KB

APP_ORIGIN = "capacitor://localhost"
SOME_ID = uuid.UUID(int=1)


async def in_pieces(data: bytes):
    """A body sent without saying how long it is."""
    for start in range(0, len(data), 64 * KB):
        yield data[start : start + 64 * KB]


async def test_a_request_too_large_for_its_route_is_refused(user_client):
    response = await user_client.put(
        f"/api/books/{SOME_ID}/notes",
        json={"notes": "x" * 2 * MB},
        headers={"Origin": APP_ORIGIN},
    )
    assert response.status_code == 413
    # Without this the app cannot read the answer, and takes the server
    # for unreachable.
    assert response.headers["access-control-allow-origin"] == APP_ORIGIN


async def test_a_length_left_unsaid_is_counted(user_client):
    response = await user_client.put(
        f"/api/books/{SOME_ID}/notes",
        content=in_pieces(b'{"notes": "' + b"x" * 2 * MB + b'"}'),
        headers={"Origin": APP_ORIGIN, "Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert response.headers["access-control-allow-origin"] == APP_ORIGIN


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/auth/register"),
        ("POST", "/api/auth/login"),
        ("PUT", "/api/auth/change-password"),
        ("PUT", "/kosync/syncs/progress"),
    ],
)
async def test_signing_in_and_kosync_take_small_requests_only(client, method, path):
    response = await client.request(
        method, path, json={"username": "reader", "password": "x" * 20 * KB}
    )
    assert response.status_code == 413


async def test_the_largest_ordinary_request_fits(admin_client):
    """500 books given new titles in one go (the library table's find and
    replace), each title as long as a title may be."""
    ids = [str(uuid.uuid4()) for _ in range(500)]
    response = await admin_client.patch(
        "/api/books/metadata",
        json={"book_ids": ids, "titles": dict.fromkeys(ids, "書" * 500)},
    )
    assert response.status_code == 404  # read, and no such books


async def test_a_devices_highlights_fit(admin_client):
    library_id = await create_library(admin_client)
    book = await upload_epub(admin_client, library_id)
    stamp = "2026-01-01T00:00:00Z"
    highlights = [
        {
            "id": str(uuid.uuid4()),
            "cfi_range": "epubcfi(/6/4!/4/2,/1:0,/1:5)",
            "text": "書" * 2000,
            "created_at": stamp,
            "updated_at": stamp,
        }
        for _ in range(1500)
    ]
    response = await admin_client.post(
        f"/api/books/{book['id']}/sync", json={"highlights": highlights}
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["highlights"]) == 1500


async def test_a_book_larger_than_an_ordinary_request_uploads(admin_client):
    library_id = await create_library(admin_client)
    epub = build_epub(title="Long", chapters=[("One", "<p>" + "a " * 10 + "</p>")])
    # (A ZIP may have anything in front of it; this makes the file big.)
    response = await admin_client.post(
        "/api/books",
        files={"file": ("book.epub", b"\0" * 3 * MB + epub, "application/epub+zip")},
        data={"library_id": library_id},
    )
    assert response.status_code == 201, response.text


async def test_one_upload_is_one_file(admin_client):
    library_id = await create_library(admin_client)
    epub = build_epub()
    response = await admin_client.post(
        "/api/books",
        files=[
            ("file", ("one.epub", epub, "application/epub+zip")),
            ("file", ("two.epub", epub, "application/epub+zip")),
        ],
        data={"library_id": library_id},
    )
    assert response.status_code == 400


async def test_a_cover_too_large_is_told_so(admin_client):
    """A photo straight from a phone: past what a cover may be, and still
    answered in words."""
    library_id = await create_library(admin_client)
    book = await upload_epub(admin_client, library_id)
    response = await admin_client.post(
        f"/api/books/{book['id']}/cover",
        files={
            "file": ("cover.jpg", b"x" * (MAX_COVER_DOWNLOAD_SIZE * 2), "image/jpeg")
        },
    )
    assert response.status_code == 413
    assert response.json()["detail"] == "Cover image too large"


async def test_an_unreadable_request_is_not_sent_back(client):
    marker = "not-to-be-repeated"
    response = await client.post(
        "/api/auth/register",
        json={"username": [marker], "password": {marker: marker}},
    )
    assert response.status_code == 422
    assert marker not in response.text
    problems = response.json()["detail"]
    assert [p["loc"] for p in problems] == [["body", "username"], ["body", "password"]]
    assert all(set(p) == {"type", "loc", "msg"} for p in problems)


async def test_a_long_list_of_problems_is_cut_short(user_client):
    response = await user_client.post(
        "/api/books/by-digest", json={"digests": ["short"] * 400}
    )
    assert response.status_code == 422
    assert len(response.json()["detail"]) == 20


async def test_a_long_key_is_not_sent_back_whole(admin_client):
    key = "k" * 5000
    response = await admin_client.patch(
        "/api/books/metadata",
        json={"book_ids": [str(SOME_ID)], "titles": {key: "Title"}},
    )
    assert response.status_code == 422
    assert key not in response.text
    assert len(response.text) < 1000


async def test_a_name_too_long_to_be_an_account_is_a_wrong_password(
    user_client, client
):
    wrong = {**USER_CREDENTIALS, "password": "not-the-password"}
    known = await client.post("/api/auth/login", data=wrong)
    login_throttle._wrong.clear()
    long = await client.post("/api/auth/login", data={**wrong, "username": "a" * 51})
    assert (long.status_code, long.json()) == (known.status_code, known.json())
    assert long.status_code == 401
    assert not login_throttle._wrong
