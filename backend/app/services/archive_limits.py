"""What an uploaded archive may unpack to.

An upload is at most 500 MB, so an honest book stays far below these
limits; a file built to expand without end (a few kilobytes that unpack
to gigabytes) does not.
"""

import zipfile

MAX_UNPACKED_SIZE = 4 * 1024**3
MAX_UNPACKED_ENTRY = 1024**3
MAX_ARCHIVE_ENTRIES = 100_000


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


def refuse_oversized_zip(path: str) -> None:
    """Refuse a ZIP (an EPUB is one too) by the sizes its directory
    declares, before anything in it is unpacked. Reading an entry never
    yields more than it declared, so the declaration is a true bound."""
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
    except (zipfile.BadZipFile, OSError):
        return  # Not a ZIP, or one nothing can be unpacked from.
    size = UnpackedSize()
    for entry in entries:
        size.next_entry(entry.file_size)
        size.add(entry.file_size)
