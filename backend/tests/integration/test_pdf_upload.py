"""PDF upload: the PDF is the book's file, and what is in it is read from
the EPUB made of its pages."""

import asyncio
import base64
import hashlib
import io
import os
import uuid
import zipfile
from pathlib import Path

import pytest

from app.config import settings
from app.services import book_files
from app.services.partial_md5 import compute_partial_md5
from tests.factories.pdf import PdfOutline, PdfPage, build_pdf
from tests.integration.conftest import ADMIN_CREDENTIALS
from tests.integration.util import create_library, stored_files

PDF = build_pdf(
    [
        PdfPage(["The keeper of the lighthouse", "wrote down the weather."]),
        PdfPage(["Nobody came that winter."], size=(595, 420)),
        PdfPage(["In spring the boat returned."]),
    ],
    title="Harbour Lamps",
    author="Ada Fenwick",
    language="en",
    outline=[PdfOutline("Winter", 1)],
)


@pytest.fixture
async def library_id(admin_client) -> str:
    return await create_library(admin_client)


async def _upload(client, library_id: str, data: bytes = PDF, name="lamps.pdf"):
    return await client.post(
        "/api/books",
        files={"file": (name, data, "application/pdf")},
        data={"library_id": library_id},
    )


@pytest.fixture
async def book(admin_client, library_id) -> dict:
    response = await _upload(admin_client, library_id)
    assert response.status_code == 201, response.text
    return response.json()


async def test_the_book_is_the_pdf(admin_client, book):
    assert book["format"] == "pdf"
    assert book["epub_title"] == "Harbour Lamps"
    assert book["epub_authors"] == ["Ada Fenwick"]
    assert book["epub_language"] == "en"
    assert book["cover_path"] is not None
    assert book["file_size"] == len(PDF)
    assert not book["has_original"]

    file = await admin_client.get(f"/api/books/{book['id']}/file")
    assert file.content == PDF
    assert file.headers["content-type"] == "application/pdf"
    assert file.headers["content-disposition"].endswith(".pdf")


async def test_the_reader_reads_its_pages_and_parts_of_the_file(admin_client, book):
    content = f"/api/books/{book['id']}/content/OEBPS"
    pages = await admin_client.get(f"{content}/pages.json")
    assert pages.json() == {"pages": [[420, 595], [595, 420], [420, 595]]}
    nav = await admin_client.get(f"{content}/v3/toc.xhtml")
    assert "Winter" in nav.text

    # (Not the file itself, but a copy laid out for this.)
    whole = (await admin_client.get(f"{content}/book.pdf")).content
    copy = Path(settings.books_dir) / f"{book['id']}.reading.pdf"
    assert whole == copy.read_bytes() != PDF
    part = await admin_client.get(
        f"{content}/book.pdf",
        headers={"Range": "bytes=5-104", "Origin": "capacitor://localhost"},
    )
    assert part.status_code == 206
    assert part.content == whole[5:105]
    assert part.headers["content-range"] == f"bytes 5-104/{len(whole)}"
    assert part.headers["access-control-expose-headers"] == "Content-Range"
    assert part.headers["content-security-policy"] == "sandbox"

    listed = await admin_client.get(f"/api/books/{book['id']}/pages")
    assert [p["width"] for p in listed.json()["pages"]] == [420, 595, 420]


async def test_what_is_in_it_is_asked_for_each_time(admin_client, book):
    """The package may name other files after an update; the pages it names
    are kept for a day."""
    content = f"/api/books/{book['id']}/content/OEBPS"
    package = await admin_client.get(f"{content}/content.opf")
    assert package.headers["cache-control"] == "private, no-cache"
    again = await admin_client.get(
        f"{content}/content.opf", headers={"If-None-Match": package.headers["etag"]}
    )
    assert again.status_code == 304
    assert again.headers["cache-control"] == "private, no-cache"
    page = await admin_client.get(f"{content}/v3/page-0001.xhtml")
    assert "max-age=86400" in page.headers["cache-control"]
    text = await admin_client.get(f"{content}/v3/text.json")
    assert text.json()["pages"][1] == ["Nobody came that winter."]


