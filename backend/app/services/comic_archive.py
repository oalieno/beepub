"""The files in a comic archive: a ZIP (CBZ), a RAR (CBR) or a 7z (CB7).

Which of the three a file is, its first bytes say, not its name: many a
.cbr is really a ZIP, and some .cbz are a RAR. Python reads the ZIP;
libarchive unpacks the other two, and is given only the reader that fits.
"""

from __future__ import annotations

import ctypes
import io
import logging
import re
import zipfile
import zlib
from collections.abc import Callable, Iterator

from app import errors
from app.errors import BookFileError
from app.services.archive_limits import (
    MAX_PICTURE_SIZE,
    ArchiveTooLargeError,
    BookZip,
    UnpackedSize,
)
from app.services.rar_headers import RAR4, RAR5, RarError, read_rar_headers

logger = logging.getLogger(__name__)


class ComicError(BookFileError):
    """The file is not a comic archive we can convert."""


_ZIP = b"PK\x03\x04"
_7Z = b"7z\xbc\xaf\x27\x1c"

# What zipfile raises for a damaged ZIP, and for a method it does not know.
_ZIP_ERRORS = (zipfile.BadZipFile, zlib.error, EOFError, OSError, NotImplementedError)

_BLOCK_SIZE = 1024 * 1024

_NUMBER_RE = re.compile(r"(\d+)")


def natural_key(name: str) -> list[object]:
    """Sort key so page 2 comes before page 10 whatever the zero padding."""
    return [
        (0, int(part)) if part.isdecimal() else (1, part.lower())
        for part in _NUMBER_RE.split(name)
        if part
    ]


def read_files(path: str, wanted: Callable[[str], bool]) -> Iterator[tuple[str, bytes]]:
    """The wanted files of the archive, one at a time: name and contents.

    A ZIP gives them in natural order. A RAR or a 7z gives them as they
    lie in it: the files of a solid one can only be unpacked from first
    to last, each from what the ones before it left behind."""
    with open(path, "rb") as f:
        head = f.read(8)
    if head.startswith((RAR4, RAR5)):
        return _read_rar(path, wanted)
    if head.startswith(_7Z):
        return _unpack(path, "7zip", wanted)
    if head.startswith(_ZIP) or zipfile.is_zipfile(path):
        return _read_zip(path, wanted)
    raise ComicError(errors.UPLOAD_INVALID)


def _unreadable(path: str, why: object) -> ComicError:
    logger.warning("Could not unpack %s: %s", path, why)
    return ComicError(errors.ARCHIVE_DAMAGED)


def _read_zip(path: str, wanted: Callable[[str], bool]) -> Iterator[tuple[str, bytes]]:
    try:
        with BookZip(path) as archive:
            files = [f for f in archive.infolist() if not f.is_dir()]
            for file in sorted(files, key=lambda f: natural_key(f.filename)):
                if not wanted(file.filename):
                    continue
                if file.flag_bits & 0x1:
                    raise ComicError(errors.ARCHIVE_ENCRYPTED)
                yield file.filename, archive.read(file, limit=MAX_PICTURE_SIZE)
    except _ZIP_ERRORS as exc:
        raise _unreadable(path, exc) from exc


def _read_rar(path: str, wanted: Callable[[str], bool]) -> Iterator[tuple[str, bytes]]:
    try:
        headers = read_rar_headers(path)
    except RarError as exc:
        raise _unreadable(path, exc) from exc
    if headers.encrypted:
        raise ComicError(errors.ARCHIVE_ENCRYPTED)
    if headers.split:
        raise ComicError(errors.ARCHIVE_SPLIT)
    if headers.solid and headers.version == 4:  # libarchive has no such reader
        raise ComicError(errors.ARCHIVE_SOLID_RAR4)
    reader = "rar" if headers.version == 4 else "rar5"
    yield from _unpack(path, reader, wanted, headers.checksums)


def _unpack(
    path: str,
    reader: str,
    wanted: Callable[[str], bool],
    checksums: list[int | None] | None = None,
) -> Iterator[tuple[str, bytes]]:
    """Unpack with the libarchive reader of that name. ``checksums`` are the
    files' CRC-32s, for a reader that does not hold them against every file."""
    # Imported here: it loads the system's libarchive, and a server that
    # lacks it should still start.
    import libarchive
    from libarchive import ffi

    has_encrypted_entries = ffi.ffi(
        "read_has_encrypted_entries", [ffi.c_archive_p], ctypes.c_int
    )
    unpacked = UnpackedSize()
    buffer = ctypes.create_string_buffer(_BLOCK_SIZE)
    count = 0
    with libarchive.file_reader(path, reader, "none") as archive:
        try:
            for entry in archive:
                if has_encrypted_entries(archive._pointer) > 0:
                    raise ComicError(errors.ARCHIVE_ENCRYPTED)
                checksum = checksums[count] if checksums else None
                count += 1
                unpacked.next_entry(entry.size or 0)
                if entry.isdir:
                    continue
                name = entry.pathname
                if isinstance(name, bytes):
                    # In a code page the archive does not name. (zipfile
                    # reads such a name the same way.)
                    name = name.decode("cp437")
                keep = wanted(name)
                contents = io.BytesIO()
                # Read, wanted or not: a file that is skipped over in a
                # solid archive is unpacked all the same, but uncounted.
                while got := ffi.read_data(archive._pointer, buffer, _BLOCK_SIZE):
                    if got < 0:  # a warning: a 7z file's checksum is wrong
                        raise _unreadable(path, f"{name} is damaged")
                    unpacked.add(got)
                    if keep and contents.tell() + got > MAX_PICTURE_SIZE:
                        raise ArchiveTooLargeError(f"{name}: over {MAX_PICTURE_SIZE}")
                    if keep:
                        contents.write(memoryview(buffer)[:got])
                if not keep:
                    continue
                data = contents.getvalue()
                # (No size at all is a RAR5's reference to another file
                # with the same contents, which libarchive does not follow.)
                if len(data) != entry.size:
                    raise _unreadable(path, f"{name} is not {entry.size} bytes")
                if checksum is not None and checksum != zlib.crc32(data):
                    raise _unreadable(path, f"{name} is damaged")
                yield name, data
        except libarchive.ArchiveError as exc:
            if has_encrypted_entries(archive._pointer) > 0:
                raise ComicError(errors.ARCHIVE_ENCRYPTED) from exc
            raise _unreadable(path, exc) from exc
    if checksums and count != len(checksums):
        raise _unreadable(path, f"{count} files of {len(checksums)}")
