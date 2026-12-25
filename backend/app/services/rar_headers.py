"""What the headers of a RAR archive say, read without unpacking anything.

libarchive unpacks a RAR but leaves out what a reader of untrusted files
has to know: it takes one part of a split archive for a whole one, gives
a file that is stored uncompressed without checking it, and in some
versions does not notice that a RAR5 is encrypted. The headers tell all
of it. Both formats are a chain of blocks, each a header that says how
much data follows it, so reading them is one short read per file.
"""

from __future__ import annotations

import io
import os
import struct
from dataclasses import dataclass, field
from typing import BinaryIO

from app.services.archive_limits import UnpackedSize

RAR4 = b"Rar!\x1a\x07\x00"
RAR5 = b"Rar!\x1a\x07\x01\x00"


class RarError(ValueError):
    """The archive breaks off, or its headers make no sense."""


@dataclass
class RarHeaders:
    version: int
    # One part of an archive that is split over several files.
    split: bool = False
    # At least one file is, or the headers themselves are.
    encrypted: bool = False
    # At least one file can only be unpacked after the one before it.
    solid: bool = False
    # The CRC-32 of each file, in order; None where there is none.
    checksums: list[int | None] = field(default_factory=list)


def read_rar_headers(path: str) -> RarHeaders:
    """Walk the headers of the RAR at ``path``. Raises RarError for one that
    is cut short, and ArchiveTooLargeError for one whose files are, by the
    sizes the headers declare, too large."""
    end = os.path.getsize(path)
    with open(path, "rb") as f:
        if f.read(len(RAR5)) == RAR5:
            return _read_rar5(f, end)
        f.seek(len(RAR4))
        return _read_rar4(f, end)


_RAR4_ARCHIVE = 0x73
_RAR4_FILE = 0x74
_RAR4_END = 0x7B


def _read_rar4(f: BinaryIO, end: int) -> RarHeaders:
    headers = RarHeaders(4)
    unpacked = UnpackedSize()
    # (RAR 2 wrote no block to mark the end.)
    while f.tell() < end:
        head = _read(f, 7)
        kind, flags, size = struct.unpack("<2xBHH", head)
        head += _read(f, size - len(head))
        data = file_size = 0
        if kind == _RAR4_END:
            break
        if kind == _RAR4_ARCHIVE:
            headers.split = bool(flags & 0x0001)
            if flags & 0x0080:  # every header that follows is encrypted
                headers.encrypted = True
                break
        elif kind == _RAR4_FILE:
            data, file_size, checksum = _unpack("<7xIIxI", head)
            if flags & 0x0100:  # larger than 4 GB: the upper halves
                data_high, size_high = _unpack("<32xII", head)
                data |= data_high << 32
                file_size |= size_high << 32
            headers.encrypted |= bool(flags & 0x0004)
            headers.solid |= bool(flags & 0x0010)
            headers.checksums.append(checksum)
        elif flags & 0x8000:
            (data,) = _unpack("<7xI", head)
        unpacked.next_entry(file_size)
        unpacked.add(file_size)
        _skip(f, data, end)
    return headers


_RAR5_ARCHIVE = 1
_RAR5_FILE = 2
_RAR5_ENCRYPTION = 4
_RAR5_END = 5


def _read_rar5(f: BinaryIO, end: int) -> RarHeaders:
    headers = RarHeaders(5)
    unpacked = UnpackedSize()
    while True:
        _read(f, 4)  # the header's own checksum, which libarchive looks at
        head = io.BytesIO(_read(f, _number(f)))
        kind, flags = _number(head), _number(head)
        extra = _number(head) if flags & 0x0001 else 0
        data = _number(head) if flags & 0x0002 else 0
        file_size = 0
        if kind == _RAR5_END:
            break
        if kind == _RAR5_ENCRYPTION:  # every header that follows is encrypted
            headers.encrypted = True
            break
        if kind == _RAR5_ARCHIVE:
            headers.split = bool(_number(head) & 0x0001)
        elif kind == _RAR5_FILE:
            flags, file_size, _attributes = _number(head), _number(head), _number(head)
            if flags & 0x0002:
                _read(head, 4)  # its date
            checksum = _unpack("<I", _read(head, 4))[0] if flags & 0x0004 else None
            headers.solid |= bool(_number(head) & 0x0040)
            headers.encrypted |= _has_encryption_record(head, extra)
            headers.checksums.append(checksum)
        unpacked.next_entry(file_size)
        unpacked.add(file_size)
        _skip(f, data, end)
    return headers


def _has_encryption_record(head: io.BytesIO, extra: int) -> bool:
    """Whether the records in the last ``extra`` bytes of a file's header
    — each its size, its type and its data — include the one that an
    encrypted file has."""
    end = len(head.getvalue())
    if extra > end:
        raise RarError("A header is too short")
    head.seek(end - extra)
    while head.tell() < end:
        record = io.BytesIO(_read(head, _number(head)))
        if _number(record) == 1:
            return True
    return False


def _number(stream: BinaryIO) -> int:
    """A number as RAR5 writes it: seven bits to a byte, the lowest first,
    with the top bit set on every byte but the last."""
    value = 0
    for shift in range(0, 70, 7):
        byte = _read(stream, 1)[0]
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value
    raise RarError("A number without an end")


def _read(stream: BinaryIO, size: int) -> bytes:
    # (No header is near this large; what claims to be is not one.)
    if not 0 <= size <= 2 * 1024 * 1024:
        raise RarError(f"A header of {size} bytes")
    data = stream.read(size)
    if len(data) < size:
        raise RarError("The archive ends within a header")
    return data


def _unpack(layout: str, head: bytes) -> tuple[int, ...]:
    try:
        return struct.unpack_from(layout, head)
    except struct.error as exc:
        raise RarError("A header is too short") from exc


def _skip(f: BinaryIO, size: int, end: int) -> None:
    if size > end - f.tell():
        raise RarError("The archive ends within a file")
    f.seek(size, io.SEEK_CUR)
