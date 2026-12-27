import asyncio
import os
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

from fastapi import HTTPException, UploadFile, status

from app import outbound
from app.config import settings
from app.plugins.metadata import registry as metadata_registry

# Hard cap for any uploaded file. Image-heavy manga epubs are legitimately
# large, so this is set generously. What a request may send, and what nginx
# lets through, follow from it (app/body_limits.py).
MAX_UPLOAD_SIZE = 500 * 1024 * 1024  # 500 MB

# Server-side cover fetches only ever target hosts the metadata plugins
# declare (cover_hosts) — an allowlist, not a validation, because the
# URL is user-supplied and the request originates from the backend
# (SSRF surface). Derived from the registry so drop-in plugins extend
# it without touching this file.
COVER_URL_ALLOWED_HOSTS = frozenset(metadata_registry.cover_allowed_hosts())
MAX_COVER_DOWNLOAD_SIZE = 5 * 1024 * 1024  # 5 MB
COVER_DOWNLOAD_SECONDS = 60


def cover_url_allowed(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    # (Whether http will do is up to the way out: see download_cover.)
    return (
        parsed.scheme in ("http", "https")
        and parsed.hostname in COVER_URL_ALLOWED_HOSTS
    )


# Every stored cover is at most this wide, as JPEG at this quality —
# enough for a retina grid card, and a Calibre library's full-size
# covers otherwise run to tens of GB.
COVER_MAX_WIDTH = 800
COVER_JPEG_QUALITY = 85
# A small file can be a very large picture. This is some 5,800 by 8,600: no
# cover comes near it, and decoding one takes a few hundred MB.
MAX_IMAGE_PIXELS = 50_000_000
# What an image fetched from elsewhere may be. Pillow reads some forty
# formats more, which no website shows as a cover.
FETCHED_IMAGE_FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "AVIF")


def encode_cover(data: bytes, formats: tuple[str, ...] | None = None) -> bytes:
    """Arbitrary image bytes as the canonical cover JPEG: upright, RGB
    (transparency flattened onto white), at most COVER_MAX_WIDTH wide —
    never upscaled. Raises on anything Pillow can't decode, or that is not
    in one of ``formats``, or that has too many pixels."""
    import io

    from PIL import Image, ImageFile, ImageOps

    # A file cut a few bytes short (no end marker) still shows in every
    # browser; take it as they do rather than call the cover broken.
    ImageFile.LOAD_TRUNCATED_IMAGES = True

    with Image.open(io.BytesIO(data), formats=formats) as img:
        # (Known from the header: nothing is decoded yet.)
        if img.width * img.height > MAX_IMAGE_PIXELS:
            raise ValueError(f"Image too large: {img.width}x{img.height}")
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA", "PA") or (
            img.mode == "P" and "transparency" in img.info
        ):
            rgba = img.convert("RGBA")
            img = Image.new("RGB", rgba.size, "white")
            img.paste(rgba, mask=rgba.getchannel("A"))
        else:
            # CMYK, grayscale, palette: Pillow's own conversion is right.
            img = img.convert("RGB")
        if img.width > COVER_MAX_WIDTH:
            height = max(1, round(img.height * COVER_MAX_WIDTH / img.width))
            img = img.resize((COVER_MAX_WIDTH, height), Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, "JPEG", quality=COVER_JPEG_QUALITY)
        return out.getvalue()


# Fetched images are decoded here, two at a time: a page of a catalog asks
# for dozens at once, and each takes its memory while it is decoded.
_fetched_images = ThreadPoolExecutor(max_workers=2, thread_name_prefix="images")


async def encode_fetched_image(data: bytes) -> bytes:
    """An image from another website as a JPEG of our own making. Nothing
    of the file it came in is kept. Raises when it is no such image."""
    return await asyncio.get_running_loop().run_in_executor(
        _fetched_images, encode_cover, data, FETCHED_IMAGE_FORMATS
    )


# Beside each cover, a small one for the lists: a grid card is a few
# hundred device pixels wide, and a page of sixty full covers is some
# 11 MB against 2. WebP, which every browser the app runs in reads.
THUMBNAIL_WIDTH = 480
THUMBNAIL_QUALITY = 75


def cover_thumbnail_path(cover_path: str) -> str:
    """Where a cover's thumbnail is kept: `thumb/<cover's file name>.webp`
    beside it — served as `/covers/thumb/<id>.jpg.webp`."""
    path = Path(cover_path)
    return str(path.parent / "thumb" / f"{path.name}.webp")


def encode_cover_thumbnail(cover: bytes) -> bytes:
    import io

    from PIL import Image

    with Image.open(io.BytesIO(cover)) as img:
        img = img.convert("RGB")
        if img.width > THUMBNAIL_WIDTH:
            height = max(1, round(img.height * THUMBNAIL_WIDTH / img.width))
            img = img.resize((THUMBNAIL_WIDTH, height), Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, "WEBP", quality=THUMBNAIL_QUALITY, method=4)
        return out.getvalue()


def write_cover_thumbnail(cover_path: str) -> bool:
    """Make (or remake) the thumbnail of the cover at this path. Best
    effort: a cover without one is shown full-size where the small one
    is asked for. Via a temp file, so a reader never gets half of one."""
    dest = cover_thumbnail_path(cover_path)
    tmp = f"{dest}.tmp-{uuid.uuid4().hex[:8]}"
    try:
        with open(cover_path, "rb") as f:
            encoded = encode_cover_thumbnail(f.read())
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(tmp, "wb") as f:
            f.write(encoded)
        os.replace(tmp, dest)
        return True
    except Exception:
        delete_file(tmp)
        return False


