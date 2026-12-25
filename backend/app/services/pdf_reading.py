"""A PDF put in order for reading over a network.

The reader fetches the parts of a PDF it needs for the page on screen. In
many files that is far too much, or takes far too many steps: what says
where the pages are lies scattered over the whole file, and to show the
first page pdf.js looks at everything that page refers to — all the pictures
of the book, where the pages share one list of them.

So the reader is given a copy that shows the same and is laid out for it:

- a page refers only to what it uses;
- form fields and other notes on a page are part of its drawing (a field
  that is on every page leads from the first page to all others);
- the pages' records lie together at the end of the file, where reading a
  PDF starts.

The book's file itself is never touched. The copy is made when a PDF is
read, and goes when it has not been for a week: making it again takes a
second or two.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
import uuid
import zlib
from pathlib import Path

from app.services.isolated import limit_resources, run_isolated

logger = logging.getLogger(__name__)

_TIME_LIMIT = 120  # seconds; a large book takes three
_RECORDS_PER_STREAM = 200
_DAY = 24 * 3600
_KEPT_UNREAD = 7 * _DAY


def make_reading_copy(pdf_path: str, out_path: str) -> None:
    """Write the reading copy of a PDF. One that cannot be made is an empty
    file, so that it is not tried again on every request."""
    out = Path(out_path).absolute()
    out.parent.mkdir(parents=True, exist_ok=True)
    unfinished = Path(f"{out}.tmp-{uuid.uuid4().hex[:8]}")
    try:
        problem = _run(str(Path(pdf_path).absolute()), str(unfinished))
        if problem:
            logger.warning("No reading copy of %s: %s", pdf_path, problem)
            unfinished.write_bytes(b"")
        unfinished.replace(out)
    finally:
        unfinished.unlink(missing_ok=True)


def mark_read(path: str) -> None:
    """The copy is in use: its file's date says when it last was, to the
    day."""
    if time.time() - os.path.getmtime(path) > _DAY:
        os.utime(path)


def remove_unread_copies(directory: str) -> int:
    """Delete the copies nobody has read from for a week."""
    removed = 0
    for path in Path(directory).glob("*.reading.pdf*"):
        if time.time() - path.stat().st_mtime > _KEPT_UNREAD:
            path.unlink(missing_ok=True)
            removed += 1
    return removed


def _run(pdf_path: str, out_path: str) -> str | None:
    try:
        done = run_isolated(__name__, pdf_path, out_path, timeout=_TIME_LIMIT)
    except subprocess.TimeoutExpired:
        return f"gave up after {_TIME_LIMIT} s"
    if done.returncode == 0:
        return None
    return f"{done.returncode} {done.stderr.decode(errors='replace')[-1000:]}"


# --- In the process -------------------------------------------------------


def convert(pdf_path: str, out_path: str) -> None:
    import pikepdf

    with pikepdf.open(pdf_path) as pdf:
        pages = len(pdf.pages)
        pdf.remove_unreferenced_resources()
        pdf.flatten_annotations("screen")
        # The book's outline and text come from elsewhere (pdf_pages), and
        # the structure for screen readers names every line of the book.
        for key in ("/AcroForm", "/StructTreeRoot", "/Metadata", "/PieceInfo"):
            if key in pdf.Root:
                del pdf.Root[key]
        pdf.save(
            out_path,
            object_stream_mode=pikepdf.ObjectStreamMode.generate,
            # (As it was: a file that may not be printed stays one.)
            encryption=pdf.is_encrypted,
            # (Made again it is the same file, for whoever has read part of it.)
            deterministic_id=not pdf.is_encrypted,
        )
        encrypted = pdf.is_encrypted
    # (What is in an encrypted file cannot be written over in the clear.)
    if not encrypted:
        _gather_pages(out_path)
    with pikepdf.open(out_path) as copy:
        if len(copy.pages) != pages:
            raise ValueError(f"{len(copy.pages)} pages of {pages}")


def _gather_pages(path: str) -> None:
    """Write the records of the pages once more, together, at the end of the
    file. That is how a PDF is changed without rewriting it: of an object
    that is there twice, the later one counts."""
    import pikepdf

    with pikepdf.open(path) as pdf:
        records = [pdf.Root, *_page_tree(pdf.Root.Pages)]
        written = [(o.objgen[0], o.unparse(resolved=True)) for o in records]
        # (The number after the last one in use.)
        number = int(pdf.trailer.Size)
        root = pdf.Root.objgen[0]
        file_id = pdf.trailer.get("/ID")
        identity = b"/ID " + file_id.unparse() if file_id is not None else b""
    with open(path, "r+b") as f:
        f.seek(max(0, Path(path).stat().st_size - 1024))
        previous = int(f.read().rsplit(b"startxref", 1)[1].split()[0])
        f.seek(0, 2)
        # Where each object is: in which stream and the how manieth, or at
        # which place in the file.
        places: dict[int, bytes] = {}
        for start in range(0, len(written), _RECORDS_PER_STREAM):
            some = written[start : start + _RECORDS_PER_STREAM]
            index, bodies = [], b""
            for i, (record, body) in enumerate(some):
                index.append(b"%d %d" % (record, len(bodies)))
                bodies += body + b"\n"
                places[record] = _place(2, number, i)
            head = b" ".join(index) + b"\n"
            places[number] = _place(1, f.tell(), 0)
            f.write(
                _stream(
                    number,
                    b"/Type /ObjStm /N %d /First %d" % (len(some), len(head)),
                    head + bodies,
                )
            )
            number += 1
        at = f.tell()
        places[number] = _place(1, at, 0)
        numbers = sorted(places)
        f.write(
            _stream(
                number,
                b"/Type /XRef /Size %d /Root %d 0 R /Prev %d /W [1 5 2] /Index [%s] %s"
                % (
                    number + 1,
                    root,
                    previous,
                    b" ".join(b"%d 1" % n for n in numbers),
                    identity,
                ),
                b"".join(places[n] for n in numbers),
            )
        )
        f.write(b"startxref\n%d\n%%%%EOF\n" % at)


def _page_tree(node):
    """The node, and all below it."""
    waiting = [node]
    seen = set()
    while waiting:
        node = waiting.pop()
        if not node.is_indirect or node.objgen in seen:
            continue
        seen.add(node.objgen)
        yield node
        waiting.extend(reversed(list(node.get("/Kids", []))))


def _place(kind: int, where: int, index: int) -> bytes:
    return bytes([kind]) + where.to_bytes(5, "big") + index.to_bytes(2, "big")


def _stream(number: int, entries: bytes, data: bytes) -> bytes:
    data = zlib.compress(data)
    return (
        b"%d 0 obj\n<< %s /Filter /FlateDecode /Length %d >>\nstream\n"
        % (number, entries, len(data))
        + data
        + b"\nendstream\nendobj\n"
    )


def main() -> None:
    limit_resources()
    convert(*sys.argv[1:])


if __name__ == "__main__":
    main()