async def test_the_pages_of_an_earlier_version_are_made_again(admin_client, book):
    pages = Path(settings.books_dir) / f"{book['id']}.pages.epub"
    with zipfile.ZipFile(pages, "w") as epub:
        epub.writestr("OEBPS/p0001.xhtml", "<p>The keeper</p>")
    os.utime(pages, (0, 0))
    content = f"/api/books/{book['id']}/content/OEBPS"
    # The old one goes on being read while the new one is made.
    assert (await admin_client.get(f"{content}/p0001.xhtml")).status_code == 200
    # (A copy for a device waits for it.)
    copy = await admin_client.get(f"/api/books/{book['id']}/offline")
    with zipfile.ZipFile(io.BytesIO(copy.content)) as epub:
        assert "OEBPS/v3/text.json" in epub.namelist()
    answers = await asyncio.gather(
        *[
            admin_client.get(f"{content}/{name}")
            for name in (
                "content.opf",
                "pages.json",
                "v3/text.json",
                "v3/page-0002.xhtml",
            )
        ]
    )
    assert [answer.status_code for answer in answers] == [200] * 4
    assert len([p for p in stored_files() if book["id"] in p.name]) == 4


@pytest.mark.parametrize("extracted", [True, False])
async def test_the_companion_is_told_the_pages_up_to_here(
    admin_client, book, extracted
):
    from app.database import AsyncSessionLocal
    from app.models.book import Book
    from app.services.companion import build_system_prompt
    from app.tasks.text_extract import _run_extract_book_text

    if extracted:
        await _run_extract_book_text(book["id"])

    async def told(cfi: str | None) -> str:
        async with AsyncSessionLocal() as db:
            row = await db.get_one(Book, uuid.UUID(book["id"]))
            prompt = await build_system_prompt(db, row, uuid.uuid4(), cfi)
        return prompt.split("BOOK CONTEXT:\n")[1]

    second = await told("epubcfi(/6/4!/4/2/1:0)")
    assert second.index("[Page 1]") < second.index("lighthouse")
    assert second.index("lighthouse") < second.index("[Page 2]")
    assert "Nobody came that winter." in second
    assert "spring" not in second
    assert "spring" in await told("epubcfi(/6/6!/4)")
    # A place that is not known gives nothing away.
    assert "[Page" not in await told(None)


async def test_a_pdf_that_cannot_be_laid_out_is_read_as_it_is(
    admin_client, book, monkeypatch
):
    made = []

    def fail(source, out):
        made.append(source)
        Path(out).touch()

    monkeypatch.setattr(book_files, "make_reading_copy", fail)
    for _ in range(2):
        file = await admin_client.get(f"/api/books/{book['id']}/content/OEBPS/book.pdf")
        assert file.content == PDF
    assert len(made) == 1


async def test_reading_takes_no_download_permission(
    admin_client, user_client, library_id, book
):
    users = (await admin_client.get("/api/admin/users")).json()
    users = users["items"] if isinstance(users, dict) else users
    reader = next(u for u in users if u["role"] != "admin")
    changed = await admin_client.put(
        f"/api/admin/users/{reader['id']}/permissions", json={"can_download": False}
    )
    assert changed.status_code == 200, changed.text
    url = f"/api/books/{book['id']}"
    read = await user_client.get(f"{url}/content/OEBPS/book.pdf")
    assert read.status_code == 200
    for download in ("file", "offline"):
        assert (await user_client.get(f"{url}/{download}")).status_code == 403


async def test_the_copy_for_a_device_has_the_pdf_inside(admin_client, book):
    response = await admin_client.get(f"/api/books/{book['id']}/offline")
    assert response.headers["content-type"] == "application/epub+zip"
    assert int(response.headers["content-length"]) == len(response.content)
    with zipfile.ZipFile(io.BytesIO(response.content)) as epub:
        assert epub.testzip() is None
        assert epub.read("OEBPS/book.pdf") == PDF
        assert epub.getinfo("OEBPS/book.pdf").compress_type == zipfile.ZIP_STORED
        assert epub.namelist()[0] == "mimetype"
        assert "OEBPS/v3/page-0003.xhtml" in epub.namelist()
    # The file beside the book is as it was, and nothing is left over.
    pages = os.path.join(settings.books_dir, f"{book['id']}.pages.epub")
    with zipfile.ZipFile(pages) as epub:
        assert "OEBPS/book.pdf" not in epub.namelist()
    assert len([p for p in stored_files() if book["id"] in p.name]) == 4


async def test_text_is_extracted_and_a_lost_page_file_made_again(admin_client, book):
    from app.tasks.text_extract import _run_extract_book_text

    pages = os.path.join(settings.books_dir, f"{book['id']}.pages.epub")
    os.remove(pages)
    await _run_extract_book_text(book["id"])
    assert os.path.exists(pages)
    after = (await admin_client.get(f"/api/books/{book['id']}")).json()
    assert after["is_image_book"] is False
    assert after["word_count"] >= 15


