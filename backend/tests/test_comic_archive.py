"""Reading the files out of a comic archive: the same from a ZIP, a RAR4, a
RAR5 and a 7z, and a plain refusal of what cannot be read whole."""

from base64 import b64decode
from pathlib import Path

import pytest

from app.services import archive_limits
from app.services.archive_limits import ArchiveTooLargeError
from app.services.comic_archive import ComicError, natural_key, read_files
from tests.factories.archives import (
    PACKERS,
    pack_7z,
    pack_rar4,
    pack_rar5,
    pack_zip,
)

FILES = {
    "第二話/10.txt": b"ten" * 40_000,
    "第二話/2.txt": b"two" * 40_000,
    "empty.txt": b"",
    "notes.nfo": b"not a page",
    "1.txt": b"one" * 40_000,
}

# One file, packed by `7z a -mx=0 -psecret`: its data encrypted, and with
# `-mhe=on` the headers too.
ENCRYPTED_7Z = b64decode(
    "N3q8ryccAATJIwNXEAAAAAAAAABiAAAAAAAAADwBTuycLdQxVlyMXVwOQgyH3ZfBAQQGAAEJ"
    "EAAHCwEAAiQG8QcBElMP1fyEfvnX3vvZ5nfFAT+CmgEAAQAMBAQACAoBILYKFAAABQEZAwAA"
    "ABENADEALgBqAHAAZwAAABQKAQBwG899RJTdARUGAQAggKSBAAA="
)
ENCRYPTED_HEADERS_7Z = b64decode(
    "N3q8ryccAAS/385xgAAAAAAAAAAuAAAAAAAAAMXKKY9Wb6/wku8eV08oZIgZUvtiy5fucLx3"
    "2fgnUDlFsAhrJLZ1S3eADxnwCHcDcssv4ME3ZT20iDkEOSRZgXF/2w0tcryK2OtMYHxomgLu"
    "Waol5GmN/uzV1AI9Euh3Jzwtw0SrkWxZZZyJ/yk03vQGOOLXMbqosiVM/VqtNjDU6clbjhcG"
    "EAEJcAAHCwEAASQG8QcBElMPxfpQcBBlEW3Jci6mvIpUhQxiCgFsmcVZAAA="
)


@pytest.fixture
def read(tmp_path: Path):
    def read(data: bytes, wanted=lambda name: True) -> list[tuple[str, bytes]]:
        path = tmp_path / "comic.cbr"
        path.write_bytes(data)
        return list(read_files(str(path), wanted))

    return read


@pytest.mark.parametrize("kind", PACKERS)
def test_every_file_comes_out_as_it_went_in(read, kind):
    assert dict(read(PACKERS[kind](FILES))) == FILES


@pytest.mark.parametrize("kind", PACKERS)
def test_only_the_wanted_files_are_given(read, kind):
    found = read(PACKERS[kind](FILES), lambda name: name.endswith(".txt"))
    assert sorted(name for name, _ in found) == sorted(FILES.keys() - {"notes.nfo"})
    assert all(FILES[name] == data for name, data in found)


def test_a_zip_is_given_in_natural_order(read):
    names = [name for name, _ in read(pack_zip(FILES))]
    assert names == ["1.txt", "empty.txt", "notes.nfo", "第二話/2.txt", "第二話/10.txt"]


def test_natural_key_orders_numbers_by_value():
    names = ["p10.jpg", "p2.jpg", "p1.jpg", "P3.jpg"]
    assert sorted(names, key=natural_key) == ["p1.jpg", "p2.jpg", "P3.jpg", "p10.jpg"]
    # (A digit that is not a number: "²" is one to isdigit(), not to int().)
    assert sorted(["²", "1²"], key=natural_key) == ["1²", "²"]


def test_a_name_in_an_old_code_page_keeps_its_digits_and_extension(read):
    big5 = "第一話/鉤子12.JPG".encode("big5")
    data = pack_rar4({"page": b"page"}, raw_names={"page": big5})
    ((name, content),) = read(data)
    assert name.endswith("12.JPG")
    assert content == b"page"


