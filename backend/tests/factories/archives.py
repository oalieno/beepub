"""Pack files into the archives a comic comes in, in memory.

No free program writes RAR, so the two RAR writers here put the blocks
together by hand, the files stored uncompressed. Their options make the
archives a reader has to refuse: one that says it is encrypted or split
holds its files no differently from any other.
"""

from __future__ import annotations

import io
import struct
import zipfile
import zlib
from collections.abc import Callable

import libarchive

Files = dict[str, bytes]


def pack_zip(files: Files, *, encrypted: bool = False) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
            zf.getinfo(name).flag_bits |= 0x1 * encrypted
    return buf.getvalue()


def pack_7z(files: Files) -> bytes:
    """A solid 7z: libarchive compresses all the files as one."""
    buf = io.BytesIO()
    with libarchive.custom_writer(buf.write, "7zip") as archive:
        for name, data in files.items():
            archive.add_file_from_memory(name, len(data), data)
    return buf.getvalue()


def pack_rar4(
    files: Files,
    *,
    solid: bool = False,
    split: bool = False,
    encrypted: bool = False,
    encrypted_headers: bool = False,
    declared: dict[str, int] | None = None,
    raw_names: dict[str, bytes] | None = None,
) -> bytes:
    """``declared`` gives a file another size in its header than it has,
    ``raw_names`` its name as bytes in some code page."""
    flags = 0x0001 * split | 0x0008 * solid | 0x0080 * encrypted_headers
    out = [b"Rar!\x1a\x07\x00", _rar4_block(0x73, flags, bytes(6))]
    for i, (name, data) in enumerate(files.items()):
        raw = (raw_names or {}).get(name)
        # (A name with the Unicode flag and no NUL in it is UTF-8.)
        flags = 0x8000 | (0x0200 if raw is None else 0)
        # In a solid archive every file but the first leans on the others.
        flags |= 0x0004 * encrypted | 0x0010 * (solid and i > 0)
        raw = name.encode() if raw is None else raw
        fields = struct.pack(
            "<IIBIIBBHI",
            len(data),
            (declared or {}).get(name, len(data)),
            3,  # made on Unix
            zlib.crc32(data),
            0,  # no date
            20,  # the version needed to unpack it
            0x30,  # stored
            len(raw),
            0o100644,
        )
        out += [_rar4_block(0x74, flags, fields + raw), data]
    out.append(_rar4_block(0x7B, 0x4000, b""))
    return b"".join(out)


def _rar4_block(kind: int, flags: int, fields: bytes) -> bytes:
    head = struct.pack("<BHH", kind, flags, 7 + len(fields)) + fields
    return struct.pack("<H", zlib.crc32(head) & 0xFFFF) + head


def pack_rar5(
    files: Files,
    *,
    split: bool = False,
    encrypted: bool = False,
    encrypted_headers: bool = False,
    declared: dict[str, int] | None = None,
    copies: dict[str, str] | None = None,
) -> bytes:
    """``declared`` gives a file another size in its header than it has,
    ``copies`` adds files stored as a reference to one of the others."""
    out = [b"Rar!\x1a\x07\x01\x00"]
    if encrypted_headers:
        out.append(_rar5_block(4, _vint(0) * 2 + bytes(17)))
    out.append(_rar5_block(1, _vint(0x0001 * split)))
    for name, data in files.items():
        size = (declared or {}).get(name, len(data))
        # Version, flags, rounds, salt and IV of an encrypted file.
        extra = _rar5_record(1, bytes(35)) if encrypted else b""
        out += [_rar5_file(name, size, zlib.crc32(data), extra, len(data)), data]
    for name, target in (copies or {}).items():
        raw = target.encode()
        extra = _rar5_record(5, _vint(5) + _vint(0) + _vint(len(raw)) + raw)
        out.append(_rar5_file(name, len(files[target]), 0, extra, 0))
    out.append(_rar5_block(5, _vint(0)))
    return b"".join(out)


def _rar5_file(name: str, size: int, crc: int, extra: bytes, data_size: int) -> bytes:
    raw = name.encode()
    fields = (
        _vint(0x0004)  # it has a checksum
        + _vint(size)
        + _vint(0o100644)
        + struct.pack("<I", crc)
        + _vint(0)  # stored
        + _vint(1)  # made on Unix
        + _vint(len(raw))
        + raw
    )
    return _rar5_block(2, fields, extra, data_size)


def _rar5_record(kind: int, data: bytes) -> bytes:
    body = _vint(kind) + data
    return _vint(len(body)) + body


def _rar5_block(
    kind: int, fields: bytes, extra: bytes = b"", data_size: int | None = None
) -> bytes:
    flags = 0x0001 * bool(extra) | 0x0002 * (data_size is not None)
    head = _vint(kind) + _vint(flags)
    if extra:
        head += _vint(len(extra))
    if data_size is not None:
        head += _vint(data_size)
    head += fields + extra
    head = _vint(len(head)) + head
    return struct.pack("<I", zlib.crc32(head)) + head


def _vint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


PACKERS: dict[str, Callable[[Files], bytes]] = {
    "zip": pack_zip,
    "rar4": pack_rar4,
    "rar5": pack_rar5,
    "7z": pack_7z,
}
