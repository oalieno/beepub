"""PDF → its pages as an EPUB, for everything that reads a book's contents.

The book's file is the PDF itself. Beside it we keep a pre-paginated EPUB
made from it: one document per page with the page's size and its text, the
outline as the table of contents, and the first page as the cover. The text
tools read it as they read any EPUB. The reader takes the pages' sizes from
``pages.json`` and draws them from the PDF, which the package names as
``book.pdf`` though the archive does not hold it.

So that text can be selected on the drawn page, every paragraph says where
its characters are (``data-at``, see Paragraph), and ``text.json`` has the
paragraphs of the whole book, to search it by. A book without any text has
no ``text.json``.

PDFium runs in a process of its own (``python -m app.services.pdf_pages``,
see isolated.py): a file that breaks it is a refused upload.
"""

from __future__ import annotations

import ctypes
import io
import json
import logging
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import uuid
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO
from xml.sax.saxutils import escape, quoteattr

from app import errors
from app.errors import BookFileError
from app.services.isbn import is_valid_isbn
from app.services.isolated import limit_resources, run_isolated

logger = logging.getLogger(__name__)

MAX_PAGES = 20_000
# Where the page EPUB says the PDF is.
PDF_ENTRY = "OEBPS/book.pdf"
# The archive's comment, at the very end of the file. To be counted up when
# what is in a page EPUB changes: those made before are then made again.
_FORMAT = b"BeePub pages 3"
# Where in the archive its documents are. A browser keeps what it was given
# under a name for a day, so what is made otherwise is named otherwise.
_DIR = "v3"

_TIME_LIMIT = 300  # seconds; an 889-page book takes a few
_COVER_SIZE = 1600  # pixels, the longer side
_MAX_OUTLINE = 5_000
_ISBN_PAGES = 10  # looked at from either end of the book


class PdfError(BookFileError):
    """The file is not a PDF we can take."""


# What the process says by its exit code. (Anything else is a crash.)
_REFUSALS = {
    10: errors.PDF_PASSWORD,
    11: errors.PDF_INVALID,
    12: errors.PDF_TOO_LONG,
}


def make_page_epub(pdf_path: str, out_path: str, title_hint: str) -> None:
    """Write the page EPUB of the PDF at ``pdf_path`` to ``out_path``, all
    of it or none. ``title_hint`` names a PDF that does not say its title."""
    out = Path(out_path).absolute()
    out.parent.mkdir(parents=True, exist_ok=True)
    unfinished = Path(f"{out}.tmp-{uuid.uuid4().hex[:8]}")
    try:
        _run(str(Path(pdf_path).absolute()), str(unfinished), title_hint)
        unfinished.replace(out)
    finally:
        unfinished.unlink(missing_ok=True)


def is_current(page_epub: str) -> bool:
    """Whether a page EPUB is as they are made now. (Asked on every request
    for a part of one, so by its last few bytes.)"""
    with open(page_epub, "rb") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - len(_FORMAT)))
        return f.read() == _FORMAT


def device_copy(pdf_path: str, page_epub: str, scratch_dir: str) -> BinaryIO:
    """The page EPUB with the PDF inside it, a book in one file for a
    device to keep. It is written to a file that has no name and is gone
    once closed."""
    out = tempfile.TemporaryFile(dir=scratch_dir)
    try:
        with open(page_epub, "rb") as pages:
            shutil.copyfileobj(pages, out)
        with zipfile.ZipFile(out, "a") as epub:
            epub.write(pdf_path, PDF_ENTRY, zipfile.ZIP_STORED)
    except BaseException:
        out.close()
        raise
    return out


def _run(pdf_path: str, out_path: str, title_hint: str) -> None:
    try:
        done = run_isolated(
            __name__, pdf_path, out_path, title_hint, timeout=_TIME_LIMIT
        )
    except subprocess.TimeoutExpired as exc:
        logger.warning("Gave up on %s after %d s", pdf_path, _TIME_LIMIT)
        raise PdfError(errors.PDF_INVALID) from exc
    if done.returncode == 0:
        return
    refusal = _REFUSALS.get(done.returncode)
    if refusal is None:
        tail = done.stderr.decode(errors="replace")[-2000:]
        logger.warning("Reading %s ended with %d: %s", pdf_path, done.returncode, tail)
    raise PdfError(refusal or errors.PDF_INVALID)


