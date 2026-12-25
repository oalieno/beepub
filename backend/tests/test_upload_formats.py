"""The formats an upload may have, wherever they are named.

The server's list is the one that counts (``services/ingest.py``). The web
app, the iOS app and the messages each hold their own copy: a format one
of them does not know is a file that cannot be picked, or is refused
before it gets here, and nothing else fails.
"""

import json
import plistlib
import re
from pathlib import Path

import pytest

from app import errors
from app.routers.opds_catalogs import _TYPE_SUFFIXES
from app.services.ingest import UPLOAD_FORMATS, UPLOAD_SUFFIXES, book_suffix

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
FORMATS = set(UPLOAD_FORMATS)
EXTENSIONS = {suffix[1:] for suffix in UPLOAD_SUFFIXES}

needs_frontend = pytest.mark.skipif(
    not (FRONTEND / "src").exists(), reason="frontend sources not present"
)


def _quoted(path: str, start: str, end: str) -> list[str]:
    """The quoted words between two marks in a frontend source file."""
    source = (FRONTEND / path).read_text()
    at = source.index(start) + len(start)
    return re.findall(r'"([^"]+)"', source[at : source.index(end, at)])


@pytest.mark.parametrize(
    ("name", "suffix"),
    [
        ("Lamp.EPUB", ".epub"),
        ("lamp.fb2", ".fb2"),
        ("lamp.fbz", ".fbz"),
        ("Lamp.FB2.zip", ".fbz"),
        ("lamp.zip", None),
        ("lamp", None),
        ("", None),
        (None, None),
    ],
)
def test_the_suffix_of_a_name(name, suffix):
    assert book_suffix(name) == suffix


def test_the_refusal_names_each_format():
    named = re.findall(r"[A-Z0-9]{3,}", errors.UPLOAD_FORMAT.detail)
    assert {name.lower() for name in named} == FORMATS


def test_a_catalog_type_leads_to_a_format_we_take():
    assert set(_TYPE_SUFFIXES.values()) == set(UPLOAD_SUFFIXES)


@needs_frontend
def test_the_web_app_offers_each_format():
    listed = _quoted("src/lib/bookFormats.ts", "UPLOAD_FORMATS = [", "]")
    assert set(listed) == FORMATS
    more = _quoted("src/lib/bookFormats.ts", "UPLOAD_EXTENSIONS = [", "]")
    assert {book_suffix(f"book{ending}") for ending in more} == {".fbz"}
    assert FORMATS | {"fbz"} == EXTENSIONS


@needs_frontend
def test_the_web_app_imports_each_type_the_server_does():
    listed = _quoted("src/lib/opds/serverCatalogs.ts", "const IMPORTABLE = [", "]")
    assert set(listed) == set(_TYPE_SUFFIXES)


@needs_frontend
@pytest.mark.parametrize("language", ["en", "zh-Hant", "zh-Hans"])
@pytest.mark.parametrize(
    "key", ["error_upload_format", "catalogs_import_unsupported", "library_upload_hint"]
)
def test_the_messages_name_each_format(language, key):
    messages = json.loads((FRONTEND / "messages" / f"{language}.json").read_text())
    named = re.findall(r"[A-Z0-9]{3,}", messages[key])
    assert {name.lower() for name in named} == FORMATS


@needs_frontend
def test_the_ios_app_opens_each_format():
    swift = _quoted(
        "ios/App/App/AppDelegate.swift", "bookExtensions: Set<String> = [", "]"
    )
    assert set(swift) == EXTENSIONS

    info = plistlib.loads((FRONTEND / "ios/App/App/Info.plist").read_bytes())
    opened = {
        identifier
        for document in info["CFBundleDocumentTypes"]
        for identifier in document["LSItemContentTypes"]
    }
    # The types iOS itself knows; the app declares the others.
    extensions = {
        "org.idpf.epub-container": ["epub"],
        "com.adobe.pdf": ["pdf"],
        "public.plain-text": ["txt"],
    }
    for declared in info["UTImportedTypeDeclarations"]:
        extensions[declared["UTTypeIdentifier"]] = declared["UTTypeTagSpecification"][
            "public.filename-extension"
        ]
    assert opened == extensions.keys()
    assert {e for group in extensions.values() for e in group} == EXTENSIONS
