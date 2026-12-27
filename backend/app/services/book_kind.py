"""What kind of book a file from a catalog is.

A catalog's answer comes with up to four words on what it is: the type the
feed gave the link, the type and the file name in the answer, and the
address. Servers are careless with all of them (a CBR that is a ZIP, an EPUB
sent as a plain download), and an answer may be no book at all: a sign-in
page, or whatever else the catalog's account opens. So each word is only a
suggestion, and the file has to bear it out.

Text is the one kind that anything passes for. A file is taken as a TXT book
only when the server itself calls it text, and never when it is a web page,
XML or JSON.
"""

import json
import mimetypes
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote, urlsplit

from app import errors
from app.services.ingest import UPLOAD_SUFFIXES, book_suffix
from app.services.rar_headers import RAR4, RAR5
from app.services.txt2epub import decode_text

# Acquisition types we ingest, by the suffix the upload path dispatches on.
TYPE_SUFFIXES = {
    "application/epub+zip": ".epub",
    "application/pdf": ".pdf",
    "application/x-mobipocket-ebook": ".mobi",
    "application/x-mobi8-ebook": ".azw3",
    "application/vnd.amazon.ebook": ".azw3",
    # FB2 was never registered: every catalog has its own name for it.
    "application/fb2": ".fb2",
    "application/x-fb2": ".fb2",
    "application/fb2+xml": ".fb2",
    "text/fb2+xml": ".fb2",
    "application/x-fictionbook": ".fb2",
    "application/x-fictionbook+xml": ".fb2",
    "application/fb2+zip": ".fbz",
    "application/x-zip-compressed-fb2": ".fbz",
    "application/vnd.comicbook+zip": ".cbz",
    "application/x-cbz": ".cbz",
    "application/vnd.comicbook-rar": ".cbr",
    "application/x-cbr": ".cbr",
    "application/x-cb7": ".cb7",
    # What Calibre-Web calls a CB7.
    "application/x-7z-compressed": ".cb7",
    "text/plain": ".txt",
}

_HEAD_BYTES = 64 * 1024
# As much JSON as is worth reading to know it for JSON.
_JSON_BYTES = 10 * 1024 * 1024
_ARCHIVES = (b"PK\x03\x04", b"7z\xbc\xaf\x27\x1c", RAR4, RAR5)
_MOBI = (b"BOOKMOBI", b"TEXtREAd")

_DOCUMENT_RE = re.compile(
    r"\s*<(?:\?xml|!doctype|!--|(?:html|head|body|title|meta|script|style|svg)\b)",
    re.IGNORECASE,
)
_ANY_TAG_RE = re.compile(r"\s*<[a-z!?/]", re.IGNORECASE)
_JSON_RE = re.compile(r"""\s*(?:\{\s*["}]|\[\s*["{\[\]])""")


def mime_of(content_type: str | None) -> str:
    return (content_type or "").split(";")[0].strip().lower()


def _suggested(
    declared: str | None, content_type: str, name: str | None, url: str
) -> Iterator[str]:
    """The suffixes the file may go by: the feed's declared type, then the
    response type, then a file name's extension."""
    for mime in (mime_of(declared), mime_of(content_type)):
        if mime in TYPE_SUFFIXES:
            yield TYPE_SUFFIXES[mime]
    for candidate in (name, unquote(urlsplit(url).path)):
        if suffix := book_suffix(candidate):
            yield suffix
    guessed = mimetypes.guess_extension(mime_of(content_type))
    if guessed in UPLOAD_SUFFIXES:
        yield guessed


def _names_in_zip(path: str) -> list[str]:
    try:
        with zipfile.ZipFile(path) as archive:
            return [name.lower() for name in archive.namelist()]
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError):
        return []


def _is_text(path: str, head: bytes, content_type: str, names: list[str]) -> bool:
    mime = mime_of(content_type)
    if mime != "text/plain" and (
        mime.endswith(("html", "xml", "json")) or ".txt" not in map(book_suffix, names)
    ):
        return False
    if head.startswith((b"%PDF-", *_ARCHIVES)) or head[60:68] in _MOBI:
        return False
    text, _ = decode_text(head)
    if "\0" in text or _DOCUMENT_RE.match(text) or _JSON_RE.match(text):
        return False
    # (A server's own word that it is text counts for something: a book may
    # well begin with a tag.)
    if mime != "text/plain" and _ANY_TAG_RE.match(text):
        return False
    return not (text.lstrip().startswith(("{", "[")) and _is_json(path))


def _is_json(path: str) -> bool:
    if Path(path).stat().st_size > _JSON_BYTES:
        return False
    try:
        json.loads(Path(path).read_bytes())
    except RecursionError:
        return True
    except ValueError:
        return False
    return True


def book_kind(
    path: str, declared: str | None, content_type: str, name: str | None, url: str
) -> str:
    """The upload suffix for a downloaded file. Raises when nothing says it
    is a format we take, or it is not what it is said to be."""
    suggested = list(dict.fromkeys(_suggested(declared, content_type, name, url)))
    if not suggested:
        raise errors.UPLOAD_FORMAT()
    with open(path, "rb") as f:
        head = f.read(_HEAD_BYTES)
    in_zip = _names_in_zip(path)
    is_epub = "meta-inf/container.xml" in in_zip
    is_other_zip = bool(in_zip) and not is_epub
    for suffix in suggested:
        match suffix:
            case ".epub":
                fits = is_epub
            case ".pdf":
                fits = b"%PDF-" in head[:1024]
            case ".mobi" | ".azw3":
                fits = head[60:68] in _MOBI
            case ".fb2" | ".fbz":
                fits = is_other_zip or b"FictionBook" in head.replace(b"\0", b"")
            case ".cbz" | ".cbr" | ".cb7":
                fits = is_other_zip or head.startswith(_ARCHIVES[1:])
            case ".txt":
                names = [name or "", unquote(urlsplit(url).path)]
                fits = _is_text(path, head, content_type, names)
            case _:
                fits = False
        if fits:
            return suffix
    raise errors.UPLOAD_INVALID()
