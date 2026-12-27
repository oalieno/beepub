"""MOBI / AZW3 → EPUB, the canonical file everything else reads.

KindleUnpack (the ``mobi`` package) does the format work. A KF8 book
(AZW3, or the KF8 half of a hybrid MOBI) unpacks straight to an EPUB —
KF8 is an EPUB in a Palm database, so that conversion is near lossless.
An old MOBI7 book unpacks to one HTML file plus its images; that HTML is
split on the page breaks and packed into an EPUB here. Print-replica
(PDF-in-a-MOBI) and encrypted books are rejected.

KindleUnpack trusts its input: a file made for it can keep it busy without
end, or have it write a thousand times its own size. So all of this runs in a
process of its own (``python -m app.services.mobi2epub``, see isolated.py),
which reads the one file and writes to the one folder it is given.
"""

from __future__ import annotations

import builtins
import errno
import io
import logging
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from xml.sax.saxutils import escape

from lxml import etree, html

from app.services.archive_limits import (
    MAX_UNPACKED_ENTRY,
    ArchiveTooLargeError,
    BookZip,
    UnpackedSize,
)
from app.services.isolated import limit_resources, run_isolated
from app.services.markup import body_of

logger = logging.getLogger(__name__)

# Seconds. The largest upload there may be, 500 MB of pictures, takes half a
# minute, on a slow machine a few times that. (And after this long nginx has
# given up on the request.)
_TIME_LIMIT = 300
# What the process makes, in the folder it is given.
_EPUB = "book.epub"

# What the process says by its exit code. (Anything else is a crash.)
_ENCRYPTED = 10
_INVALID = 11
_TOO_LARGE = 12


class MobiError(ValueError):
    """The file is not a MOBI/AZW3 we can convert."""


class DrmProtectedError(MobiError):
    """The book is encrypted; nothing to convert."""


def convert_mobi_to_epub(src_path: str, out_path: str) -> None:
    """Write the EPUB for the MOBI/AZW3 at ``src_path`` to ``out_path``.
    Raises DrmProtectedError, ArchiveTooLargeError for a file that unpacks to
    more than a book does, and MobiError for any other we cannot convert."""
    with tempfile.TemporaryDirectory(
        prefix="beepub-mobi-", ignore_cleanup_errors=True
    ) as folder:
        _run(str(Path(src_path).absolute()), folder)
        shutil.move(os.path.join(folder, _EPUB), out_path)


def _run(src_path: str, folder: str) -> None:
    try:
        done = run_isolated(__name__, src_path, folder, timeout=_TIME_LIMIT)
    except subprocess.TimeoutExpired as exc:
        logger.warning("Gave up on %s after %d s", src_path, _TIME_LIMIT)
        raise MobiError(f"Not converted in {_TIME_LIMIT} s") from exc
    if done.returncode == 0:
        return
    said = done.stderr.decode(errors="replace")[-2000:].strip()
    if done.returncode == _ENCRYPTED:
        raise DrmProtectedError(said)
    if done.returncode == _TOO_LARGE:
        raise ArchiveTooLargeError(said)
    if done.returncode != _INVALID:
        logger.warning("Reading %s ended with %d: %s", src_path, done.returncode, said)
    raise MobiError(said or f"Ended with {done.returncode}")


# --- In the process -------------------------------------------------------


def convert(src_path: str, folder: str) -> None:
    """Unpack the MOBI into the folder, and make the EPUB there."""
    from mobi.kindleunpack import unpackBook

    unpacked = os.path.join(folder, "unpacked")
    out_path = os.path.join(folder, _EPUB)
    with _writing_counted():
        unpackBook(src_path, unpacked, epubver="A")
    kf8_dir = os.path.join(unpacked, "mobi8")
    if os.path.isdir(kf8_dir):
        epubs = [n for n in os.listdir(kf8_dir) if n.endswith(".epub")]
        if epubs:
            _copy_kf8_epub(os.path.join(kf8_dir, epubs[0]), out_path)
            return
    mobi7_dir = os.path.join(unpacked, "mobi7")
    if os.path.exists(os.path.join(mobi7_dir, "book.html")):
        pack_mobi7(mobi7_dir, out_path)
        return
    raise MobiError("Not a text book (print replica or unknown layout)")