# --- In the process -------------------------------------------------------


@dataclass
class _Entry:
    """A line of the outline."""

    title: str
    page: int | None  # 0-based
    children: list[_Entry] = field(default_factory=list)


# Where a character is on the page as it is shown: left, top, right and
# bottom, in points from the page's top left corner.
_Box = tuple[float, float, float, float]
_FAR = 100_000  # points: no page is that large


@dataclass
class _Line:
    text: str
    # (These are the PDF's own coordinates, which go up the page.)
    left: float
    right: float
    bottom: float
    top: float
    # For every character of the text its box, if it has one.
    boxes: list[_Box | None]
    # Which way the letters face: where the next one would be.
    facing: str = "r"

    @property
    def height(self) -> float:
        return self.top - self.bottom


# What XML cannot carry, and the characters of a font's own (private use),
# which mean nothing outside it.
_UNPRINTABLE_RE = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ue000-\uf8ff\ufffe\uffff\ufffd]"
)
# Scripts written without spaces between words, and their punctuation.
_UNSPACED_RE = re.compile(
    "[\u2e80-\u303f\u3040-\u30ff\u3100-\u31ff\u3400-\u4dbf\u4e00-\u9fff"
    "\uf900-\ufaff\uff00-\uffef\U00020000-\U0003ffff]"
)
# What PDFium puts for the hyphen of a word broken at a line's end.
_BROKEN = (0x02, 0xFFFE)
_SENTENCE_END = tuple(".!?:;\"'”’。！？：；」』）…")


def clean(text: str) -> str:
    return " ".join(_UNPRINTABLE_RE.sub("", text).split())


@dataclass
class Paragraph:
    text: str
    # Where its characters are on the page. For each of its runs (a line, or
    # as much of one as lies together), with ";" between them:
    #     offset x y width height direction advance advance …
    # A run starts at that offset in the text, is in that box, and goes to
    # the right, left, down or up (r, l, d, u). Every UTF-16 unit of it has
    # an advance: how much further it takes the run. Offsets count UTF-16
    # units; the rest is in tenths of a point.
    at: str


@dataclass
class Link:
    """A place on the page that leads somewhere when touched."""

    boxes: list[_Box]
    page: int | None = None  # 0-based
    # Where on that page, as it is shown.
    x: float | None = None
    y: float | None = None
    url: str | None = None


def _joined(lines: list[_Line]) -> Paragraph:
    """The lines of one paragraph as running text."""
    text = ""
    parts: list[tuple[str | None, list[int]]] = []
    for line, after in zip(lines, [*lines[1:], None], strict=True):
        chars = [
            (char, box)
            for char, box in zip(line.text, line.boxes, strict=True)
            if char != "\xad"
        ]
        if after and not (
            line.text.endswith("\xad")  # a word broken at the line's end
            or _UNSPACED_RE.match(line.text[-1])
            or _UNSPACED_RE.match(after.text[0])
        ):
            chars.append((" ", None))
        text += "".join(char for char, _ in chars)
        for place, advances in _where(chars, line.facing):
            # (One of which nothing is known goes with the one before it, or
            # the one after.)
            if parts and (place is None or parts[-1][0] is None):
                before, earlier = parts.pop()
                place, advances = before or place, earlier + advances
            parts.append((place, advances))
    at = []
    offset = 0
    for place, advances in parts:
        if place:
            at.append(" ".join(map(str, [offset, place, *advances])))
        offset += len(advances)
    return Paragraph(text, ";".join(at))


# For each direction: which sides of a box a character starts and ends at,
# whether that way coordinates grow, and which sides are along it.
_SIDES = {
    "r": (0, 2, 1, 1, 3),
    "l": (2, 0, -1, 1, 3),
    "d": (1, 3, 1, 0, 2),
    "u": (3, 1, -1, 0, 2),
}


