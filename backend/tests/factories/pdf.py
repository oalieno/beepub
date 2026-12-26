"""Build small PDFs in memory, written by hand so that a test can say
exactly what is in the file: pages, outline, document information and,
where asked, a password."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

A5 = (420, 595)

_SIZE = 12  # points
_LEADING = 18
_MARGIN = 48


@dataclass
class PdfPage:
    """A page and its lines, from the top. (An empty one is a gap.)"""

    lines: list[str] = field(default_factory=list)
    size: tuple[float, float] = A5
    rotate: int = 0
    crop: tuple[float, float, float, float] | None = None
    # Whether the font says which characters its glyphs are.
    mapped: bool = True
    # Replaces the page's drawing altogether.
    content: bytes | None = None
    # The rectangles of the page that are links, and what the link does, in
    # PDF's own words. ("%(page 2)d" is the third page.)
    links: list[tuple[tuple[float, float, float, float], str]] = field(
        default_factory=list
    )


@dataclass
class PdfOutline:
    title: str
    page: int | None = None  # 0-based
    children: list[PdfOutline] = field(default_factory=list)


def _text(value: str) -> bytes:
    """A string object, in UTF-16 as every writer does for non-Latin."""
    return b"<" + (b"\xfe\xff" + value.encode("utf-16-be")).hex().encode() + b">"


def _drawing(page: PdfPage) -> bytes:
    if page.content is not None:
        return page.content
    top = page.size[1] - _MARGIN - _SIZE
    out = []
    for number, line in enumerate(page.lines):
        if line:
            indent = len(line) - len(line.lstrip(" "))
            glyphs = line.lstrip(" ").encode("utf-16-be").hex()
            x, y = _MARGIN + indent * _SIZE, top - number * _LEADING
            font = "F1" if page.mapped else "F2"
            out.append(f"BT /{font} {_SIZE} Tf {x} {y} Td <{glyphs}> Tj ET")
    return "\n".join(out).encode()


def _to_unicode(pages: list[PdfPage]) -> bytes:
    """Which character each glyph is. Glyph numbers are UTF-16 units here,
    so each is itself. (Every glyph is an em wide.)"""
    used = "".join(line for page in pages for line in page.lines)
    codes = used.encode("utf-16-be")
    units = sorted({codes[i : i + 2].hex() for i in range(0, len(codes), 2)})
    out = "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
    out += "/CMapName /Test def /CMapType 2 def\n"
    out += "1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
    for start in range(0, len(units), 100):
        some = units[start : start + 100]
        out += f"{len(some)} beginbfchar\n"
        out += "".join(f"<{unit}> <{unit}>\n" for unit in some)
        out += "endbfchar\n"
    return (out + "endcmap end end").encode()


_PADDING = bytes.fromhex(
    "28bf4e5e4e758a4164004e56fffa01082e2e00b6d0683e802f0ca9fe6453697a"
)


def _rc4(key: bytes, data: bytes) -> bytes:
    state = list(range(256))
    j = 0
    for i in range(256):
        j = (j + state[i] + key[i % len(key)]) % 256
        state[i], state[j] = state[j], state[i]
    out = bytearray()
    i = j = 0
    for byte in data:
        i = (i + 1) % 256
        j = (j + state[i]) % 256
        state[i], state[j] = state[j], state[i]
        out.append(byte ^ state[(state[i] + state[j]) % 256])
    return bytes(out)


class _Encryption:
    """The oldest of the standard ones: RC4 with a key of 40 bits.
    ``password`` opens the file; an empty one leaves only the restrictions
    (no printing, no copying)."""

    file_id = b"0123456789abcdef"

    def __init__(self, password: str) -> None:
        padded = (password.encode() + _PADDING)[:32]
        owner = hashlib.md5((b"the owner" + _PADDING)[:32]).digest()[:5]
        self.o = _rc4(owner, padded)
        self.p = -3904
        seed = padded + self.o + self.p.to_bytes(4, "little", signed=True)
        self.key = hashlib.md5(seed + self.file_id).digest()[:5]
        self.u = _rc4(self.key, _PADDING)

    def _apply(self, number: int, data: bytes) -> bytes:
        seed = self.key + number.to_bytes(3, "little") + b"\0\0"
        return _rc4(hashlib.md5(seed).digest()[:10], data)

    def strings(self, number: int, body: bytes) -> bytes:
        return re.sub(
            rb"<((?:[0-9a-f]{2})+)>",
            lambda m: (
                b"<"
                + self._apply(number, bytes.fromhex(m[1].decode())).hex().encode()
                + b">"
            ),
            body,
        )

    def stream(self, number: int, data: bytes) -> bytes:
        return self._apply(number, data)


def build_pdf(
    pages: list[PdfPage] | None = None,
    *,
    title: str | None = None,
    author: str | None = None,
    language: str | None = None,
    outline: list[PdfOutline] | None = None,
    right_to_left: bool = False,
    password: str | None = None,
) -> bytes:
    """``password`` "" makes a file anyone can open but that forbids
    printing and copying; None makes an ordinary one."""
    pages = [PdfPage(["Page one."])] if pages is None else pages
    encryption = None if password is None else _Encryption(password)
    objects: list[tuple[bytes, bytes | None]] = []

    def add(body: bytes, stream: bytes | None = None) -> int:
        objects.append((body, stream))
        return len(objects)

    def put(number: int, body: bytes) -> None:
        objects[number - 1] = (body, None)

    catalog, tree = add(b""), add(b"")
    cmap = add(b"", _to_unicode(pages))
    glyphs = add(
        b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Test /DW 1000"
        b" /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >>"
        b" /FontDescriptor << /Type /FontDescriptor /FontName /Test /Flags 4"
        b" /FontBBox [0 -200 1000 800] /ItalicAngle 0 /Ascent 800 /Descent -200"
        b" /CapHeight 700 /StemV 80 >> >>"
    )
    font = b"<< /Type /Font /Subtype /Type0 /BaseFont /Test /Encoding /Identity-H"
    font += b" /DescendantFonts [%d 0 R]" % glyphs
    mapped = add(font + b" /ToUnicode %d 0 R >>" % cmap)
    unmapped = add(font + b" >>")

    kids = []
    for page in pages:
        drawing = add(b"", _drawing(page))
        body = b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %g %g]" % (
            tree,
            *page.size,
        )
        if page.crop:
            body += b" /CropBox [%g %g %g %g]" % page.crop
        if page.rotate:
            body += b" /Rotate %d" % page.rotate
        body += b" /Contents %d 0 R" % drawing
        if page.links:
            body += b" /Annots [" + b" ".join(b"%d 0 R" % add(b"") for _ in page.links)
            body += b"]"
        body += b" /Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> >>" % (
            mapped,
            unmapped,
        )
        kids.append(add(body))
    refs = b" ".join(b"%d 0 R" % kid for kid in kids)
    names = {f"page {i}": kid for i, kid in enumerate(kids)}
    for page, kid in zip(pages, kids, strict=True):
        annots = re.search(rb"/Annots \[([^]]*)\]", objects[kid - 1][0])
        numbers = re.findall(rb"(\d+) 0 R", annots[1]) if annots else []
        for number, (rect, does) in zip(numbers, page.links, strict=True):
            put(
                int(number),
                b"<< /Type /Annot /Subtype /Link /Rect [%g %g %g %g] %s >>"
                % (*rect, (does % names).encode()),
            )
    put(tree, b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), refs))

    def bookmarks(entries: list[PdfOutline], parent: int) -> bytes:
        numbers = [add(b"") for _ in entries]
        for i, entry in enumerate(entries):
            body = b"<< /Title %s /Parent %d 0 R" % (_text(entry.title), parent)
            if i > 0:
                body += b" /Prev %d 0 R" % numbers[i - 1]
            if i + 1 < len(numbers):
                body += b" /Next %d 0 R" % numbers[i + 1]
            if entry.page is not None:
                body += b" /Dest [%d 0 R /Fit]" % kids[entry.page]
            if entry.children:
                body += bookmarks(entry.children, numbers[i])
            put(numbers[i], body + b" >>")
        return b" /First %d 0 R /Last %d 0 R" % (numbers[0], numbers[-1])

    body = b"<< /Type /Catalog /Pages %d 0 R" % tree
    if outline:
        root = add(b"")
        put(root, b"<< /Type /Outlines%s >>" % bookmarks(outline, root))
        body += b" /Outlines %d 0 R" % root
    if right_to_left:
        body += b" /ViewerPreferences << /Direction /R2L >>"
    if language:
        body += b" /Lang " + _text(language)
    put(catalog, body + b" >>")

    info = b""
    if title is not None:
        info += b" /Title " + _text(title)
    if author is not None:
        info += b" /Author " + _text(author)
    trailer = b"/Root %d 0 R /Info %d 0 R" % (catalog, add(b"<<%s >>" % info))

    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, (body, stream) in enumerate(objects, start=1):
        offsets.append(len(out))
        if encryption:
            body = encryption.strings(number, body)
        if stream is not None:
            data = encryption.stream(number, stream) if encryption else stream
            body = b"<< /Length %d >>\nstream\n%s\nendstream" % (len(data), data)
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    if encryption:
        offsets.append(len(out))
        out += (
            b"%d 0 obj\n<< /Filter /Standard /V 1 /R 2 /O <%s> /U <%s> /P %d >>\nendobj\n"
            % (
                len(offsets),
                encryption.o.hex().encode(),
                encryption.u.hex().encode(),
                encryption.p,
            )
        )
        file_id = encryption.file_id.hex().encode()
        trailer += b" /Encrypt %d 0 R /ID [<%s> <%s>]" % (
            len(offsets),
            file_id,
            file_id,
        )
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(offsets) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d %s >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(offsets) + 1,
        trailer,
        start,
    )
    return bytes(out)
