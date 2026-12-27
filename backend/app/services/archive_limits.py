"""What an uploaded archive may unpack to.

An upload is at most 500 MB, so an honest book stays far below these
limits; a file built to expand without end (a few kilobytes that unpack
to gigabytes) does not.
"""

import copy
import io
import zipfile
from collections.abc import Iterator

MAX_UNPACKED_SIZE = 4 * 1024**3
MAX_UNPACKED_ENTRY = 1024**3
MAX_ARCHIVE_ENTRIES = 100_000
# A picture in a book. (One that is not compressed at all, of the most
# pixels a picture may have, is no larger.)
MAX_PICTURE_SIZE = 200 * 1024**2
# A chapter. No browser lays out one near this long.
MAX_DOCUMENT_SIZE = 64 * 1024**2

_PIECE = 1024**2


class ArchiveTooLargeError(Exception):
    """The archive unpacks to more than an honest book does."""


class UnpackedSize:
    """What one archive unpacks to, added up entry by entry: raises as
    soon as it is past a limit."""

    def __init__(self) -> None:
        self._entries = 0
        self._entry = 0
        self._total = 0

    def next_entry(self, declared: int) -> None:
        """An entry begins, and its header gives this size."""
        self._entries += 1
        self._entry = 0
        self._check(declared)

    def add(self, size: int) -> None:
        """This many bytes of the entry came out."""
        self._entry += size
        self._total += size
        self._check(0)

    def _check(self, coming: int) -> None:
        if (
            self._entries > MAX_ARCHIVE_ENTRIES
            or self._entry + coming > MAX_UNPACKED_ENTRY
            or self._total + coming > MAX_UNPACKED_SIZE
        ):
            raise ArchiveTooLargeError(
                f"Entry {self._entries}: {self._total + coming} bytes in all"
            )


class BookZip(zipfile.ZipFile):
    """A ZIP that is a book, or holds one: every reading of a book's archive
    goes through here.

    What an entry unpacks to is counted as it comes out, in pieces. The size
    it declares cannot be relied on: ``ZipFile.read`` unpacks all there is,
    however large, and only then cuts it to that size."""

    def __init__(self, path) -> None:
        super().__init__(path)
        self._unpacked = UnpackedSize()
        self._counted: set[int] = set()

    def pieces(
        self, name: str | zipfile.ZipInfo, limit: int | None = None
    ) -> Iterator[bytes]:
        """An entry, a piece at a time; ``limit`` is one of its own. Raises
        KeyError when there is none, ArchiveTooLargeError when it is too
        large."""
        entry = name if isinstance(name, zipfile.ZipInfo) else self.getinfo(name)
        # (An entry read again is no more of the book.)
        again = entry.header_offset in self._counted
        unpacked = UnpackedSize() if again else self._unpacked
        self._counted.add(entry.header_offset)
        unpacked.next_entry(0)
        size = 0
        with self.open(entry) as file:
            while piece := file.read(_PIECE):
                unpacked.add(len(piece))
                size += len(piece)
                if limit is not None and size > limit:
                    raise ArchiveTooLargeError(f"{entry.filename}: over {limit} bytes")
                yield piece

    def read(
        self,
        name: str | zipfile.ZipInfo,
        pwd: bytes | None = None,
        *,
        limit: int | None = None,
    ) -> bytes:
        whole = io.BytesIO()
        for piece in self.pieces(name, limit):
            whole.write(piece)
        return whole.getvalue()

    def copy_entry(self, entry: zipfile.ZipInfo, out: zipfile.ZipFile) -> None:
        """Write an entry to another archive as it is."""
        with out.open(copy.copy(entry), "w") as file:
            for piece in self.pieces(entry):
                file.write(piece)


def refuse_oversized_zip(path: str) -> None:
    """Refuse a ZIP (an EPUB is one too) by the sizes its directory
    declares, before anything in it is unpacked. That tells an honest book
    from one that is too large. What an entry really unpacks to is seen when
    it is read: see BookZip."""
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
    except (zipfile.BadZipFile, OSError):
        return  # Not a ZIP, or one nothing can be unpacked from.
    size = UnpackedSize()
    for entry in entries:
        size.next_entry(entry.file_size)
        size.add(entry.file_size)