@pytest.mark.parametrize("kind", PACKERS)
def test_one_damaged_byte_is_noticed(read, kind):
    data = bytearray(PACKERS[kind]({"1.jpg": bytes(range(256)) * 64}))
    data[len(data) // 3] ^= 0xFF
    with pytest.raises(ComicError, match="damaged"):
        read(bytes(data))


@pytest.mark.parametrize("kind", PACKERS)
@pytest.mark.parametrize("kept", [0.02, 0.3, 0.6, 0.98])
def test_an_archive_that_breaks_off_is_refused(read, kind, kept):
    data = PACKERS[kind]({"1.jpg": bytes(range(256)) * 64, "2.jpg": b"two" * 999})
    with pytest.raises(ComicError, match="damaged"):
        read(data[: max(int(len(data) * kept), 16)])


def test_a_rar_that_breaks_off_between_two_files(read):
    # libarchive takes the end of the file for the end of the archive.
    rar5 = pack_rar5({"1.jpg": b"one"})
    with pytest.raises(ComicError, match="damaged"):
        read(rar5[: rar5.index(b"one") + 3])
    # A RAR4 made by RAR 2 has no mark at its end: this one is whole.
    rar4 = pack_rar4({"1.jpg": b"one"})
    assert read(rar4[: rar4.index(b"one") + 3]) == [("1.jpg", b"one")]


@pytest.mark.parametrize(
    "data",
    [
        pack_zip({"1.jpg": b"page"}, encrypted=True),
        pack_rar4({"1.jpg": b"page"}, encrypted=True),
        pack_rar4({"1.jpg": b"page"}, encrypted_headers=True),
        pack_rar5({"1.jpg": b"page"}, encrypted=True),
        pack_rar5({"1.jpg": b"page"}, encrypted_headers=True),
        ENCRYPTED_7Z,
        ENCRYPTED_HEADERS_7Z,
    ],
)
def test_an_encrypted_archive_is_refused(read, data):
    with pytest.raises(ComicError, match="^The archive is encrypted$"):
        read(data)


@pytest.mark.parametrize("pack", [pack_rar4, pack_rar5])
def test_one_part_of_a_split_archive_is_refused(read, pack):
    with pytest.raises(ComicError, match="one part of several"):
        read(pack({"1.jpg": b"page"}, split=True))


def test_a_solid_rar4_is_refused(read):
    files = {"1.jpg": b"one", "2.jpg": b"two"}
    with pytest.raises(ComicError, match="Solid RAR4"):
        read(pack_rar4(files, solid=True))


def test_a_page_stored_as_a_reference_to_another_is_not_lost(read):
    data = pack_rar5({"1.jpg": b"page"}, copies={"2.jpg": "1.jpg"})
    with pytest.raises(ComicError, match="not supported"):
        read(data)
    assert read(data, lambda name: name == "1.jpg") == [("1.jpg", b"page")]


@pytest.mark.parametrize("name", ["comic.cbz", "comic.cbr", "comic.cb7"])
def test_what_is_no_archive_is_named_by_its_extension(tmp_path, name):
    path = tmp_path / name
    for data in (b"", b"<html>404</html>", b"%PDF-1.7", b"Rar!"):
        path.write_bytes(data)
        with pytest.raises(ComicError, match=f"^Not a {name[-3:].upper()} file$"):
            read_files(str(path), lambda name: True)


GB = 1024**3
MB = 1024**2


@pytest.mark.parametrize(
    "data",
    [
        pack_rar4({"1.jpg": b"page"}, declared={"1.jpg": 2 * GB}),
        pack_rar5({"1.jpg": b"page"}, declared={"1.jpg": 2 * GB}),
        pack_rar5(
            {f"{i}.jpg": b"page" for i in range(5)},
            declared={f"{i}.jpg": GB for i in range(5)},
        ),
    ],
)
def test_too_large_by_what_its_headers_declare(read, data):
    with pytest.raises(ArchiveTooLargeError):
        read(data)


def test_too_large_a_7z(read, monkeypatch):
    data = pack_7z({"1.jpg": bytes(12 * MB)})
    assert len(data) < 64 * 1024
    assert len(read(data)[0][1]) == 12 * MB
    monkeypatch.setattr(archive_limits, "MAX_UNPACKED_SIZE", 8 * MB)
    with pytest.raises(ArchiveTooLargeError):
        read(data)


@pytest.mark.parametrize("wanted", [True, False])
def test_too_large_by_what_comes_out(read, monkeypatch, wanted):
    data = pack_rar5({"1.jpg": bytes(12 * MB)}, declared={"1.jpg": 10})
    monkeypatch.setattr(archive_limits, "MAX_UNPACKED_SIZE", 8 * MB)
    with pytest.raises(ArchiveTooLargeError):
        read(data, lambda name: wanted)


@pytest.mark.parametrize("pack", [pack_rar4, pack_rar5, pack_7z])
def test_too_many_files(read, monkeypatch, pack):
    data = pack({f"{i}.jpg": b"page" for i in range(30)})
    assert len(read(data)) == 30
    monkeypatch.setattr(archive_limits, "MAX_ARCHIVE_ENTRIES", 20)
    with pytest.raises(ArchiveTooLargeError):
        read(data)