@contextmanager
def _writing_counted() -> Iterator[None]:
    """Holds what is written with ``open`` to the limits of an archive.

    KindleUnpack writes out every record, and any number of them may be said
    to be the same part of the file. The fonts among them are compressed."""
    size = UnpackedSize()
    plain_open = builtins.open

    class Counted(io.BufferedWriter):
        def write(self, data: bytes) -> int:
            size.add(len(data))
            return super().write(data)

    def counted_open(file, mode="r", *args, **kwargs):
        if mode != "wb":
            return plain_open(file, mode, *args, **kwargs)
        size.next_entry(0)
        return Counted(io.FileIO(file, "w"))

    builtins.open = counted_open
    try:
        yield
    finally:
        builtins.open = plain_open


_MOBI_UID_RE = re.compile(
    r"<dc:identifier(?![^<>]*scheme)([^<>]*)>\s*\d+\s*</dc:identifier>"
)


def _copy_kf8_epub(src: str, out_path: str) -> None:
    """KindleUnpack's EPUB, with the Kindle uid — a random number that
    the metadata pipeline could mistake for an ISBN — replaced by a UUID
    in the OPF. Everything else is copied entry for entry."""
    uid = f"urn:uuid:{uuid.uuid4()}"
    with BookZip(src) as zin, zipfile.ZipFile(out_path, "w") as zout:
        for info in zin.infolist():
            if not info.filename.endswith(".opf"):
                zin.copy_entry(info, zout)
                continue
            data = _MOBI_UID_RE.sub(
                lambda m: f"<dc:identifier{m.group(1)}>{uid}</dc:identifier>",
                zin.read(info).decode("utf-8", errors="replace"),
            ).encode("utf-8")
            zout.writestr(info, data, compress_type=info.compress_type)


# --------------------------------------------------------------------------
# MOBI7: one HTML file → chaptered EPUB
# --------------------------------------------------------------------------

_OPF_NS = {
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
}
_NCX_NS = {"ncx": "http://www.daisy.org/z3986/2005/ncx/"}
_PAGEBREAK_ID = "beepub-mobi-pagebreak"
_VOID_TAGS = frozenset(
    "area base br col embed hr img input link meta param source track wbr".split()
)
_SELF_CLOSING_RE = re.compile(r"<([A-Za-z][\w:-]*)(\s[^<>]*)?/>")
_MBP_TAG_RE = re.compile(r"</?mbp:(?!pagebreak)[\w-][^<>]*>", re.IGNORECASE)
_MBP_PAGEBREAK_RE = re.compile(r"<mbp:pagebreak\b[^<>]*>(?:</mbp:pagebreak>)?", re.I)

_CONTAINER = """\
<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""


@dataclass
class _Meta:
    title: str
    authors: list[str]
    language: str
    cover_href: str | None


def _read_opf(path: str) -> _Meta:
    """Title, creators, language and cover image from KindleUnpack's OPF."""
    meta = _Meta(title="Untitled", authors=[], language="en", cover_href=None)
    if not os.path.exists(path):
        return meta
    root = etree.parse(path).getroot()
    title = root.findtext(".//dc:title", namespaces=_OPF_NS)
    if title and title.strip():
        meta.title = title.strip()
    meta.authors = [
        c.text.strip()
        for c in root.findall(".//dc:creator", namespaces=_OPF_NS)
        if c.text and c.text.strip()
    ]
    language = root.findtext(".//dc:language", namespaces=_OPF_NS)
    if language and language.strip():
        meta.language = language.strip()
    cover_id = None
    for m in root.iter(f"{{{_OPF_NS['opf']}}}meta"):
        if (m.get("name") or "").lower() == "cover":
            cover_id = m.get("content")
    if cover_id:
        for item in root.iter(f"{{{_OPF_NS['opf']}}}item"):
            if item.get("id") == cover_id:
                meta.cover_href = item.get("href")
    return meta


def _read_ncx(path: str) -> list[tuple[str, str]]:
    """(label, fragment) per navPoint, in document order."""
    if not os.path.exists(path):
        return []
    root = etree.parse(path).getroot()
    points = []
    for np in root.iter(f"{{{_NCX_NS['ncx']}}}navPoint"):
        label = np.findtext("ncx:navLabel/ncx:text", namespaces=_NCX_NS) or ""
        content = np.find("ncx:content", namespaces=_NCX_NS)
        src = content.get("src") if content is not None else ""
        fragment = src.split("#", 1)[1] if src and "#" in src else ""
        if label.strip():
            points.append((label.strip(), fragment))
    return points