def _where(
    chars: list[tuple[str, _Box | None]], facing: str
) -> list[tuple[str | None, list[int]]]:
    """The places of a line's runs, and their characters' advances.

    What PDFium takes for one line goes on in the next where a word is
    broken, and a character may be anywhere after another."""
    direction = _direction([box for _, box in chars if box]) or facing
    first, _, sign, near, far = _SIDES[direction]
    runs: list[list[tuple[str, _Box | None]]] = [[]]
    band: tuple[float, float] | None = None  # what the run is within
    before = 0.0
    for char in chars:
        if box := char[1]:
            start, low, high = sign * box[first], box[near], box[far]
            if band and (
                start < before - (high - low) or low >= band[1] or high <= band[0]
            ):
                runs.append([])
                band = None
            band = (min(band[0], low), max(band[1], high)) if band else (low, high)
            before = start
        runs[-1].append(char)
    return [_place(run, direction) for run in runs]


def _place(
    chars: list[tuple[str, _Box | None]], direction: str
) -> tuple[str | None, list[int]]:
    known = [box for _, box in chars if box]
    if not known:
        return None, [0 for char, _ in chars for _ in range(_units(char))]
    left = round(min(box[0] for box in known) * 10)
    top = round(min(box[1] for box in known) * 10)
    right = round(max(box[2] for box in known) * 10)
    bottom = round(max(box[3] for box in known) * 10)
    first, last, sign, *_ = _SIDES[direction]
    origin = (left, top, right, bottom)[first]
    # From where to where each character is along the run. (Boxes overlap a
    # little, and a space of PDFium's making has none.)
    starts: list[int] = []
    end = 0  # of the last character that has a box
    unknown = 0  # characters since
    for _, box in chars:
        if box is None:
            unknown += 1
            continue
        start = sign * (round(box[first] * 10) - origin)
        start = max(start, starts[-1]) if starts else 0
        if unknown:
            # The first of them takes the gap.
            gap = min(max(end, starts[-1]), start) if starts else 0
            starts += [gap, *[start] * (unknown - 1)]
            unknown = 0
        starts.append(start)
        end = sign * (round(box[last] * 10) - origin)
    end = max(end, starts[-1])
    ends = [*starts[1:], *[end] * (unknown + 1)]
    starts += [end] * unknown
    advances = []
    for (char, _), start, stop in zip(chars, starts, ends, strict=True):
        advances += [stop - start, *[0] * (_units(char) - 1)]
    return f"{left} {top} {right - left} {bottom - top} {direction}", advances


def _units(char: str) -> int:
    return 2 if char > "\uffff" else 1


def _direction(boxes: list[_Box]) -> str | None:
    """Which way a line runs: where most of its characters are from the one
    before. (Letters that stand upright may be written downwards.)"""
    steps = {"r": 0, "l": 0, "d": 0, "u": 0}
    for one, other in zip(boxes[:50], boxes[1:50], strict=False):
        across = (other[0] + other[2] - one[0] - one[2]) / 2
        down = (other[1] + other[3] - one[1] - one[3]) / 2
        step = max(abs(across), abs(down))
        if not 0 < step < 3 * max(one[2] - one[0], one[3] - one[1]):
            continue  # over the other one, or somewhere else
        if abs(across) == step:
            steps["r" if across > 0 else "l"] += 1
        else:
            steps["d" if down > 0 else "u"] += 1
    way = max(steps, key=steps.__getitem__)
    return way if steps[way] else None


def paragraphs(lines: list[_Line]) -> list[Paragraph]:
    """The page's lines put together into paragraphs, as far as their
    places on the page tell: a gap, another size of type, an indent, or a
    sentence that ends well before the margin."""
    if not lines:
        return []
    upright = sum(line.height > line.right - line.left for line in lines)
    if upright * 2 > len(lines):  # vertical text, seen lying on its side
        lines = [
            replace(
                line,
                left=-line.top,
                right=-line.bottom,
                bottom=line.left,
                top=line.right,
            )
            for line in lines
        ]
    drops = [a.bottom - b.bottom for a, b in zip(lines, lines[1:], strict=False)]
    pitch = statistics.median([d for d in drops if d > 0] or [0])
    right = max(line.right for line in lines)
    found = [[lines[0]]]
    for before, line, drop in zip(lines, lines[1:], drops, strict=False):
        size = min(before.height, line.height)
        # (Going up the page is a new column, and says nothing.)
        apart = drop > 1.4 * pitch
        resized = max(before.height, line.height) > 1.3 * size
        # (Under a number or a bullet the second line is further in than the
        # first: there the sentence goes on.)
        goes_on = not before.text.endswith(_SENTENCE_END) and (
            line.text[0].islower() or before.right > right - 3 * size
        )
        indented = (
            drop > 0 and size < line.left - before.left < 5 * size and not goes_on
        )
        ended = before.right < right - 3 * size and before.text.endswith(_SENTENCE_END)
        if apart or resized or indented or ended:
            found.append([line])
        else:
            found[-1].append(line)
    return [_joined(some) for some in found]


