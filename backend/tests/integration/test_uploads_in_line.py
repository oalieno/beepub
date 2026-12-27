"""Books are read two at a time: the uploads that wait keep nobody else from
being served, and all of them arrive."""

import asyncio
import threading
import time

import pytest

from app.services import ingest
from app.services.conversions import AT_ONCE
from tests.integration.util import create_library, upload_epub

pytestmark = pytest.mark.integration


async def test_many_uploads_at_once(admin_client, monkeypatch):
    library_id = await create_library(admin_client)
    go_on = threading.Event()
    begun = []
    read = ingest._read_upload

    def slowly(*args, **kwargs):
        begun.append(threading.current_thread().name)
        go_on.wait(60)
        return read(*args, **kwargs)

    monkeypatch.setattr(ingest, "_read_upload", slowly)
    # (More than there are connections to the database.)
    uploads = [
        asyncio.create_task(upload_epub(admin_client, library_id)) for _ in range(25)
    ]
    try:
        await asyncio.sleep(3)  # for all of them to get in line
        began = time.monotonic()
        for _ in range(5):
            assert (await admin_client.get("/api/libraries")).status_code == 200
        assert time.monotonic() - began < 5
        assert len(begun) == AT_ONCE
    finally:
        go_on.set()
    books = await asyncio.gather(*uploads)
    assert len({book["id"] for book in books}) == 25