def _close_self_closing(match: re.Match[str]) -> str:
    tag, attrs = match.group(1), match.group(2) or ""
    if tag.lower() in _VOID_TAGS:
        return match.group(0)
    return f"<{tag}{attrs[:1]}{attrs[1:].rstrip()}></{tag}>"


def _prepare_html(raw: str) -> str:
    """The body's inner HTML, with Mobipocket's non-HTML smoothed out so
    the HTML parser reads it the way Kindle did: page breaks become <hr>
    markers, other mbp: tags vanish, and `<a id="..."/>` — which an HTML
    parser would otherwise leave open — is closed."""
    inner = body_of(raw)
    if inner is None:
        inner = raw
    inner = _MBP_PAGEBREAK_RE.sub(f'<hr id="{_PAGEBREAK_ID}"/>', inner)
    inner = _MBP_TAG_RE.sub("", inner)
    return _SELF_CLOSING_RE.sub(_close_self_closing, inner)


def split_chapters(raw: str) -> list[str]:
    """Split MOBI7 HTML on its page breaks into XHTML body fragments."""
    root = html.fragment_fromstring(_prepare_html(raw), create_parent="div")
    chunks: list[list[str]] = [[]]
    if root.text and root.text.strip():
        chunks[-1].append(escape(root.text))
    for el in root:
        if el.tag == "hr" and el.get("id") == _PAGEBREAK_ID:
            chunks.append([])
            if el.tail and el.tail.strip():
                chunks[-1].append(escape(el.tail))
            continue
        # One element per line: the text extractor reads paragraph breaks
        # from newlines, and Mobipocket HTML has none.
        chunks[-1].append(html.tostring(el, method="xml", encoding="unicode") + "\n")
    return ["".join(c) for c in chunks if "".join(c).strip()]


_ID_RE = re.compile(r'\sid="([^"]+)"')
_HREF_RE = re.compile(r'href="#([^"]+)"')