def make_missing_thumbnails(
    covers_dir: str, on_progress: Callable[[int, int], None] | None = None
) -> tuple[int, int, int]:
    """Give every cover in `covers_dir` a thumbnail it lacks, or one older
    than itself: (covers seen, thumbnails made, failed).

    A cover written now gets its thumbnail as it is written; this is for
    the ones stored before thumbnails existed. A cover whose thumbnail is
    current costs two stats, so a second run does nothing and an
    interrupted one resumes. `on_progress(seen, made)` is called every
    thousand covers."""
    seen = made = failed = 0
    if not os.path.isdir(covers_dir):
        return seen, made, failed
    for entry in os.scandir(covers_dir):
        if not entry.is_file() or not is_cover_file(entry.name):
            continue
        seen += 1
        thumbnail = cover_thumbnail_path(entry.path)
        try:
            fresh = os.stat(thumbnail).st_mtime_ns >= entry.stat().st_mtime_ns
        except OSError:
            fresh = False
        if not fresh:
            if write_cover_thumbnail(entry.path):
                made += 1
            else:
                failed += 1
        if on_progress and seen % 1000 == 0:
            on_progress(seen, made)
    return seen, made, failed


def is_cover_file(path: str) -> bool:
    """A cover in its place (`<id>.jpg`), not one on its way there (the
    temp files a replacement is written to first)."""
    return path.endswith(".jpg")


def place_cover(tmp_path: str, dest_path: str) -> None:
    """Put a cover written to a temp file in its place, its thumbnail
    remade with it."""
    os.replace(tmp_path, dest_path)
    write_cover_thumbnail(dest_path)


def save_cover_bytes(
    data: bytes, dest_path: str, formats: tuple[str, ...] | None = None
) -> bool:
    """Decode-and-re-encode arbitrary image bytes into the canonical
    JPEG cover. The decode is the validation — non-image payloads
    return False and leave no file behind."""
    try:
        encoded = encode_cover(data, formats)
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        with open(dest_path, "wb") as f:
            f.write(encoded)
        if is_cover_file(dest_path):
            write_cover_thumbnail(dest_path)
        return True
    except Exception:
        delete_file(dest_path)
        return False


async def download_cover(url: str, dest_path: str, allowed: outbound.Allowlist) -> bool:
    """Fetch a cover image from an allowlisted metadata host. Best-effort:
    a failure returns False and leaves no file behind; only a host the
    server may not connect to raises ``outbound.Blocked``. The bytes are
    re-encoded through Pillow — sources serve mixed formats (webp/png)
    while cover_path is served as JPEG, and a decode doubles as proof the
    payload really is an image.

    The sources' hosts are asked for in the address given, not in where it
    redirects: a source may keep its images on another host. Each hop is
    over https to a public address, or to what the admins allow."""
    if not cover_url_allowed(url):
        return False
    try:
        async with outbound.client(
            allowed=allowed,
            max_bytes=MAX_COVER_DOWNLOAD_SIZE,
            seconds=COVER_DOWNLOAD_SECONDS,
            https_only=True,
            timeout=20,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; BeePub/1.0)"},
        ) as client:
            async with client.stream("GET", url) as resp:
                if resp.status_code != 200:
                    return False
                content_type = resp.headers.get("content-type", "")
                if not content_type.startswith("image/"):
                    return False
                data = await resp.aread()
        return await asyncio.get_running_loop().run_in_executor(
            _fetched_images, save_cover_bytes, data, dest_path, FETCHED_IMAGE_FORMATS
        )
    except outbound.Blocked:
        raise
    except Exception:
        delete_file(dest_path)
        return False


def get_book_path(book_id: uuid.UUID, filename: str) -> str:
    ext = Path(filename).suffix
    return str(Path(settings.books_dir) / f"{book_id}{ext}")


def get_kept_epub_path(book_id: uuid.UUID) -> str:
    """An EPUB upload as it was, kept when the book's file is rewritten."""
    return str(Path(settings.books_dir) / f"{book_id}.original.epub")


def get_page_epub_path(book_id: uuid.UUID) -> str:
    """The EPUB made of a PDF's pages (services/pdf_pages)."""
    return str(Path(settings.books_dir) / f"{book_id}.pages.epub")


def get_reading_pdf_path(book_id: uuid.UUID) -> str:
    """A PDF as the reader fetches it (services/pdf_reading)."""
    return str(Path(settings.books_dir) / f"{book_id}.reading.pdf")


def get_cover_path(book_id: uuid.UUID) -> str:
    return str(Path(settings.covers_dir) / f"{book_id}.jpg")


def get_illustration_path(illustration_id: uuid.UUID) -> str:
    return str(Path(settings.illustrations_dir) / f"{illustration_id}.png")


async def save_upload_file(upload_file: UploadFile, dest_path: str) -> int:
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    size = 0
    try:
        with open(dest_path, "wb") as f:
            while chunk := await upload_file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_SIZE:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail=(
                            f"File exceeds maximum upload size of "
                            f"{MAX_UPLOAD_SIZE // (1024 * 1024)} MB"
                        ),
                    )
                f.write(chunk)
    except HTTPException:
        # Don't leave a half-written file on disk if the upload was rejected.
        try:
            os.remove(dest_path)
        except FileNotFoundError:
            pass
        raise
    return size


def delete_file(path: str | None) -> None:
    """Remove a file, if it is there — and, with a cover, its thumbnail."""
    if not path:
        return
    for target in [path, cover_thumbnail_path(path)] if is_cover_file(path) else [path]:
        try:
            os.remove(target)
        except FileNotFoundError:
            pass