def is_junk_title(title: str) -> bool:
    """Whether a PDF's title field holds something other than its title:
    what the program that wrote it left there."""
    return bool(
        not re.search(r"\w", title)
        or re.match(r"(untitled|microsoft (word|powerpoint|excel)\b)", title, re.I)
        or re.search(
            r"\.(docx?|pptx?|xlsx?|indd|qxd|qxp|tex|dvi|pdf|rtf)$", title, re.I
        )
        or re.search(r"[\\/].*[\\/]", title)  # a path
        # Chinese in a legacy code page, read as if it were Latin.
        or re.search("[\x80-\xff]{3}", title)
    )


_JUNK_AUTHORS = {"administrator", "admin", "user", "owner", "unknown", "anonymous"}


def split_authors(value: str) -> list[str]:
    """(Not at a comma: "Woolf, Virginia" is one person.)"""
    names = [
        clean(re.sub(r"\((author|editor)\)\s*$", "", name.strip(), flags=re.I))
        for name in re.split(r"[;；、]|\s&\s", value)
    ]
    return [
        name
        for name in names
        if name.lower() not in _JUNK_AUTHORS
        and not is_junk_title(name)
        and not name.isdecimal()
    ]


_ISBN_RE = re.compile(r"ISBN(?:-1[03])?[^\dXx]{0,20}(\d[\d \-‐-―]{8,20}[\dXx])", re.I)


def find_isbn(text: str) -> str | None:
    """The first ISBN that is said to be one and has the right check digit."""
    for match in _ISBN_RE.finditer(text):
        digits = re.sub(r"[^\dXx]", "", match.group(1)).upper()
        # (What follows may have run on: "…157 1" from the next line.)
        for length in (13, 10):
            if len(digits) >= length and is_valid_isbn(digits[:length]):
                return digits[:length]
    return None


class _Shown:
    """From a page's own coordinates to those of the page as it is shown,
    cropped and turned."""

    def __init__(self, page) -> None:
        self._left, self._bottom, self._right, self._top = page.get_bbox()
        self._turned = page.get_rotation() // 90  # clockwise

    def box(self, rect) -> _Box | None:
        left, top, right, bottom = rect.left, rect.top, rect.right, rect.bottom
        if left == right and bottom == top:
            return None
        # (What a damaged file says may be no number at all.)
        if not (-_FAR < left <= right < _FAR and -_FAR < bottom <= top < _FAR):
            return None
        if self._turned == 0:
            return (
                left - self._left,
                self._top - top,
                right - self._left,
                self._top - bottom,
            )
        if self._turned == 1:
            return (
                bottom - self._bottom,
                left - self._left,
                top - self._bottom,
                right - self._left,
            )
        if self._turned == 2:
            return (
                self._right - right,
                bottom - self._bottom,
                self._right - left,
                top - self._bottom,
            )
        return (
            self._top - top,
            self._right - right,
            self._top - bottom,
            self._right - left,
        )

    def facing(self, angle: float) -> str:
        """The direction of a character turned by an angle (clockwise)."""
        if not math.isfinite(angle):
            return "r"
        return "rdlu"[(round(angle / (math.pi / 2)) + self._turned) % 4]


def _around(one: _Box | None, other: _Box | None) -> _Box | None:
    if not one or not other:
        return one or other
    return (
        min(one[0], other[0]),
        min(one[1], other[1]),
        max(one[2], other[2]),
        max(one[3], other[3]),
    )


