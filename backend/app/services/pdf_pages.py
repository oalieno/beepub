"""PDF → its pages as an EPUB, for everything that reads a book's contents.

The book's file is the PDF itself. Beside it we keep a pre-paginated EPUB
made from it: one document per page with the page's size and its text, the
outline as the table of contents, and the first page as the cover. The text
tools read it as they read any EPUB. The reader takes the pages' sizes from
``pages.json`` and draws them from the PDF, which the package names as
``book.pdf`` though the archive does not hold it.

PDFium runs in a process of its own (``python -m app.services.pdf_pages``,
see isolated.py): a file that breaks it is a refused upload.
"""

from __future__ import annotations

import ctypes
import io
import json
import logging
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import uuid
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO
from xml.sax.saxutils import escape

from app.services.isbn import is_valid_isbn
from app.services.isolated import limit_resources, run_isolated

logger = logging.getLogger(__name__)

MAX_PAGES = 20_000
# Where the page EPUB says the PDF is.
PDF_ENTRY = "OEBPS/book.pdf"

_TIME_LIMIT = 300  # seconds; an 889-page book takes a few
_COVER_SIZE = 1600  # pixels, the longer side
_MAX_OUTLINE = 5_000
_ISBN_PAGES = 10  # looked at from either end of the book


class PdfError(ValueError):
    """The file is not a PDF we can take: the message is what the uploader
    is told."""


_ENCRYPTED = "The PDF needs a password to open"
_UNREADABLE = "The file is not a PDF, or it is damaged"
_TOO_LONG = f"The PDF has more than {MAX_PAGES:,} pages"

# What the process says by its exit code. (Anything else is a crash.)
_REFUSALS = {10: _ENCRYPTED, 11: _UNREADABLE, 12: _TOO_LONG}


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
        raise PdfError(_UNREADABLE) from exc
    if done.returncode == 0:
        return
    refusal = _REFUSALS.get(done.returncode)
    if refusal is None:
        tail = done.stderr.decode(errors="replace")[-2000:]
        logger.warning("Reading %s ended with %d: %s", pdf_path, done.returncode, tail)
    raise PdfError(refusal or _UNREADABLE)


# --- In the process -------------------------------------------------------


@dataclass
class _Entry:
    """A line of the outline."""

    title: str
    page: int | None  # 0-based
    children: list[_Entry] = field(default_factory=list)


@dataclass
class _Line:
    text: str
    left: float
    right: float
    bottom: float
    top: float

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
_SENTENCE_END = tuple(".!?:;\"'”’。！？：；」』）…")


def clean(text: str) -> str:
    return " ".join(_UNPRINTABLE_RE.sub("", text).split())


def join_lines(first: str, second: str) -> str:
    """Two lines of one paragraph as running text."""
    if first.endswith("\xad"):  # a word broken at the line's end
        return first[:-1] + second
    if _UNSPACED_RE.match(first[-1]) or _UNSPACED_RE.match(second[0]):
        return first + second
    return f"{first} {second}"


