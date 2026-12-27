"""What a file from a catalog is taken for, whatever anyone calls it."""

import io
import json
import zipfile

import pytest

from app.errors import ApiError
from app.services.book_kind import book_kind
from tests.factories.archives import pack_7z, pack_rar5
from tests.factories.comic import build_cbz, page_image
from tests.factories.epub import build_epub
from tests.factories.fb2 import build_fb2, zipped

EPUB = build_epub(title="Lamplighter's Almanac")
CBZ = build_cbz(1)
PAGES = {"1.jpg": page_image(1)}
FB2 = build_fb2("<section><p>A.</p></section>")
FBZ = zipped({"lantern.fb2": FB2})
PDF = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"
MOBI = b"Almanac".ljust(60, b"\0") + b"BOOKMOBI" + bytes(100)
TXT = "第一章 潮聲\n\n燈塔的人來了。\n".encode()
PAGE = b"\n<!DOCTYPE html>\n<html><body>Sign in</body></html>"
XHTML = b'<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"/>'
JSON = json.dumps({"db_password": "tin-orchard"}).encode()
OCTETS = "application/octet-stream"


def _kind(tmp_path, data, declared, sent_as, name=None, url="http://c.example/get/1"):
    file = tmp_path / "download"
    file.write_bytes(data)
    return book_kind(str(file), declared, sent_as, name, url)


@pytest.mark.parametrize(
    ("data", "declared", "sent_as", "name", "suffix"),
    [
        # As the feeds and servers in use put it: right, or not quite.
        (EPUB, "application/epub+zip", "application/epub+zip", None, ".epub"),
        (EPUB, "application/epub+zip", OCTETS, "almanac.epub", ".epub"),
        (EPUB, "application/epub+zip", "application/zip", None, ".epub"),
        (EPUB, "application/epub+zip", "text/html; charset=utf-8", None, ".epub"),
        (EPUB, "application/epub+zip", "", None, ".epub"),
        (EPUB, None, OCTETS, "almanac.epub", ".epub"),
        (EPUB, "text/plain", "application/epub+zip", None, ".epub"),
        (PDF, "application/pdf", "binary/octet-stream", None, ".pdf"),
        (MOBI, "application/x-mobipocket-ebook", OCTETS, "a.mobi", ".mobi"),
        (MOBI, "application/x-mobi8-ebook", OCTETS, "a.azw3", ".azw3"),
        (FB2, "application/fb2+xml", "text/xml", None, ".fb2"),
        (FBZ, "application/fb2+zip", "application/zip", None, ".fbz"),
        (CBZ, "application/x-cbz", "application/zip", None, ".cbz"),
        # Many a .cbr is a ZIP; the converter reads either.
        (CBZ, "application/vnd.comicbook-rar", OCTETS, None, ".cbr"),
        (pack_rar5(PAGES), "application/x-cbr", OCTETS, None, ".cbr"),
        (pack_7z(PAGES), "application/x-7z-compressed", OCTETS, None, ".cb7"),
        (TXT, "text/plain", "text/plain; charset=utf-8", None, ".txt"),
        (TXT, None, "text/plain", None, ".txt"),
        (TXT, "text/plain", OCTETS, "tides.txt", ".txt"),
        (TXT, "text/plain", "application/force-download", "tides.txt", ".txt"),
        (TXT.decode().encode("big5"), "text/plain", "text/plain", None, ".txt"),
        ("\ufeff第一章".encode("utf-16-le"), "text/plain", "text/plain", None, ".txt"),
        # A book may begin with a tag, a bracket or a brace.
        (b"<b>The Tides</b>\n\nOne.", "text/plain", "text/plain", None, ".txt"),
        (b"[Illustration: a light]\n\nOne.", None, "text/plain", None, ".txt"),
        (b"[1917]\n\nOne.", "text/plain", "text/plain", None, ".txt"),
        (b"{The Tides}\n\nOne.", "text/plain", "text/plain", None, ".txt"),
    ],
)
def test_a_book_is_known_for_what_it_is(
    tmp_path, data, declared, sent_as, name, suffix
):
    assert _kind(tmp_path, data, declared, sent_as, name) == suffix


@pytest.mark.parametrize("declared", ["text/plain", "application/epub+zip", None])
@pytest.mark.parametrize(
    ("data", "sent_as", "name"),
    [
        (PAGE, "text/html", "a.txt"),
        (PAGE, "text/plain", None),
        (PAGE, OCTETS, "a.txt"),
        (PAGE.decode().encode("utf-16"), "text/plain", None),
        (b"<div>Sign in</div>", OCTETS, "a.txt"),
        (b"Signed in as admin", "text/html", "a.txt"),
        (XHTML, "application/xhtml+xml", "a.txt"),
        (XHTML, "text/plain", None),
        (b"<users/>", "text/xml", "a.txt"),
        (JSON, "application/json", "a.txt"),
        (JSON, "application/problem+json", "a.txt"),
        (JSON, "text/plain", None),
        (JSON, OCTETS, "a.txt"),
        (b"[1, 2, 3]", "text/plain", None),
        (b"[" * 100_000, "text/plain", None),
        (b"PK\x03\x04 and no more", "text/plain", None),
        (PDF, "text/plain", None),
        (MOBI, "text/plain", None),
    ],
)
def test_no_page_or_data_becomes_a_book(tmp_path, data, sent_as, name, declared):
    with pytest.raises(ApiError) as refused:
        _kind(tmp_path, data, declared, sent_as, name)
    assert refused.value.code in ("upload_invalid", "upload_format")


def test_text_is_a_book_only_on_the_servers_word(tmp_path):
    """The reader's word alone would do for any file the account opens."""
    with pytest.raises(ApiError):
        _kind(tmp_path, b"DB_PASSWORD=tin-orchard", "text/plain", OCTETS, ".env")


@pytest.mark.parametrize(
    "declared",
    [
        "application/epub+zip",
        "application/pdf",
        "application/x-mobipocket-ebook",
        "application/fb2",
        "application/fb2+zip",
        "application/x-cbz",
    ],
)
def test_a_file_is_not_taken_for_what_it_is_not(tmp_path, declared):
    with pytest.raises(ApiError) as refused:
        _kind(tmp_path, PAGE, declared, OCTETS)
    assert refused.value.code == "upload_invalid"


def test_a_zip_is_an_epub_only_with_a_book_in_it(tmp_path):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("backup/users.csv", "a,b")
    with pytest.raises(ApiError):
        _kind(tmp_path, out.getvalue(), "application/epub+zip", "application/zip")


def test_a_kind_we_do_not_take_is_said_to_be_one(tmp_path):
    with pytest.raises(ApiError) as refused:
        _kind(tmp_path, b"ID3", "audio/mpeg", "audio/mpeg", "a.mp3")
    assert refused.value.code == "upload_format"