class _Pdf:
    """What we take from a PDF, by way of PDFium."""

    def __init__(self, path: str) -> None:
        import pypdfium2
        from pypdfium2 import raw

        self._raw = raw
        try:
            self._doc = pypdfium2.PdfDocument(Path(path))
        except pypdfium2.PdfiumError as exc:
            if exc.err_code == raw.FPDF_ERR_PASSWORD:
                raise PdfError(errors.PDF_PASSWORD) from exc
            raise PdfError(errors.PDF_INVALID) from exc
        self._places: dict[int, _Shown] = {}
        if len(self._doc) > MAX_PAGES:
            raise PdfError(errors.PDF_TOO_LONG)

    def __len__(self) -> int:
        return len(self._doc)

    def title(self) -> str | None:
        title = clean(self._doc.get_metadata_value("Title"))
        return None if is_junk_title(title) else title

    def authors(self) -> list[str]:
        return split_authors(self._doc.get_metadata_value("Author"))

    def language(self) -> str | None:
        raw = self._raw
        buffer = (ctypes.c_uint8 * 128)()
        chars = ctypes.cast(buffer, ctypes.POINTER(raw.FPDF_WCHAR))
        size = raw.FPDFCatalog_GetLanguage(self._doc, chars, len(buffer))
        value = bytes(buffer[: min(size, len(buffer))]).decode("utf-16-le", "ignore")
        value = value.strip("\0 ")
        return (
            value if re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*", value) else None
        )

    def right_to_left(self) -> bool:
        buffer = ctypes.create_string_buffer(16)
        self._raw.FPDF_VIEWERREF_GetName(self._doc, b"Direction", buffer, len(buffer))
        return buffer.value == b"R2L"

    def outline(self) -> list[_Entry]:
        top: list[_Entry] = []
        path: list[_Entry] = []
        for count, mark in enumerate(self._doc.get_toc()):
            if count == _MAX_OUTLINE:
                break
            dest = mark.get_dest()
            page = dest.get_index() if dest else None
            if page is not None and not 0 <= page < len(self):
                page = None
            entry = _Entry(clean(mark.get_title()), page)
            del path[mark.level :]
            (path[-1].children if path else top).append(entry)
            path.append(entry)
        return _reachable(top)

    def page(self, index: int) -> tuple[float, float, list[Paragraph], list[Link]]:
        """The page's width and height in points, as it is shown (cropped
        and turned), its text and its links. A damaged page is an empty one: the rest
        of the book can still be read."""
        import pypdfium2

        size = None
        texts: list[Paragraph] = []
        links: list[Link] = []
        try:
            page = self._doc[index]
            size = page.get_size()
            shown = _Shown(page)
            textpage = page.get_textpage()
            texts = paragraphs(list(self._lines(textpage, shown)))
            textpage.close()
            links = list(self._links(page, shown))
            page.close()
        except pypdfium2.PdfiumError as exc:
            logger.warning("Page %d: %s", index + 1, exc)
        width, height = size or (0, 0)
        if not (width >= 1 and height >= 1):
            width, height = 612, 792
        return width, height, texts, links

    def _links(self, page, shown: _Shown) -> Iterator[Link]:
        raw = self._raw
        position, link = ctypes.c_int(0), raw.FPDF_LINK()
        while raw.FPDFLink_Enumerate(page, position, link):
            target = self._target(link)
            if not target:
                continue
            quad, rect = raw.FS_QUADPOINTSF(), raw.FS_RECTF()
            rects = []
            # (One that goes on in the next line has a part in each.)
            for i in range(raw.FPDFLink_CountQuadPoints(link)):
                if raw.FPDFLink_GetQuadPoints(link, i, quad):
                    xs = (quad.x1, quad.x2, quad.x3, quad.x4)
                    ys = (quad.y1, quad.y2, quad.y3, quad.y4)
                    rects.append(raw.FS_RECTF(min(xs), max(ys), max(xs), min(ys)))
            if not rects and raw.FPDFLink_GetAnnotRect(link, rect):
                rects.append(rect)
            target.boxes = [box for box in map(shown.box, rects) if box]
            if target.boxes:
                yield target

    def _target(self, link) -> Link | None:
        raw = self._raw
        dest = raw.FPDFLink_GetDest(self._doc, link)
        action = None if dest else raw.FPDFLink_GetAction(link)
        if action:
            kind = raw.FPDFAction_GetType(action)
            if kind == raw.PDFACTION_URI:
                size = raw.FPDFAction_GetURIPath(self._doc, action, None, 0)
                buffer = ctypes.create_string_buffer(size)
                raw.FPDFAction_GetURIPath(self._doc, action, buffer, size)
                url = clean(buffer.value.decode("utf-8", "replace"))
                # (Nothing a page may not open: no script, no file.)
                if re.match(r"(https?://|mailto:)\S+$", url, re.I):
                    return Link([], url=url)
            elif kind == raw.PDFACTION_GOTO:
                dest = raw.FPDFAction_GetDest(self._doc, action)
        if not dest:
            return None
        index = raw.FPDFDest_GetDestPageIndex(self._doc, dest)
        if not 0 <= index < len(self):
            return None
        has_x, has_y, has_zoom = (ctypes.c_int() for _ in range(3))
        x, y, zoom = (ctypes.c_float() for _ in range(3))
        raw.FPDFDest_GetLocationInPage(dest, has_x, has_y, has_zoom, x, y, zoom)
        if not has_y.value:
            return Link([], page=index)
        left = x.value if has_x.value else 0
        box = self._shown(index).box(raw.FS_RECTF(left, y.value, left + 1, y.value - 1))
        return Link([], page=index, x=box[0], y=box[1]) if box else None

    def _shown(self, index: int) -> _Shown:
        """(Kept: the notes of a chapter all lead to a few pages.)"""
        if index not in self._places:
            page = self._doc[index]
            self._places[index] = _Shown(page)
            page.close()
        return self._places[index]

    def _lines(self, textpage, shown: _Shown) -> Iterator[_Line]:
        raw = self._raw
        count = max(raw.FPDFText_CountChars(textpage), 0)
        codes = [raw.FPDFText_GetUnicode(textpage, i) for i in range(count)]
        # A font that does not say which characters its glyphs are gives
        # arbitrary ones. Nothing is better than a page of those.
        step = max(count // 400, 1)
        sample = range(0, count, step)
        unknown = sum(raw.FPDFText_HasUnicodeMapError(textpage, i) == 1 for i in sample)
        if unknown * 4 > len(sample):
            return
        rects = (raw.FS_RECTF * count)()
        for i in range(count):
            if codes[i] > 0x20:
                raw.FPDFText_GetLooseCharBox(textpage, i, rects[i])
        start = 0
        for end in range(count + 1):
            # (Where a word is broken PDFium puts a mark for the hyphen, and
            # no line's end after it.)
            broken = end > start and codes[end - 1] in _BROKEN
            if end < count and codes[end] not in (0x0A, 0x0D) and not broken:
                continue
            line = self._line(textpage, shown, codes, rects, start, end)
            if line:
                yield line
            start = end if broken else end + 1

    def _line(
        self, textpage, shown: _Shown, codes: list[int], rects, start: int, end: int
    ) -> _Line | None:
        broken = end > start and (
            codes[end - 1] in _BROKEN
            or self._raw.FPDFText_IsHyphen(textpage, end - 1) == 1
        )
        text: list[str] = []
        boxes: list[_Box | None] = []
        spaced = False
        i = start
        while i < end - broken:
            code, box = codes[i], shown.box(rects[i])
            i += 1
            # (Characters past the first plane may come as surrogate pairs.)
            if 0xD800 <= code < 0xDC00 and i < end - broken:
                low = codes[i]
                if 0xDC00 <= low < 0xE000:
                    code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                    box = _around(box, shown.box(rects[i]))
                    i += 1
            char = chr(code) if code <= 0x10FFFF else "\ufffd"
            if not "!" <= char <= "~" and _UNPRINTABLE_RE.match(char):
                continue
            if char.isspace():
                spaced = True
                continue
            if spaced and text:
                text.append(" ")
                boxes.append(None)
            spaced = False
            text.append(char)
            boxes.append(box)
        if not text:
            return None
        if broken:
            text.append("\xad")
            boxes.append(None)
        inked = [i for i in range(start, end) if codes[i] > 0x20]
        first, last = rects[inked[0]], rects[inked[-1]]
        return _Line(
            text="".join(text),
            left=min(first.left, last.left),
            right=max(first.right, last.right),
            bottom=min(first.bottom, last.bottom),
            top=max(first.top, last.top),
            boxes=boxes,
            facing=shown.facing(self._raw.FPDFText_GetCharAngle(textpage, inked[0])),
        )

    def cover(self) -> bytes | None:
        """The first page as a JPEG."""
        try:
            page = self._doc[0]
            scale = _COVER_SIZE / max(*page.get_size(), 1)
            image = page.render(scale=scale).to_pil().convert("RGB")
        except Exception as exc:  # A book without a cover is still a book.
            logger.warning("No cover: %s", exc)
            return None
        out = io.BytesIO()
        image.save(out, "JPEG", quality=88)
        return out.getvalue()


def _reachable(entries: list[_Entry]) -> list[_Entry]:
    """The outline with every entry on a page: a heading that points
    nowhere takes the page of what is under it, and one with nothing under
    it is left out."""
    kept = []
    for entry in entries:
        entry.children = _reachable(entry.children)
        if entry.page is None and entry.children:
            entry.page = entry.children[0].page
        if entry.page is None:
            kept += entry.children
        elif entry.title:
            kept.append(entry)
        else:
            kept += entry.children
    return kept


def _chapter_titles(outline: list[_Entry], pages: int) -> list[str]:
    """For every page, the outline entry it is under."""
    starts: dict[int, str] = {}

    def walk(entries: list[_Entry]) -> None:
        for entry in entries:
            if entry.page is not None:
                starts.setdefault(entry.page, entry.title)
            walk(entry.children)

    walk(outline)
    titles = []
    current = ""
    for page in range(pages):
        current = starts.get(page, current)
        titles.append(current)
    return titles


_CONTAINER = """\
<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""


def _page_name(index: int) -> str:
    return f"page-{index + 1:04d}.xhtml"


def _document(lang: str, title: str, head: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        f'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{lang}">\n'
        f'<head>\n<meta charset="utf-8"/>\n<title>{escape(title)}</title>\n{head}'
        f"</head>\n<body>\n{body}</body>\n</html>\n"
    )


def _anchor(link: Link) -> str:
    """A link as an element without text: ``data-at`` is its boxes, and
    ``data-to`` where on the page it leads to, all in tenths of a point."""
    at = ";".join(
        f"{x * 10:.0f} {y * 10:.0f} {(right - x) * 10:.0f} {(bottom - y) * 10:.0f}"
        for x, y, right, bottom in link.boxes
    )
    to = ""
    if link.x is not None and link.y is not None:
        to = f' data-to="{link.x * 10:.0f} {link.y * 10:.0f}"'
    href = link.url or _page_name(link.page or 0)
    return f'<a href={quoteattr(href)} data-at="{at}"{to}></a>\n'


def _nav_list(entries: list[_Entry]) -> str:
    items = []
    for entry in entries:
        below = f"\n{_nav_list(entry.children)}" if entry.children else ""
        items.append(
            f'<li><a href="{_page_name(entry.page or 0)}">{escape(entry.title)}</a>'
            f"{below}</li>\n"
        )
    return f"<ol>\n{''.join(items)}</ol>\n"


def convert(pdf_path: str, out_path: str, title_hint: str) -> None:
    pdf = _Pdf(pdf_path)
    title = pdf.title() or clean(title_hint) or "Untitled"
    lang = pdf.language() or "und"
    outline = pdf.outline()
    chapters = _chapter_titles(outline, len(pdf))
    sizes: list[list[float]] = []
    words: list[list[str]] = []
    isbn: str | None = None

    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as epub:
        epub.comment = _FORMAT
        epub.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        epub.writestr("META-INF/container.xml", _CONTAINER)
        for index, chapter in enumerate(chapters):
            width, height, texts, links = pdf.page(index)
            sizes.append([round(width, 2), round(height, 2)])
            words.append([p.text for p in texts])
            if not isbn and (
                index < _ISBN_PAGES or index >= len(chapters) - _ISBN_PAGES
            ):
                isbn = find_isbn("\n".join(p.text for p in texts))
            viewport = (
                '<meta name="viewport" content="'
                f'width={round(width)}, height={round(height)}"/>\n'
            )
            body = "".join(f'<p data-at="{p.at}">{escape(p.text)}</p>\n' for p in texts)
            # (After the text, whose places are counted from the first.)
            body += "".join(map(_anchor, links))
            epub.writestr(
                f"OEBPS/{_DIR}/{_page_name(index)}",
                _document(lang, chapter, viewport, body),
            )
        epub.writestr("OEBPS/pages.json", json.dumps({"pages": sizes}))
        has_text = any(any(page) for page in words)
        if has_text:
            epub.writestr(
                f"OEBPS/{_DIR}/text.json",
                json.dumps({"pages": words}, ensure_ascii=False),
            )
        toc = f'<nav epub:type="toc" id="toc">\n{_nav_list(outline or [_Entry(title, 0)])}</nav>\n'
        epub.writestr(f"OEBPS/{_DIR}/toc.xhtml", _document(lang, title, "", toc))
        cover = pdf.cover()
        if cover:
            epub.writestr("OEBPS/cover.jpg", cover, zipfile.ZIP_STORED)
        epub.writestr(
            "OEBPS/content.opf",
            _package(
                title=title,
                authors=pdf.authors(),
                isbn=isbn,
                lang=lang,
                pages=len(chapters),
                text=has_text,
                cover=bool(cover),
                rtl=pdf.right_to_left(),
            ),
        )


def _package(
    *,
    title: str,
    authors: list[str],
    isbn: str | None,
    lang: str,
    pages: int,
    text: bool,
    cover: bool,
    rtl: bool,
) -> str:
    metadata = [f'<dc:identifier id="uid">urn:uuid:{uuid.uuid4()}</dc:identifier>']
    if isbn:
        metadata.append(f"<dc:identifier>{isbn}</dc:identifier>")
    metadata.append(f"<dc:title>{escape(title)}</dc:title>")
    metadata += [f"<dc:creator>{escape(name)}</dc:creator>" for name in authors]
    modified = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    metadata += [
        f"<dc:language>{lang}</dc:language>",
        f'<meta property="dcterms:modified">{modified}</meta>',
        '<meta property="rendition:layout">pre-paginated</meta>',
        '<meta property="rendition:orientation">auto</meta>',
        '<meta property="rendition:spread">auto</meta>',
    ]
    manifest = [
        f'<item id="nav" href="{_DIR}/toc.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="pdf" href="book.pdf" media-type="application/pdf"/>',
        '<item id="pages" href="pages.json" media-type="application/json"/>',
    ]
    if text:
        manifest.append(
            f'<item id="text" href="{_DIR}/text.json" media-type="application/json"/>'
        )
    if cover:
        metadata.append('<meta name="cover" content="cover-image"/>')
        manifest.append(
            '<item id="cover-image" href="cover.jpg" media-type="image/jpeg" properties="cover-image"/>'
        )
    manifest += [
        f'<item id="p{i + 1:04d}" href="{_DIR}/{_page_name(i)}" media-type="application/xhtml+xml"/>'
        for i in range(pages)
    ]
    spine = [f'<itemref idref="p{i + 1:04d}"/>' for i in range(pages)]
    direction = ' page-progression-direction="rtl"' if rtl else ""
    newline = "\n    "
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
        'prefix="rendition: http://www.idpf.org/vocab/rendition/#" '
        f'unique-identifier="uid" xml:lang="{lang}">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f"    {newline.join(metadata)}\n  </metadata>\n"
        f"  <manifest>\n    {newline.join(manifest)}\n  </manifest>\n"
        f"  <spine{direction}>\n    {newline.join(spine)}\n  </spine>\n"
        "</package>\n"
    )


def main() -> int:
    limit_resources()
    pdf_path, out_path, title_hint = sys.argv[1:]
    try:
        convert(pdf_path, out_path, title_hint)
    except PdfError as exc:
        return next(code for code, why in _REFUSALS.items() if why == exc.problem)
    return 0


if __name__ == "__main__":
    sys.exit(main())
