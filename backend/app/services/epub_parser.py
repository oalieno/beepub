import logging
import posixpath
import re
from typing import Any

from app.services.storage import save_cover_bytes
from app.vendor import ebooklib
from app.vendor.ebooklib import epub

_HANT_REGIONS = {"TW", "HK", "MO"}

logger = logging.getLogger(__name__)


def _script_of(code: str) -> str | None:
    """'ja', 'zh-Hans' or 'zh-Hant' for a declared language, None for any
    other — a bare 'zh' names no script."""
    parts = code.replace("_", "-").split("-")
    language = parts[0].lower()
    if language == "ja":
        return "ja"
    if language != "zh" or len(parts) == 1:
        return None
    rest = {p.upper() for p in parts[1:]}
    if "HANT" in rest or rest & _HANT_REGIONS:
        return "zh-Hant"
    return "zh-Hans"


_DETECTED_SCRIPT = {"ja": "ja", "zh-CN": "zh-Hans", "zh-TW": "zh-Hant"}


def book_language(declared: list[str], file_path: str) -> str | None:
    """The book's language: what the package declares, unless its text is
    plainly Chinese or Japanese and no declared language says so. Tools
    stamp 'en' on books they know nothing about (calibre's default), and
    a package may list several."""
    from app.services.txt2epub import detect_language
    from app.services.zh_epub import sample_text

    values = [v.strip() for v in declared if v and v.strip().lower() != "und"]
    try:
        detected = detect_language(sample_text(file_path), "utf-8")
    except Exception:
        detected = None
    script = _DETECTED_SCRIPT.get(detected or "")
    if script:
        return next((v for v in values if _script_of(v) == script), detected)
    if detected == "zh":
        # Chinese of no clear script: any declared Chinese says more.
        return next((v for v in values if v.lower().startswith("zh")), "zh")
    return values[0] if values else None


def is_valid_isbn(value: str) -> bool:
    """ISBN-10 or ISBN-13 with a correct check digit. An unschemed
    identifier only counts as an ISBN when it checks out: Kindle files
    carry a random 10-digit uid that would otherwise pass as one."""
    digits = value.replace("-", "").replace(" ", "").upper()
    if len(digits) == 10 and digits[:9].isdigit() and digits[9] in "0123456789X":
        total = sum((10 - i) * int(d) for i, d in enumerate(digits[:9]))
        total += 10 if digits[9] == "X" else int(digits[9])
        return total % 11 == 0
    if len(digits) == 13 and digits.isdigit():
        total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits))
        return total % 10 == 0
    return False


def parse_epub_metadata(file_path: str) -> dict[str, Any]:
    """Extract metadata from an EPUB file."""
    result = {
        "epub_title": None,
        "epub_authors": None,
        "epub_publisher": None,
        "epub_language": None,
        "epub_isbn": None,
        "epub_description": None,
        "epub_published_date": None,
        "epub_series": None,
        "epub_series_index": None,
        "epub_tags": None,
    }
    # A file that cannot be opened as an EPUB at all must fail the upload
    # (the router turns this into a 400); anything after that is best-effort,
    # because real-world EPUBs get metadata wrong in endless ways.
    book = epub.read_epub(file_path, options={"ignore_ncx": True})

    try:
        title = book.get_metadata("DC", "title")
        if title:
            result["epub_title"] = title[0][0]

        creators = book.get_metadata("DC", "creator")
        if creators:
            result["epub_authors"] = [c[0] for c in creators if c[0]]

        publisher = book.get_metadata("DC", "publisher")
        if publisher:
            result["epub_publisher"] = publisher[0][0]

        language = book.get_metadata("DC", "language")
        result["epub_language"] = book_language(
            [value for value, _ in language or []], file_path
        )

        description = book.get_metadata("DC", "description")
        if description:
            result["epub_description"] = description[0][0]

        # Calibre writes a book without a date as 0101-01-01.
        for value, _ in book.get_metadata("DC", "date") or []:
            if value and not value.startswith("0101-01-01"):
                result["epub_published_date"] = value
                break

        identifiers = book.get_metadata("DC", "identifier")
        for ident in identifiers:
            # (EPUB 3 writes it as urn:isbn:978…)
            value = re.sub(r"^(urn:)?isbn:\s*", "", ident[0] or "", flags=re.I)
            attrs = ident[1] if len(ident) > 1 else {}
            scheme = attrs.get("opf:scheme", "").lower()
            if is_valid_isbn(value) or (value and "isbn" in scheme):
                result["epub_isbn"] = value.replace("-", "")
                break

        subjects = book.get_metadata("DC", "subject")
        if subjects:
            tags = [s[0] for s in subjects if s[0]]
            if tags:
                result["epub_tags"] = tags

        opf_meta = book.get_metadata("OPF", "meta")
        for _value, attrs in opf_meta:
            name = (attrs or {}).get("name", "").lower()
            content = (attrs or {}).get("content", "")
            if name == "calibre:series" and content:
                result["epub_series"] = content
            elif name == "calibre:series_index" and content:
                try:
                    result["epub_series_index"] = float(content)
                except (ValueError, TypeError):
                    pass

    except Exception:
        # The book is still taken, with whatever was read before this —
        # but not without a trace of why the rest is missing.
        logger.exception("Could not read all metadata from %s", file_path)
    return result