async def test_a_pdf_is_not_converted_to_traditional(admin_client, book):
    response = await admin_client.post(
        f"/api/books/{book['id']}/zh-conversion", json={"mode": "s2tw"}
    )
    assert response.status_code == 409


async def test_an_opds_catalog_offers_it_as_a_pdf(admin_client, book):
    credentials = base64.b64encode(
        f"{ADMIN_CREDENTIALS['username']}:{ADMIN_CREDENTIALS['password']}".encode()
    ).decode()
    headers = {"Authorization": f"Basic {credentials}"}
    feed = (await admin_client.get("/opds/all", headers=headers)).text
    assert 'type="application/pdf"' in feed
    file = await admin_client.get(f"/opds/books/{book['id']}/file", headers=headers)
    assert file.headers["content-type"] == "application/pdf"
    assert file.content == PDF


async def test_koreader_goes_by_page_number(admin_client, book):
    document = compute_partial_md5(
        os.path.join(settings.books_dir, f"{book['id']}.pdf")
    )
    headers = {
        "x-auth-user": ADMIN_CREDENTIALS["username"],
        "x-auth-key": hashlib.md5(ADMIN_CREDENTIALS["password"].encode()).hexdigest(),
    }
    pushed = await admin_client.put(
        "/kosync/syncs/progress",
        json={
            "document": document,
            "progress": "2",
            "percentage": 0.6667,
            "device": "kobo",
            "device_id": "X",
        },
        headers=headers,
    )
    assert pushed.status_code == 200, pushed.text
    progress = (await admin_client.get(f"/api/books/{book['id']}/progress")).json()
    assert progress["kosync"]["section_index"] == 1
    assert progress["kosync"]["xpointer"] is None

    # Read on here, and the device is told a page number in return.
    saved = await admin_client.put(
        f"/api/books/{book['id']}/progress",
        json={"cfi": "epubcfi(/6/6!/4)", "percentage": 100, "section_index": 2},
    )
    assert saved.status_code == 200, saved.text
    answer = await admin_client.get(
        f"/kosync/syncs/progress/{document}", headers=headers
    )
    assert answer.json()["progress"] == "3"


async def test_deleting_it_leaves_nothing(admin_client, library_id):
    before = stored_files()
    book = (await _upload(admin_client, library_id)).json()
    await admin_client.get(f"/api/books/{book['id']}/content/OEBPS/book.pdf")
    # (The PDF, its pages, the copy to read it from, and the cover's two.)
    assert len(stored_files() - before) == 5
    response = await admin_client.delete(f"/api/books/{book['id']}")
    assert response.status_code in (200, 204)
    assert stored_files() == before


@pytest.mark.parametrize(
    ("data", "said"),
    [
        (b"not a PDF", "The file is not a PDF, or it is damaged"),
        (build_pdf(password="dusk"), "The PDF needs a password to open"),
    ],
)
async def test_what_cannot_be_read_is_refused(admin_client, library_id, data, said):
    before = stored_files()
    response = await _upload(admin_client, library_id, data)
    assert response.status_code == 400
    assert response.json()["detail"] == said
    assert stored_files() == before


async def test_pages_are_not_summarized_as_they_are_read(
    admin_client, library_id, monkeypatch
):
    """A page is a chunk of its own: following the reader would ask the
    model about every page turned."""
    from app.services import llm
    from app.tasks import summarize
    from app.tasks.text_extract import _run_extract_book_text

    page = ["The keeper wrote down the weather, as on every day."] * 25
    pdf = build_pdf([PdfPage(page), PdfPage(page)], title="Harbour Logs")
    book_id = (await _upload(admin_client, library_id, pdf)).json()["id"]
    await _run_extract_book_text(book_id)
    asked = []

    def provider(settings):
        asked.append("model")
        raise llm.LLMNotConfiguredError("none")

    monkeypatch.setattr(llm, "get_tag_provider", provider)
    monkeypatch.setattr(
        summarize.summarize_chunks, "delay", lambda *a, **kw: asked.append("task")
    )
    await summarize._run_summarize_chunks(book_id, up_to_spine_index=1)
    recap = await admin_client.get(
        f"/api/books/{book_id}/recap", params={"cfi": "epubcfi(/6/4!/4/2)"}
    )
    assert recap.json() == {"sections": [], "has_any": False, "generating": False}
    assert asked == []
    # The administrator's own job for the whole library still does.
    await summarize._run_summarize_chunks(book_id)
    assert asked == ["model"]