def pack_mobi7(src_dir: str, out_path: str) -> None:
    meta = _read_opf(os.path.join(src_dir, "content.opf"))
    points = _read_ncx(os.path.join(src_dir, "toc.ncx"))
    raw = open(os.path.join(src_dir, "book.html"), encoding="utf-8").read()
    chapters = split_chapters(raw)
    if not chapters:
        raise MobiError("The book has no text")

    hrefs = [f"text{i + 1:04d}.xhtml" for i in range(len(chapters))]
    anchor_file: dict[str, str] = {}
    for href, body in zip(hrefs, chapters, strict=True):
        for anchor in _ID_RE.findall(body):
            anchor_file.setdefault(anchor, href)

    def relink(m: re.Match[str]) -> str:
        target = anchor_file.get(m.group(1))
        return f'href="{target}#{m.group(1)}"' if target else m.group(0)

    lang = escape(meta.language)
    title = escape(meta.title)
    files = []
    for href, body in zip(hrefs, chapters, strict=True):
        files.append(
            (
                href,
                '<?xml version="1.0" encoding="utf-8"?>\n'
                '<html xmlns="http://www.w3.org/1999/xhtml" '
                f'xml:lang="{lang}">\n<head>\n<meta charset="utf-8"/>\n'
                f"<title>{title}</title>\n</head>\n<body>\n"
                f"{_HREF_RE.sub(relink, body)}\n</body>\n</html>\n",
            )
        )

    # TOC entries whose anchor we can place; a book with none gets a
    # single entry so the nav is never empty.
    toc = []
    for label, frag in points:
        file = anchor_file.get(frag)
        if file:
            toc.append((label, f"{file}#{frag}"))
    if not toc:
        toc = [(meta.title, hrefs[0])]

    images = []
    image_dir = os.path.join(src_dir, "Images")
    if os.path.isdir(image_dir):
        for name in sorted(os.listdir(image_dir)):
            mime = mimetypes.guess_type(name)[0]
            if mime and mime.startswith("image/"):
                images.append((f"Images/{name}", mime))

    uid = f"urn:uuid:{uuid.uuid4()}"
    manifest = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
    ]
    spine = []
    for i, (href, _) in enumerate(files, start=1):
        manifest.append(
            f'<item id="s{i:04d}" href="{href}" media-type="application/xhtml+xml"/>'
        )
        spine.append(f'<itemref idref="s{i:04d}"/>')
    cover_meta = ""
    for i, (href, mime) in enumerate(images, start=1):
        is_cover = href == meta.cover_href
        item_id = "cover-image" if is_cover else f"img{i:04d}"
        props = ' properties="cover-image"' if is_cover else ""
        manifest.append(
            f'<item id="{item_id}" href="{href}" media-type="{mime}"{props}/>'
        )
        if is_cover:
            cover_meta = '    <meta name="cover" content="cover-image"/>\n'
    creators = "".join(
        f"    <dc:creator>{escape(a)}</dc:creator>\n" for a in meta.authors
    )
    modified = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
        f'unique-identifier="uid" xml:lang="{lang}">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'    <dc:identifier id="uid">{uid}</dc:identifier>\n'
        f"    <dc:title>{title}</dc:title>\n"
        f"{creators}"
        f"    <dc:language>{lang}</dc:language>\n"
        f'    <meta property="dcterms:modified">{modified}</meta>\n'
        f"{cover_meta}"
        "  </metadata>\n"
        "  <manifest>\n    " + "\n    ".join(manifest) + "\n  </manifest>\n"
        '  <spine toc="ncx">\n    ' + "\n    ".join(spine) + "\n  </spine>\n"
        "</package>\n"
    )
    nav_items = "".join(
        f'<li><a href="{href}">{escape(label)}</a></li>\n' for label, href in toc
    )
    nav = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        f'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{lang}">\n'
        f'<head>\n<meta charset="utf-8"/>\n<title>{title}</title>\n</head>\n<body>\n'
        '<nav epub:type="toc" id="toc">\n<h1>Contents</h1>\n<ol>\n'
        f"{nav_items}</ol>\n</nav>\n</body>\n</html>\n"
    )
    nav_points = "".join(
        f'    <navPoint id="np{i}" playOrder="{i}"><navLabel><text>{escape(label)}'
        f'</text></navLabel><content src="{href}"/></navPoint>\n'
        for i, (label, href) in enumerate(toc, start=1)
    )
    ncx = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        "  <head>\n"
        f'    <meta name="dtb:uid" content="{uid}"/>\n'
        '    <meta name="dtb:depth" content="1"/>\n'
        '    <meta name="dtb:totalPageCount" content="0"/>\n'
        '    <meta name="dtb:maxPageNumber" content="0"/>\n'
        "  </head>\n"
        f"  <docTitle><text>{title}</text></docTitle>\n"
        "  <navMap>\n"
        f"{nav_points}"
        "  </navMap>\n"
        "</ncx>\n"
    )

    with zipfile.ZipFile(out_path, "w") as zf:
        info = zipfile.ZipInfo("mimetype")
        info.compress_type = zipfile.ZIP_STORED
        zf.writestr(info, "application/epub+zip")
        for name, data in (
            ("META-INF/container.xml", _CONTAINER),
            ("OEBPS/content.opf", opf),
            ("OEBPS/nav.xhtml", nav),
            ("OEBPS/toc.ncx", ncx),
        ):
            zf.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
        for href, xhtml in files:
            zf.writestr(f"OEBPS/{href}", xhtml, compress_type=zipfile.ZIP_DEFLATED)
        for href, _ in images:
            zf.write(os.path.join(src_dir, href), f"OEBPS/{href}")


def main() -> int:
    from loguru import logger as unpacker_log
    from mobi.kindleunpack import unpackException

    limit_resources(file_size=MAX_UNPACKED_ENTRY)
    unpacker_log.remove()  # It tells of every record.
    try:
        convert(*sys.argv[1:])
    except Exception as exc:
        # (Anything may go wrong with a file that is none: KindleUnpack looks
        # at nothing before it uses it.)
        print(f"{type(exc).__name__}: {str(exc)[:500]}", file=sys.stderr)
        if isinstance(exc, unpackException) and "encrypted" in str(exc).lower():
            return _ENCRYPTED
        if isinstance(exc, (ArchiveTooLargeError, MemoryError)) or (
            isinstance(exc, OSError) and exc.errno == errno.EFBIG
        ):
            return _TOO_LARGE
        return _INVALID
    return 0


if __name__ == "__main__":
    sys.exit(main())