def extract_cover(file_path: str, cover_path: str) -> bool:
    """Extract cover image from EPUB. Returns True if successful."""

    def _is_image_item(item: Any) -> bool:
        media_type = (getattr(item, "media_type", "") or "").lower()
        if media_type.startswith("image/"):
            return True
        item_type = item.get_type()
        return item_type in (ebooklib.ITEM_IMAGE, ebooklib.ITEM_COVER)

    def _first_img_src_from_html(content: bytes) -> str | None:
        text = content.decode("utf-8", errors="ignore")
        # Try <img src="...">
        match = re.search(r"<img[^>]+src=[\"']([^\"']+)[\"']", text, re.IGNORECASE)
        if match:
            return match.group(1)
        # Try SVG <image xlink:href="..."> or <image href="...">
        match = re.search(
            r"<image[^>]+(?:xlink:)?href=[\"']([^\"']+)[\"']", text, re.IGNORECASE
        )
        if match:
            return match.group(1)
        return None

    def _normalize_href(base_href: str, target_href: str) -> str:
        target = (target_href or "").split("#", 1)[0].split("?", 1)[0]
        if not target:
            return ""
        if target.startswith("/"):
            return target.lstrip("/")
        base_dir = posixpath.dirname(base_href)
        return posixpath.normpath(posixpath.join(base_dir, target))

    def _resolve_image_from_document(doc_href: str) -> Any | None:
        doc_item = book.get_item_with_href(doc_href)
        if not doc_item:
            return None

        src = _first_img_src_from_html(doc_item.get_content())
        if not src:
            return None

        img_href = _normalize_href(doc_href, src)
        if not img_href:
            return None
        img_item = book.get_item_with_href(img_href)
        if img_item and _is_image_item(img_item):
            return img_item
        return None

    try:
        book = epub.read_epub(file_path, options={"ignore_ncx": True})

        # Try to find cover image
        cover_item = None
        cover_id = None

        # Method 1: look for cover metadata
        cover_meta = book.get_metadata("OPF", "cover")
        if cover_meta:
            cover_id = cover_meta[0][1].get("content")

        # OPF2 meta tags are often stored as OPF/meta with attrs {name, content}
        if not cover_id:
            opf_meta = book.get_metadata("OPF", "meta")
            for _value, attrs in opf_meta:
                if ((attrs or {}).get("name") or "").lower() == "cover":
                    cover_id = (attrs or {}).get("content")
                    if cover_id:
                        break

        if cover_id:
            candidate = book.get_item_with_id(cover_id)
            if candidate and _is_image_item(candidate):
                cover_item = candidate

        # Method 1b: guide reference type="cover" may point to cover HTML
        if cover_item is None:
            for ref in getattr(book, "guide", []) or []:
                if (ref.get("type") or "").lower() != "cover":
                    continue
                href = (ref.get("href") or "").split("#", 1)[0]
                if not href:
                    continue
                candidate = book.get_item_with_href(href)
                if candidate and _is_image_item(candidate):
                    cover_item = candidate
                    break
                candidate = _resolve_image_from_document(href)
                if candidate is not None:
                    cover_item = candidate
                    break

        # Method 2: EPUB 3 — look for item with properties="cover-image"
        if cover_item is None:
            for item in book.get_items():
                if "cover-image" in (getattr(item, "properties", None) or []):
                    if _is_image_item(item):
                        cover_item = item
                    break

        # Method 3: look for item with id containing "cover"
        if cover_item is None:
            for item in book.get_items():
                if _is_image_item(item) and "cover" in (item.get_id() or "").lower():
                    cover_item = item
                    break

        # Method 3b: look for cover html doc by id/href then resolve first <img>
        if cover_item is None:
            for item in book.get_items():
                item_id = (item.get_id() or "").lower()
                item_name = (item.get_name() or "").lower()
                if "cover" in item_id or "cover" in item_name:
                    candidate = _resolve_image_from_document(item.get_name())
                    if candidate is not None:
                        cover_item = candidate
                        break

        # Method 4: first image
        if cover_item is None:
            for item in book.get_items():
                if _is_image_item(item):
                    cover_item = item
                    break

        # Method 5: fallback from first spine document image
        if cover_item is None:
            for spine_item in getattr(book, "spine", []) or []:
                if not spine_item:
                    continue
                item_id = spine_item[0] if isinstance(spine_item, tuple) else spine_item
                doc_item = book.get_item_with_id(item_id)
                if not doc_item:
                    continue
                candidate = _resolve_image_from_document(doc_item.get_name())
                if candidate is not None:
                    cover_item = candidate
                    break

        if cover_item is None:
            return False

        return save_cover_bytes(cover_item.get_content(), cover_path)

    except Exception:
        return False
