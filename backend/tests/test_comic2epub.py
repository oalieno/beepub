"""CBZ, CBR, CB7 → pre-paginated EPUB: pages in natural order, ComicInfo
into the OPF, first page as cover, and a page manifest the pager can read."""

import io
import random
import tracemalloc
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from app.services.archive_limits import ArchiveTooLargeError
from app.services.comic2epub import convert_comic_to_epub, read_comic_info
from app.services.comic_archive import ComicError
from app.services.epub_pages import read_page_manifest
from app.services.epub_parser import extract_cover, parse_epub_metadata
from app.services.epub_text import extract_full_text
from tests.factories.archives import PACKERS, pack_rar5
from tests.factories.comic import (
    LANDSCAPE,
    PORTRAIT,
    build_cbz,
    comic_files,
    comic_info_xml,
)


def _convert(data: bytes, tmp_path: Path, hint="violin platform") -> Path:
    src = tmp_path / "book.cbz"
    src.write_bytes(data)
    out = tmp_path / "book.epub"
    convert_comic_to_epub(str(src), str(out), hint)
    return out


def _title(epub: Path) -> str:
    return parse_epub_metadata(str(epub))["epub_title"]


@pytest.mark.parametrize("kind", PACKERS)
def test_manga_becomes_a_right_to_left_fixed_layout_epub(tmp_path, kind):
    info = comic_info_xml(
        title="月台小提琴手 第1話",
        series="月台小提琴手",
        number="1",
        writer="周霜, 小野寺",
        publisher="夜行社",
        summary="末班車之後，月台上還有琴聲。",
        year="2024",
        language="zh",
        genre="Drama, Slice of Life",
        manga="YesAndRightToLeft",
    )
    pages = [PORTRAIT, PORTRAIT, LANDSCAPE, PORTRAIT]
    out = _convert(PACKERS[kind](comic_files(pages, comic_info=info)), tmp_path)

    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
        assert names[0] == "mimetype"
        assert zf.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        assert zf.read("mimetype") == b"application/epub+zip"
        opf = zf.read("OEBPS/content.opf").decode()
        page3 = zf.read("OEBPS/page0003.xhtml").decode()
        # Page images are stored, not deflated twice.
        assert zf.getinfo("OEBPS/images/0001.jpg").compress_type == zipfile.ZIP_STORED
    assert sum(n.startswith("OEBPS/page") for n in names) == 4
    assert '<meta property="rendition:layout">pre-paginated</meta>' in opf
    assert '<spine page-progression-direction="rtl">' in opf
    assert 'properties="cover-image"' in opf
    assert '<meta name="calibre:series" content="月台小提琴手"/>' in opf
    assert '<meta name="calibre:series_index" content="1"/>' in opf
    assert "<dc:subject>Slice of Life</dc:subject>" in opf
    # The wide page carries its true size.
    assert '<meta name="viewport" content="width=1600, height=1200"/>' in page3
    assert 'src="images/0003.jpg"' in page3

    metadata = parse_epub_metadata(str(out))
    assert metadata["epub_title"] == "月台小提琴手 第1話"
    assert metadata["epub_authors"] == ["周霜", "小野寺"]
    assert metadata["epub_publisher"] == "夜行社"
    assert metadata["epub_series"] == "月台小提琴手"
    assert metadata["epub_series_index"] == 1.0
    assert metadata["epub_language"] == "zh"
    assert metadata["epub_published_date"] == "2024"
    assert metadata["epub_tags"] == ["Drama", "Slice of Life"]
    assert extract_cover(str(out), str(tmp_path / "cover.jpg"))
    # No text for the pipeline: an image book by construction.
    assert extract_full_text(str(out)) == []

    manifest = read_page_manifest(str(out))
    assert manifest.layout == "pre-paginated"
    assert manifest.direction == "rtl"
    assert [p.image for p in manifest.pages] == [
        f"OEBPS/images/{i:04d}.jpg" for i in range(1, 5)
    ]
    assert [(p.width, p.height) for p in manifest.pages] == pages
    assert all(p.linear and p.spread is None for p in manifest.pages)


