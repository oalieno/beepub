"""Tests for app.services.storage — path generation, file save/delete."""

import asyncio
import threading
import time
import uuid
from unittest.mock import AsyncMock, mock_open, patch

import pytest
from fastapi import HTTPException

from app.services import storage
from app.services.storage import (
    COVER_MAX_WIDTH,
    MAX_UPLOAD_SIZE,
    delete_file,
    encode_cover,
    encode_fetched_image,
    get_book_path,
    get_cover_path,
    get_illustration_path,
    save_cover_bytes,
    save_upload_file,
)

# ---------------------------------------------------------------------------
# get_book_path
# ---------------------------------------------------------------------------


class TestGetBookPath:
    def test_epub_extension(self):
        book_id = uuid.UUID("12345678-1234-5678-1234-567812345678")
        result = get_book_path(book_id, "my-book.epub")
        assert result.endswith(f"/{book_id}.epub")

    def test_pdf_extension(self):
        book_id = uuid.UUID("12345678-1234-5678-1234-567812345678")
        result = get_book_path(book_id, "document.pdf")
        assert result.endswith(f"/{book_id}.pdf")

    def test_preserves_extension_only(self):
        """Original filename is discarded; only extension is kept."""
        book_id = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
        result = get_book_path(book_id, "Some Long Title (2024).epub")
        assert "Some Long Title" not in result
        assert str(book_id) in result

    def test_no_extension(self):
        book_id = uuid.UUID("12345678-1234-5678-1234-567812345678")
        result = get_book_path(book_id, "noext")
        assert result.endswith(str(book_id))

    def test_uses_books_dir_from_settings(self):
        book_id = uuid.UUID("12345678-1234-5678-1234-567812345678")
        with patch("app.services.storage.settings") as mock_settings:
            mock_settings.books_dir = "/custom/books"
            result = get_book_path(book_id, "file.epub")
        assert result.startswith("/custom/books/")


# ---------------------------------------------------------------------------
# get_cover_path
# ---------------------------------------------------------------------------


class TestGetCoverPath:
    def test_returns_jpg_with_book_id(self):
        book_id = uuid.UUID("12345678-1234-5678-1234-567812345678")
        result = get_cover_path(book_id)
        assert result.endswith(f"/{book_id}.jpg")

    def test_uses_covers_dir_from_settings(self):
        book_id = uuid.UUID("12345678-1234-5678-1234-567812345678")
        with patch("app.services.storage.settings") as mock_settings:
            mock_settings.covers_dir = "/custom/covers"
            result = get_cover_path(book_id)
        assert result.startswith("/custom/covers/")


# ---------------------------------------------------------------------------
# get_illustration_path
# ---------------------------------------------------------------------------


class TestGetIllustrationPath:
    def test_returns_png_with_illustration_id(self):
        illus_id = uuid.UUID("abcdefab-cdef-abcd-efab-cdefabcdefab")
        result = get_illustration_path(illus_id)
        assert result.endswith(f"/{illus_id}.png")

    def test_uses_illustrations_dir_from_settings(self):
        illus_id = uuid.UUID("abcdefab-cdef-abcd-efab-cdefabcdefab")
        with patch("app.services.storage.settings") as mock_settings:
            mock_settings.illustrations_dir = "/custom/illustrations"
            result = get_illustration_path(illus_id)
        assert result.startswith("/custom/illustrations/")


# ---------------------------------------------------------------------------
# save_upload_file
# ---------------------------------------------------------------------------


class TestSaveUploadFile:
    @pytest.mark.asyncio
    async def test_writes_content_and_returns_size(self):
        content = b"hello world epub content"
        upload = AsyncMock(spec=["read"])
        upload.read = AsyncMock(side_effect=[content, b""])

        m = mock_open()
        with (
            patch("app.services.storage.os.makedirs") as mock_makedirs,
            patch("builtins.open", m),
        ):
            size = await save_upload_file(upload, "/data/books/test.epub")

        mock_makedirs.assert_called_once_with("/data/books", exist_ok=True)
        m.assert_called_once_with("/data/books/test.epub", "wb")
        m().write.assert_called_once_with(content)
        assert size == len(content)

    @pytest.mark.asyncio
    async def test_handles_multiple_chunks(self):
        chunk1 = b"a" * 1024
        chunk2 = b"b" * 512
        upload = AsyncMock(spec=["read"])
        upload.read = AsyncMock(side_effect=[chunk1, chunk2, b""])

        m = mock_open()
        with (
            patch("app.services.storage.os.makedirs"),
            patch("builtins.open", m),
        ):
            size = await save_upload_file(upload, "/data/books/test.epub")

        assert size == 1024 + 512
        assert m().write.call_count == 2

    @pytest.mark.asyncio
    async def test_creates_missing_parent_directories(self):
        upload = AsyncMock(spec=["read"])
        upload.read = AsyncMock(side_effect=[b""])

        m = mock_open()
        with (
            patch("app.services.storage.os.makedirs") as mock_makedirs,
            patch("builtins.open", m),
        ):
            await save_upload_file(upload, "/data/deep/nested/dir/file.epub")

        mock_makedirs.assert_called_once_with("/data/deep/nested/dir", exist_ok=True)

    @pytest.mark.asyncio
    async def test_rejects_file_exceeding_max_upload_size(self):
        # First chunk is exactly MAX_UPLOAD_SIZE; the second chunk pushes us over.
        chunk1 = b"x" * MAX_UPLOAD_SIZE
        chunk2 = b"x"
        upload = AsyncMock(spec=["read"])
        upload.read = AsyncMock(side_effect=[chunk1, chunk2, b""])

        m = mock_open()
        with (
            patch("app.services.storage.os.makedirs"),
            patch("builtins.open", m),
            patch("app.services.storage.os.remove") as mock_remove,
        ):
            with pytest.raises(HTTPException) as exc_info:
                await save_upload_file(upload, "/data/books/huge.epub")

        assert exc_info.value.status_code == 413
        # Partial file must be cleaned up.
        mock_remove.assert_called_once_with("/data/books/huge.epub")

    @pytest.mark.asyncio
    async def test_empty_file_returns_zero(self):
        upload = AsyncMock(spec=["read"])
        upload.read = AsyncMock(side_effect=[b""])

        m = mock_open()
        with (
            patch("app.services.storage.os.makedirs"),
            patch("builtins.open", m),
        ):
            size = await save_upload_file(upload, "/data/books/empty.epub")

        assert size == 0


