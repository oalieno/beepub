"""A ZIP is held against the limits by what its directory declares."""

import pytest

from app.services import archive_limits
from app.services.archive_limits import ArchiveTooLargeError, refuse_oversized_zip
from tests.factories.archives import pack_rar5, pack_zip

FILES = {f"{i}.txt": bytes(1000) for i in range(10)}


@pytest.mark.parametrize(
    ("limit", "value"),
    [
        ("MAX_UNPACKED_SIZE", 9_999),
        ("MAX_UNPACKED_ENTRY", 999),
        ("MAX_ARCHIVE_ENTRIES", 9),
    ],
)
def test_a_zip_past_a_limit_is_refused(tmp_path, monkeypatch, limit, value):
    path = tmp_path / "book.epub"
    path.write_bytes(pack_zip(FILES))
    monkeypatch.setattr(archive_limits, limit, value + 1)
    refuse_oversized_zip(str(path))
    monkeypatch.setattr(archive_limits, limit, value)
    with pytest.raises(ArchiveTooLargeError):
        refuse_oversized_zip(str(path))


def test_what_is_not_a_zip_is_left_to_its_own_reader(tmp_path, monkeypatch):
    monkeypatch.setattr(archive_limits, "MAX_UNPACKED_SIZE", 1)
    path = tmp_path / "book"
    whole = pack_zip(FILES)
    # The last holds, near its end, the bytes that end a ZIP.
    for data in (b"", b"plain text", whole[:-30], pack_rar5({"a": b"PK\5\6" * 9})):
        path.write_bytes(data)
        refuse_oversized_zip(str(path))