@pytest.mark.parametrize("kind", PACKERS)
def test_pages_sort_naturally_and_junk_entries_are_skipped(tmp_path, kind):
    names = ["10.jpg", "2.jpg", "1.jpg", "vol1/3.jpeg", "vol1/11.jpg"]
    files = comic_files(
        [PORTRAIT] * 5,
        names=names,
        extra={
            "__MACOSX/._1.jpg": b"resource fork",
            ".hidden.jpg": b"not a page",
            "notes.txt": b"ignored",
            "broken.jpg": b"not really an image",
        },
    )
    out = _convert(PACKERS[kind](files), tmp_path)
    manifest = read_page_manifest(str(out))
    with zipfile.ZipFile(out) as zf:
        opf = zf.read("OEBPS/content.opf").decode()
        images = {n for n in zf.namelist() if n.startswith("OEBPS/images/")}
        # broken.jpg (unreadable) is dropped.
        assert [zf.read(page.image) for page in manifest.pages] == [
            files[name]
            for name in ("1.jpg", "2.jpg", "10.jpg", "vol1/3.jpeg", "vol1/11.jpg")
        ]
        assert extract_cover(str(out), str(tmp_path / "cover.jpg"))
    assert images == {f"OEBPS/images/{i:04d}.jpg" for i in range(1, 6)}
    assert "<dc:language>und</dc:language>" in opf
    assert "page-progression-direction" not in opf
    assert manifest.direction == "default"


def test_a_comic_that_names_itself_keeps_its_name(tmp_path):
    for fields, title in [
        ({"title": "霧港夜航", "series": "夜航", "number": "2"}, "霧港夜航"),
        ({"series": "夜航", "number": "2"}, "夜航 2"),
        ({"series": "夜航"}, "夜航"),
        ({"writer": "周霜"}, "violin platform"),
    ]:
        info = comic_info_xml(**fields)
        assert _title(_convert(build_cbz(1, comic_info=info), tmp_path)) == title


def test_an_untitled_comic_is_named_by_the_hint(tmp_path):
    data = build_cbz(1)
    for hint, title in [
        ("月台小提琴手 第1話", "月台小提琴手 第1話"),
        ("  Fog & Harbour <1>  ", "Fog & Harbour <1>"),
        ("", "Untitled"),
    ]:
        assert _title(_convert(data, tmp_path, hint)) == title


@pytest.mark.parametrize("kind", PACKERS)
def test_the_pages_are_not_all_in_memory_at_once(tmp_path, kind):
    noise = random.Random(1)
    files = {}
    for i in range(12):
        page = io.BytesIO()
        Image.frombytes("RGB", (600, 600), noise.randbytes(3 * 600 * 600)).save(
            page, "PNG", compress_level=0
        )
        files[f"{i}.png"] = page.getvalue()
    data = PACKERS[kind](files)
    total = sum(map(len, files.values()))
    tracemalloc.start()
    try:
        _convert(data, tmp_path)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert total > 12_000_000
    assert peak < total / 2


def test_series_and_number_name_an_untitled_issue():
    info = read_comic_info(
        comic_info_xml(series="霧港夜航", number="2.5", manga="Yes", year="abcd")
    )
    assert info.series == "霧港夜航"
    assert info.number == 2.5
    assert info.rtl is False
    assert info.published is None
    assert read_comic_info(b"<not xml").title is None


def test_bad_archives_are_rejected_and_leave_no_output(tmp_path):
    text = {"readme.txt": b"hi"}
    whole = pack_rar5(comic_files(3))
    for data, error in [
        (b"not an archive at all", ComicError),
        (build_cbz(0), ComicError),
        *((pack(text), ComicError) for pack in PACKERS.values()),
        (whole[:-9], ComicError),  # all pages but the end
        (pack_rar5({"1.jpg": b""}, declared={"1.jpg": 2**40}), ArchiveTooLargeError),
    ]:
        with pytest.raises(error):
            _convert(data, tmp_path)
        assert not (tmp_path / "book.epub").exists()
