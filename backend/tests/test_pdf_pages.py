"""The page EPUB made from a PDF, read back with the tools that read
every other book."""

import json
import zipfile

import pytest
from lxml import etree, html
from PIL import Image

from app.services import pdf_pages
from app.services.epub_pages import read_page_manifest
from app.services.epub_parser import extract_cover, parse_epub_metadata
from app.services.epub_text import extract_book_text
from app.services.pdf_pages import (
    PdfError,
    _Line,
    make_page_epub,
    paragraphs,
    split_authors,
)
from tests.factories.pdf import PdfOutline, PdfPage, build_pdf

PROSE = [
    "The lamp was lit at dusk and",
    "burned until the boats were in.",
    "    Nobody asked who had lit it,",
    "for everybody knew.",
]


def _make(tmp_path, pdf: bytes, hint: str = "harbour-lamps") -> str:
    source, out = tmp_path / "book.pdf", tmp_path / "book.pages.epub"
    source.write_bytes(pdf)
    make_page_epub(str(source), str(out), hint)
    return str(out)


def _read(path: str, name: str) -> bytes:
    with zipfile.ZipFile(path) as epub:
        return epub.read(f"OEBPS/{name}")


def _paragraphs(path: str, page: int) -> list[str]:
    body = html.fromstring(_read(path, f"p{page:04d}.xhtml"))
    return [p.text_content() for p in body.iter("p")]


def _refusal(tmp_path, pdf: bytes) -> str:
    with pytest.raises(PdfError) as refused:
        _make(tmp_path, pdf)
    assert [p.name for p in tmp_path.iterdir()] == ["book.pdf"]
    return str(refused.value)


def test_pages_text_and_metadata(tmp_path):
    pdf = build_pdf(
        [PdfPage(PROSE), PdfPage(["ISBN 978-0-306-40615-7", "", "Second page."])],
        title="Harbour Lamps",
        author="Ada Fenwick; Tomas Reyl",
        language="en-GB",
    )
    out = _make(tmp_path, pdf)

    metadata = parse_epub_metadata(out)
    assert metadata["epub_title"] == "Harbour Lamps"
    assert metadata["epub_authors"] == ["Ada Fenwick", "Tomas Reyl"]
    assert metadata["epub_language"] == "en-GB"
    assert metadata["epub_isbn"] == "9780306406157"

    assert _paragraphs(out, 1) == [
        "The lamp was lit at dusk and burned until the boats were in.",
        "Nobody asked who had lit it, for everybody knew.",
    ]
    extracted = extract_book_text(out)
    assert [chunk.spine_index for chunk in extracted.chunks] == [0, 1]
    assert not extracted.pictures.is_image_book

    manifest = read_page_manifest(out)
    assert (manifest.layout, manifest.direction) == ("pre-paginated", "default")
    assert [(p.width, p.height) for p in manifest.pages] == [(420, 595)] * 2

    cover = tmp_path / "cover.jpg"
    assert extract_cover(out, str(cover))
    with Image.open(cover) as image:
        assert image.size == (800, 1133)


def test_the_package_names_the_pdf_it_does_not_hold(tmp_path):
    out = _make(tmp_path, build_pdf())
    opf = etree.fromstring(_read(out, "content.opf"))
    items = opf.findall(".//{*}item[@media-type='application/pdf']")
    assert [item.get("href") for item in items] == ["book.pdf"]
    with zipfile.ZipFile(out) as epub:
        assert "OEBPS/book.pdf" not in epub.namelist()
        assert epub.namelist()[0] == "mimetype"


def test_sizes_are_those_the_page_is_shown_at(tmp_path):
    pages = [
        PdfPage(size=(420, 595)),
        PdfPage(size=(420, 595), rotate=90),
        PdfPage(size=(420, 595), crop=(10, 20, 310.5, 420.25)),
    ]
    out = _make(tmp_path, build_pdf(pages))
    assert json.loads(_read(out, "pages.json")) == {
        "pages": [[420, 595], [595, 420], [300.5, 400.25]]
    }


def test_chinese_lines_join_without_a_space(tmp_path):
    lines = ["燈塔的光每晚都會亮起，從來沒有", "人問是誰點的。"]
    out = _make(tmp_path, build_pdf([PdfPage(lines)], title="港口的燈"))
    assert _paragraphs(out, 1) == ["".join(lines)]
    metadata = parse_epub_metadata(out)
    assert metadata["epub_title"] == "港口的燈"
    assert metadata["epub_language"] == "zh-TW"


def test_a_word_broken_at_the_end_of_a_line_is_put_together(tmp_path):
    out = _make(
        tmp_path, build_pdf([PdfPage(["The keeper of the light-", "house slept."])])
    )
    assert _paragraphs(out, 1) == ["The keeper of the lighthouse slept."]


def test_paragraphs_of_vertical_text():
    """Columns from the right, each from its top down."""

    def column(number: int, text: str, top: float = 500) -> _Line:
        left = 300 - number * 20
        return _Line(text, left, left + 12, top - 12 * len(text), top)

    assert paragraphs(
        [
            column(0, "燈塔的光每晚都會亮起，從來沒有"),
            column(1, "人問是誰點的，也沒有人說要熄。"),
            column(2, "守燈人說，船還沒有回來。", top=476),
            column(3, "燈就不能熄。"),
        ]
    ) == [
        "燈塔的光每晚都會亮起，從來沒有人問是誰點的，也沒有人說要熄。",
        "守燈人說，船還沒有回來。燈就不能熄。",
    ]


