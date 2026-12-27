"""The page manifest of an EPUB: its spine, one entry per page, with the
image each page shows. This is what an image pager reads instead of
laying the XHTML out — a comic packed from its archive and a bought
image-only manga EPUB both come out as the same list.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import asdict, dataclass
from functools import cache

from lxml import etree

from app.services.archive_limits import MAX_DOCUMENT_SIZE, BookZip
from app.services.images import image_size
from app.services.markup import attribute_values

_CONTAINER_NS = {"c": "urn:oasis:names:tc:opendocument:xmlns:container"}
_OPF_NS = {"opf": "http://www.idpf.org/2007/opf"}
_IMG_RE = re.compile(r"<img\b[^>]*", re.IGNORECASE)
_SRC_RE = re.compile(r"\ssrc=[\"']", re.IGNORECASE)
_SVG_IMAGE_RE = re.compile(r"<(?:svg:)?image\b[^>]*", re.IGNORECASE)
_HREF_RE = re.compile(r"\s(?:xlink:)?href=[\"']", re.IGNORECASE)
_META_RE = re.compile(r"<meta\b[^>]*", re.IGNORECASE)
_VIEWPORT_RE = re.compile(r"\bname=[\"']viewport[\"']", re.IGNORECASE)
_CONTENT_RE = re.compile(r"\bcontent=[\"']", re.IGNORECASE)
_SIZE_RE = re.compile(r"(width|height)\s*=\s*(\d+)")
_XHTML_TYPES = {"application/xhtml+xml", "text/html"}


@dataclass
class Page:
    index: int
    href: str
    image: str | None
    width: int | None
    height: int | None
    spread: str | None
    linear: bool


@dataclass
class PageManifest:
    layout: str
    direction: str
    pages: list[Page]

    def to_dict(self) -> dict:
        return asdict(self)


def _resolve(base: str, target: str) -> str:
    target = target.split("#", 1)[0].split("?", 1)[0]
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(base), target))


def _first_value(
    tag: re.Pattern[str], attribute: re.Pattern[str], text: str
) -> str | None:
    """The attribute, from the first of these tags where it says something."""
    for found in tag.finditer(text):
        for value in attribute_values(attribute, text, *found.span()):
            if value[1]:
                return value[1]
    return None


def _viewport_content(text: str) -> str | None:
    for meta in _META_RE.finditer(text):
        if name := _VIEWPORT_RE.search(text, *meta.span()):
            values = attribute_values(_CONTENT_RE, text, name.end(), meta.end())
            if value := next(values, None):
                return value[1]
    return None


def _viewport(text: str) -> tuple[int, int] | None:
    content = _viewport_content(text)
    if content is None:
        return None
    found = {k.lower(): int(v) for k, v in _SIZE_RE.findall(content)}
    if "width" in found and "height" in found:
        return found["width"], found["height"]
    return None


def _spread(properties: str) -> str | None:
    for prop in properties.split():
        if prop.endswith("page-spread-left"):
            return "left"
        if prop.endswith("page-spread-right"):
            return "right"
        if prop.endswith("page-spread-center"):
            return "center"
    return None


def read_page_manifest(file_path: str) -> PageManifest:
    """Read the spine of the EPUB at ``file_path`` as a list of pages."""
    with BookZip(file_path) as zf:
        container = etree.fromstring(zf.read("META-INF/container.xml"))
        rootfile = container.find(".//c:rootfile", _CONTAINER_NS)
        if rootfile is None:
            raise ValueError("No rootfile in container.xml")
        opf_path = rootfile.get("full-path", "")
        opf = etree.fromstring(zf.read(opf_path))

        layout = "reflowable"
        for meta in opf.iterfind(".//opf:metadata/opf:meta", _OPF_NS):
            if meta.get("property") == "rendition:layout":
                layout = (meta.text or "").strip() or layout
            elif (
                meta.get("name") == "fixed-layout"
                and (meta.get("content") or "").lower() == "true"
            ):
                layout = "pre-paginated"

        items = {
            item.get("id"): (
                item.get("href", ""),
                item.get("media-type", ""),
                item.get("properties", ""),
            )
            for item in opf.iterfind(".//opf:manifest/opf:item", _OPF_NS)
        }
        spine = opf.find(".//opf:spine", _OPF_NS)
        direction = "default"
        if spine is not None:
            direction = spine.get("page-progression-direction") or "default"

        names = set(zf.namelist())

        # (Looked at once, however often the spine names it.)
        @cache
        def look(
            path: str, media_type: str
        ) -> tuple[str | None, tuple[int, int] | None]:
            """The image a page shows, and the page's size."""
            image = None
            size = None
            if (
                media_type in _XHTML_TYPES
                and path in names
                and zf.getinfo(path).file_size <= MAX_DOCUMENT_SIZE
            ):
                text = zf.read(path).decode("utf-8", errors="replace")
                shown = _first_value(_IMG_RE, _SRC_RE, text) or _first_value(
                    _SVG_IMAGE_RE, _HREF_RE, text
                )
                if shown:
                    candidate = _resolve(path, shown)
                    if candidate in names:
                        image = candidate
                size = _viewport(text)
            elif media_type.startswith("image/") and path in names:
                image = path
            if size is None and image is not None:
                try:
                    # (Only as far as it says how large the picture is.)
                    with zf.open(image) as file:
                        size = image_size(file)
                except Exception:
                    size = None
            return image, size

        pages: list[Page] = []
        for itemref in [] if spine is None else spine.iterfind("opf:itemref", _OPF_NS):
            item = items.get(itemref.get("idref"))
            if item is None:
                continue
            href, media_type, item_props = item
            page_path = _resolve(opf_path, href)
            image, size = look(page_path, media_type)
            spread = _spread(itemref.get("properties", "")) or _spread(item_props)
            pages.append(
                Page(
                    index=len(pages),
                    href=page_path,
                    image=image,
                    width=size[0] if size else None,
                    height=size[1] if size else None,
                    spread=spread,
                    linear=(itemref.get("linear") or "yes").lower() != "no",
                )
            )
    return PageManifest(layout=layout, direction=direction, pages=pages)