# ---------------------------------------------------------------------------
# delete_file
# ---------------------------------------------------------------------------


class TestDeleteFile:
    def test_removes_file(self):
        with patch("app.services.storage.os.remove") as mock_remove:
            delete_file("/data/books/test.epub")

        mock_remove.assert_called_once_with("/data/books/test.epub")

    def test_ignores_file_not_found(self):
        with patch("app.services.storage.os.remove", side_effect=FileNotFoundError):
            # Should not raise
            delete_file("/data/books/nonexistent.epub")

    def test_propagates_other_os_errors(self):
        with patch(
            "app.services.storage.os.remove", side_effect=PermissionError("denied")
        ):
            with pytest.raises(PermissionError):
                delete_file("/data/books/locked.epub")


# ---------------------------------------------------------------------------
# save_cover_bytes
# ---------------------------------------------------------------------------


class TestSaveCoverBytes:
    @staticmethod
    def _png_bytes() -> bytes:
        import io

        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (4, 6), "red").save(buf, "PNG")
        return buf.getvalue()

    def test_reencodes_any_image_to_jpeg(self, tmp_path):
        from PIL import Image

        dest = tmp_path / "cover.jpg"
        assert save_cover_bytes(self._png_bytes(), str(dest)) is True
        with Image.open(dest) as img:
            assert img.format == "JPEG"

    def test_garbage_returns_false_and_leaves_no_file(self, tmp_path):
        dest = tmp_path / "cover.jpg"
        assert save_cover_bytes(b"definitely not an image", str(dest)) is False
        assert not dest.exists()


# ---------------------------------------------------------------------------
# encode_cover
# ---------------------------------------------------------------------------


def _image_bytes(mode: str, size: tuple[int, int], color, fmt: str) -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, fmt)
    return buf.getvalue()


def _decode(data: bytes):
    import io

    from PIL import Image

    img = Image.open(io.BytesIO(data))
    img.load()
    return img


class TestEncodeCover:
    def test_wide_image_is_cut_to_max_width_keeping_aspect(self):
        img = _decode(encode_cover(_image_bytes("RGB", (2000, 3000), "red", "JPEG")))
        assert img.format == "JPEG"
        assert img.size == (COVER_MAX_WIDTH, 1200)

    def test_small_image_is_not_upscaled(self):
        img = _decode(encode_cover(_image_bytes("RGB", (300, 450), "red", "PNG")))
        assert img.size == (300, 450)

    def test_transparent_png_flattens_onto_white(self):
        data = _image_bytes("RGBA", (1600, 2400), (0, 0, 0, 0), "PNG")
        img = _decode(encode_cover(data))
        assert img.mode == "RGB"
        assert img.size == (COVER_MAX_WIDTH, 1200)
        assert all(c > 245 for c in img.getpixel((400, 600)))

    def test_cmyk_becomes_rgb(self):
        data = _image_bytes("CMYK", (1000, 1500), (0, 0, 0, 0), "JPEG")
        img = _decode(encode_cover(data))
        assert img.mode == "RGB"
        assert img.width == COVER_MAX_WIDTH

    def test_garbage_raises(self):
        # (Pillow's "cannot identify image file".)
        with pytest.raises(OSError):
            encode_cover(b"not an image")


def test_encode_cover_takes_a_jpeg_cut_short():
    """A JPEG missing its last bytes (no end marker) is still a cover."""
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1000, 1500), "teal").save(buf, "JPEG")
    out = encode_cover(buf.getvalue()[:-20])
    with Image.open(io.BytesIO(out)) as img:
        assert img.size == (800, 1200)


def test_encode_cover_refuses_a_picture_of_too_many_pixels(monkeypatch):
    """A small file can be a very large picture."""
    data = _image_bytes("L", (1000, 1500), 0, "PNG")
    monkeypatch.setattr(storage, "MAX_IMAGE_PIXELS", 1000 * 1500 - 1)
    with pytest.raises(ValueError, match="too large"):
        encode_cover(data)


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP", "GIF", "AVIF"])
async def test_a_fetched_image_becomes_a_jpeg(fmt):
    data = _image_bytes("RGB", (40, 60), "teal", fmt) + b"<script>1</script>"
    out = await encode_fetched_image(data)
    assert _decode(out).format == "JPEG"
    assert b"<script>" not in out


async def test_a_fetched_image_is_of_a_kind_the_web_shows():
    with pytest.raises(OSError):
        await encode_fetched_image(_image_bytes("RGB", (4, 6), "teal", "TIFF"))


async def test_fetched_images_are_decoded_two_at_a_time(monkeypatch):
    lock = threading.Lock()
    now = most = 0

    def slowly(_data, _formats):
        nonlocal now, most
        with lock:
            now += 1
            most = max(most, now)
        time.sleep(0.05)
        with lock:
            now -= 1
        return b""

    monkeypatch.setattr(storage, "encode_cover", slowly)
    await asyncio.gather(*(encode_fetched_image(b"") for _ in range(6)))
    assert most == 2