@pytest.mark.parametrize(
    ("field", "names"),
    [
        ("Fenwick, Ada & Reyl, Tomas", ["Fenwick, Ada", "Reyl, Tomas"]),
        ("岬野千尋、林遠", ["岬野千尋", "林遠"]),
        ("Ada Fenwick(Author)", ["Ada Fenwick"]),
        ("Administrator", []),
        ("0004711", []),
        ("", []),
    ],
)
def test_authors(field, names):
    assert split_authors(field) == names


def test_the_outline_is_the_table_of_contents(tmp_path):
    outline = [
        PdfOutline(
            "Part One", None, [PdfOutline("The Lamp", 1), PdfOutline("港口", 2)]
        ),
        PdfOutline("Leads nowhere"),
        PdfOutline("Notes & Queries", 3),
    ]
    pages = [PdfPage([f"Text of page {n}."]) for n in range(1, 6)]
    out = _make(tmp_path, build_pdf(pages, outline=outline))

    nav = etree.fromstring(_read(out, "nav.xhtml"))

    def entries(ol):
        found = []
        for li in ol.findall("{*}li"):
            link, below = li.find("{*}a"), li.find("{*}ol")
            under = entries(below) if below is not None else []
            found.append((link.text, link.get("href"), under))
        return found

    # (A part with no page of its own opens at its first chapter.)
    assert entries(nav.find(".//{*}ol")) == [
        (
            "Part One",
            "p0002.xhtml",
            [("The Lamp", "p0002.xhtml", []), ("港口", "p0003.xhtml", [])],
        ),
        ("Notes & Queries", "p0004.xhtml", []),
    ]
    # Each page is titled after what it is in, for the tools that go by it.
    titles = [
        html.fromstring(_read(out, f"p{n:04d}.xhtml")).findtext(".//title")
        for n in range(1, 6)
    ]
    assert [title or "" for title in titles] == [
        "",
        "Part One",
        "港口",
        "Notes & Queries",
        "Notes & Queries",
    ]


def test_read_from_right_to_left(tmp_path):
    out = _make(tmp_path, build_pdf(right_to_left=True))
    assert read_page_manifest(out).direction == "rtl"


def test_a_scan_is_an_image_book(tmp_path):
    pages = [PdfPage(content=b"0.8 g 0 0 420 595 re f")] * 6
    out = _make(tmp_path, build_pdf(pages))
    assert extract_book_text(out).pictures.is_image_book
    assert parse_epub_metadata(out)["epub_title"] == "harbour-lamps"


def test_text_in_unknown_characters_is_no_text(tmp_path):
    out = _make(tmp_path, build_pdf([PdfPage(PROSE, mapped=False)]))
    assert _paragraphs(out, 1) == []


@pytest.mark.parametrize(
    "title",
    [
        "",
        "  ",
        "untitled",
        "Untitled-1",
        "Microsoft Word - lamps final",
        "lamps_v3.indd",
        r"C:\Users\ada\lamps",
        "/home/ada/lamps",
        "¸Û¥ú¤§¿O",
    ],
)
def test_a_title_left_by_a_program_is_not_the_title(tmp_path, title):
    out = _make(tmp_path, build_pdf(title=title))
    assert parse_epub_metadata(out)["epub_title"] == "harbour-lamps"


@pytest.mark.parametrize(
    "title", ["C#/F# in Practice", "Où est l’été ?", "1984", "Война", "Who Was That?"]
)
def test_an_ordinary_title_is_kept(tmp_path, title):
    out = _make(tmp_path, build_pdf(title=title))
    assert parse_epub_metadata(out)["epub_title"] == title


def test_only_a_number_that_says_it_is_an_isbn_is_one(tmp_path):
    lines = ["Order no. 9780306406157", "ISBN 978-0-306-40615-8 (misprint)"]
    out = _make(tmp_path, build_pdf([PdfPage(lines)]))
    assert parse_epub_metadata(out)["epub_isbn"] is None


def test_a_password_is_refused_and_restrictions_are_not(tmp_path):
    assert "password" in _refusal(tmp_path, build_pdf(password="dusk"))
    out = _make(tmp_path, build_pdf([PdfPage(PROSE)], title="Lamps", password=""))
    assert parse_epub_metadata(out)["epub_title"] == "Lamps"
    assert len(_paragraphs(out, 1)) == 2


@pytest.mark.parametrize(
    "data",
    [b"", b"not a PDF at all", build_pdf()[:300], build_pdf([])],
    ids=["empty", "text", "cut short", "no pages"],
)
def test_what_is_not_a_pdf_is_refused(tmp_path, data):
    assert _refusal(tmp_path, data) == "The file is not a PDF, or it is damaged"


def test_too_many_pages_are_refused(tmp_path, monkeypatch):
    # (In this process: the limit is the other one's as well.)
    monkeypatch.setattr(pdf_pages, "MAX_PAGES", 2)
    source = tmp_path / "book.pdf"
    source.write_bytes(build_pdf([PdfPage()] * 3))
    with pytest.raises(PdfError, match="pages"):
        pdf_pages.convert(str(source), str(tmp_path / "out.epub"), "")


def test_a_process_that_dies_is_a_refusal(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf_pages.sys, "executable", "/bin/false")
    assert "damaged" in _refusal(tmp_path, build_pdf())


def test_it_is_not_given_our_secrets(tmp_path, monkeypatch):
    fake = tmp_path / "python"
    seen = tmp_path / "seen"
    fake.write_text(f"#!/bin/sh\nenv > {seen}\nexit 11\n")
    fake.chmod(0o755)
    monkeypatch.setattr(pdf_pages.sys, "executable", str(fake))
    monkeypatch.setenv("SECRET_KEY", "a secret of the server")
    with pytest.raises(PdfError):
        _make(tmp_path, build_pdf())
    assert "a secret" not in seen.read_text()
