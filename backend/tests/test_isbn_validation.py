"""Unschemed dc:identifier values only count as ISBNs with a valid check
digit (Kindle files carry a random 10-digit uid)."""

import pytest

from app.services.epub_parser import parse_epub_metadata
from app.services.isbn import is_valid_isbn
from tests.factories.epub import build_epub


@pytest.mark.parametrize(
    "value",
    ["0306406152", "0-306-40615-2", "080442957X", "9780306406157", "978-0-306-40615-7"],
)
def test_valid_isbns(value):
    assert is_valid_isbn(value)


@pytest.mark.parametrize(
    "value",
    ["2551844346", "0306406153", "9780306406158", "12345", "urn:uuid:abc", ""],
)
def test_invalid_isbns(value):
    assert not is_valid_isbn(value)


@pytest.mark.parametrize(
    ("identifier", "isbn"),
    [
        ("9780306406157", "9780306406157"),
        ("urn:isbn:978-0-306-40615-7", "9780306406157"),
        ("URN:ISBN:0306406152", "0306406152"),
        ("isbn:9780306406157", "9780306406157"),
        ("urn:isbn:9780306406158", None),
        ("urn:uuid:00000000-0000-4000-8000-000000000001", None),
    ],
)
def test_the_isbn_of_an_epub(tmp_path, identifier, isbn):
    path = tmp_path / "book.epub"
    path.write_bytes(build_epub(identifier=identifier))
    assert parse_epub_metadata(str(path))["epub_isbn"] == isbn