def paragraphs(lines: list[_Line]) -> list[str]:
    """The page's lines put together into paragraphs, as far as their
    places on the page tell: a gap, another size of type, an indent, or a
    sentence that ends well before the margin."""
    if not lines:
        return []
    upright = sum(line.height > line.right - line.left for line in lines)
    if upright * 2 > len(lines):  # vertical text, seen lying on its side
        lines = [
            _Line(line.text, -line.top, -line.bottom, line.left, line.right)
            for line in lines
        ]
    drops = [a.bottom - b.bottom for a, b in zip(lines, lines[1:], strict=False)]
    pitch = statistics.median([d for d in drops if d > 0] or [0])
    right = max(line.right for line in lines)
    found = [lines[0].text]
    for before, line, drop in zip(lines, lines[1:], drops, strict=False):
        size = min(before.height, line.height)
        # (Going up the page is a new column, and says nothing.)
        apart = drop > 1.4 * pitch
        resized = max(before.height, line.height) > 1.3 * size
        indented = drop > 0 and size < line.left - before.left < 5 * size
        ended = before.right < right - 3 * size and before.text.endswith(_SENTENCE_END)
        if apart or resized or indented or ended:
            found.append(line.text)
        else:
            found[-1] = join_lines(found[-1], line.text)
    return [text.replace("\xad", "") for text in found]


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
                raise PdfError(_ENCRYPTED) from exc
            raise PdfError(_UNREADABLE) from exc
        if len(self._doc) > MAX_PAGES:
            raise PdfError(_TOO_LONG)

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

    def page(self, index: int) -> tuple[float, float, list[str]]:
        """The page's width and height in points, as it is shown (cropped
        and turned), and its text. A damaged page is an empty one: the rest
        of the book can still be read."""
        import pypdfium2

        size = None
        try:
            page = self._doc[index]
            size = page.get_size()
            textpage = page.get_textpage()
            texts = paragraphs(list(self._lines(textpage)))
            textpage.close()
            page.close()
        except pypdfium2.PdfiumError as exc:
            logger.warning("Page %d: %s", index + 1, exc)
            texts = []
        width, height = size or (0, 0)
        if not (width >= 1 and height >= 1):
            width, height = 612, 792
        return width, height, texts

    def _lines(self, textpage) -> Iterator[_Line]:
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
        start = 0
        for end in range(count + 1):
            if end < count and codes[end] not in (0x0A, 0x0D):
                continue
            line = self._line(textpage, codes, start, end)
            if line:
                yield line
            start = end + 1

    def _line(self, textpage, codes: list[int], start: int, end: int) -> _Line | None:
        broken = end > start and (
            codes[end - 1] in (0x02, 0xFFFE)  # what PDFium puts for the hyphen
            or self._raw.FPDFText_IsHyphen(textpage, end - 1) == 1
        )
        units = [c for c in codes[start : end - broken] if c <= 0x10FFFF]
        text = "".join(map(chr, units))
        # (Characters past the first plane may come as surrogate pairs.)
        text = text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
        text = clean(text)
        if not text:
            return None
        inked = [i for i in range(start, end) if codes[i] > 0x20]
        left, bottom, right, top = textpage.get_charbox(inked[0], loose=True)
        last = textpage.get_charbox(inked[-1], loose=True)
        return _Line(
            text=text + "\xad" * broken,
            left=min(left, last[0]),
            right=max(right, last[2]),
            bottom=min(bottom, last[1]),
            top=max(top, last[3]),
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
    return f"p{index + 1:04d}.xhtml"


def _document(lang: str, title: str, head: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        f'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{lang}">\n'
        f'<head>\n<meta charset="utf-8"/>\n<title>{escape(title)}</title>\n{head}'
        f"</head>\n<body>\n{body}</body>\n</html>\n"
    )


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
    isbn: str | None = None

    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as epub:
        epub.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        epub.writestr("META-INF/container.xml", _CONTAINER)
        for index, chapter in enumerate(chapters):
            width, height, texts = pdf.page(index)
            sizes.append([round(width, 2), round(height, 2)])
            if not isbn and (
                index < _ISBN_PAGES or index >= len(chapters) - _ISBN_PAGES
            ):
                isbn = find_isbn("\n".join(texts))
            viewport = (
                '<meta name="viewport" content="'
                f'width={round(width)}, height={round(height)}"/>\n'
            )
            body = "".join(f"<p>{escape(text)}</p>\n" for text in texts)
            epub.writestr(
                f"OEBPS/{_page_name(index)}", _document(lang, chapter, viewport, body)
            )
        epub.writestr("OEBPS/pages.json", json.dumps({"pages": sizes}))
        toc = f'<nav epub:type="toc" id="toc">\n{_nav_list(outline or [_Entry(title, 0)])}</nav>\n'
        epub.writestr("OEBPS/nav.xhtml", _document(lang, title, "", toc))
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
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="pdf" href="book.pdf" media-type="application/pdf"/>',
        '<item id="pages" href="pages.json" media-type="application/json"/>',
    ]
    if cover:
        metadata.append('<meta name="cover" content="cover-image"/>')
        manifest.append(
            '<item id="cover-image" href="cover.jpg" media-type="image/jpeg" properties="cover-image"/>'
        )
    manifest += [
        f'<item id="p{i + 1:04d}" href="{_page_name(i)}" media-type="application/xhtml+xml"/>'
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
        return next(code for code, text in _REFUSALS.items() if text == str(exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
