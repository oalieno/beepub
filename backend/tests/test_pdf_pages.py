"""The page EPUB made from a PDF, read back with the tools that read
every other book."""

import json
import re
import zipfile
from dataclasses import dataclass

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
    body = html.fromstring(_read(path, f"v3/page-{page:04d}.xhtml"))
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
        boxes = [
            (left, 595 - top + 12 * i, left + 12, 595 - top + 12 * (i + 1))
            for i in range(len(text))
        ]
        return _Line(text, left, left + 12, top - 12 * len(text), top, boxes)

    found = paragraphs(
        [
            column(0, "燈塔的光每晚都會亮起，從來沒有"),
            column(1, "人問是誰點的，也沒有人說要熄。"),
            column(2, "守燈人說，船還沒有回來。", top=476),
            column(3, "燈就不能熄。"),
        ]
    )
    assert [p.text for p in found] == [
        "燈塔的光每晚都會亮起，從來沒有人問是誰點的，也沒有人說要熄。",
        "守燈人說，船還沒有回來。燈就不能熄。",
    ]
    assert found[1].at == (
        f"0 2600 1190 120 1440 d{' 120' * 12};12 2400 950 120 720 d{' 120' * 6}"
    )


@dataclass
class Placed:
    """A line of a paragraph, as ``data-at`` has it."""

    text: str
    box: tuple[int, ...]
    direction: str
    advances: list[int]


def _placed(path: str, page: int = 1) -> list[Placed]:
    found = []
    for p in html.fromstring(_read(path, f"v3/page-{page:04d}.xhtml")).iter("p"):
        units = p.text_content().encode("utf-16-le")
        lines = [line.split(" ") for line in p.get("data-at").split(";")]
        starts = [int(line[0]) for line in lines] + [len(units) // 2]
        assert starts[0] == 0
        for line, start, end in zip(lines, starts, starts[1:], strict=False):
            advances = [int(a) for a in line[6:]]
            assert len(advances) == end - start
            text = units[start * 2 : end * 2].decode("utf-16-le")
            found.append(Placed(text, tuple(map(int, line[1:5])), line[5], advances))
    return found


def _near(*box: int):
    """(How high and deep the letters go is up to the font PDFium takes in
    place of the one that is not in the file.)"""
    return pytest.approx(box, abs=6)


# The first line of the test PDFs starts 48 points from the left, on a
# baseline 60 from the top, and is of letters 12 wide. In tenths of a point:
LEFT, TOP, EM = 480, 504, 120


def test_where_the_characters_are(tmp_path):
    out = _make(tmp_path, build_pdf([PdfPage(["A lamb", "", "  Is lost."])]))
    first, second = _placed(out)
    assert (first.text, second.text) == ("A lamb", "Is lost.")
    assert first.box == _near(LEFT, TOP, 6 * EM, EM)
    assert second.box == _near(LEFT + 2 * EM, TOP + 2 * 180, 8 * EM, EM)
    assert first.direction == second.direction == "r"
    assert first.advances == [EM] * 6


def test_the_lines_of_a_paragraph(tmp_path):
    lines = ["The keeper slept and so", "did the dog."]
    out = _make(tmp_path, build_pdf([PdfPage(lines)]))
    first, second = _placed(out)
    # (The space between two lines takes no room.)
    assert (first.text, second.text) == ("The keeper slept and so ", "did the dog.")
    assert first.box == _near(LEFT, TOP, 23 * EM, EM)
    assert second.box == _near(LEFT, TOP + 180, 12 * EM, EM)
    assert first.advances == [EM] * 23 + [0]


def test_the_lines_of_a_broken_word(tmp_path):
    lines = ["The keeper of the light-", "house slept."]
    out = _make(tmp_path, build_pdf([PdfPage(lines)]))
    first, second = _placed(out)
    # (The hyphen is not in the text, and so in no box.)
    assert (first.text, second.text) == ("The keeper of the light", "house slept.")
    assert first.box == _near(LEFT, TOP, 23 * EM, EM)
    assert second.box == _near(LEFT, TOP + 180, 12 * EM, EM)


def test_what_hangs_under_a_number_is_one_paragraph(tmp_path):
    lines = ["1. Light the lamp", "   before the sun", "   goes down.", "2. Rest."]
    out = _make(tmp_path, build_pdf([PdfPage(lines)]))
    found = html.fromstring(_read(out, "v3/page-0001.xhtml")).iter("p")
    assert [p.text_content() for p in found] == [
        "1. Light the lamp before the sun goes down.",
        "2. Rest.",
    ]


def test_broken_words_do_not_end_the_paragraph(tmp_path):
    lines = [
        "The keeper of the light-",
        "house slept and so did",
        "the dog, and the light-",
        "house cat, all that day.",
    ]
    out = _make(tmp_path, build_pdf([PdfPage(lines)]))
    (paragraph,) = html.fromstring(_read(out, "v3/page-0001.xhtml")).iter("p")
    assert paragraph.text_content() == (
        "The keeper of the lighthouse slept and so did "
        "the dog, and the lighthouse cat, all that day."
    )
    tops = [run.box[1] for run in _placed(out)]
    assert tops == _near(*(TOP + 180 * line for line in range(4)))


@pytest.mark.parametrize(
    ("rotate", "box", "direction"),
    [
        # The page is 420 by 595 points, and 300 by 500 of it are shown:
        # 20 are cut off at the left, 25 at the top.
        (0, (280, 254, 4 * EM, EM), "r"),
        (90, (5000 - 254 - EM, 280, EM, 4 * EM), "d"),
        (180, (3000 - 280 - 4 * EM, 5000 - 254 - EM, 4 * EM, EM), "l"),
        (270, (254, 3000 - 280 - 4 * EM, EM, 4 * EM), "u"),
    ],
)
def test_on_a_page_that_is_cropped_and_turned(tmp_path, rotate, box, direction):
    page = PdfPage(["lamb"], rotate=rotate, crop=(20, 70, 320, 570))
    (line,) = _placed(_make(tmp_path, build_pdf([page])))
    assert line.box == _near(*box)
    assert (line.direction, line.advances) == (direction, [EM] * 4)


def _drawn(*commands: str) -> PdfPage:
    """A page drawn by hand: ``{lamb}`` is that text."""
    content = re.sub(
        r"\{(.+?)\}",
        lambda m: f"<{m[1].encode('utf-16-be').hex()}>",
        " ".join(["BT /F1 12 Tf", *commands, "ET"]),
    )
    return PdfPage(["".join(commands)], content=content.encode())


@pytest.mark.parametrize("text", ["lamb", "l"])
@pytest.mark.parametrize(
    ("matrix", "direction"),
    [("0 1 -1 0", "u"), ("0 -1 1 0", "d"), ("-1 0 0 -1", "l")],
)
def test_turned_letters(tmp_path, text, matrix, direction):
    page = _drawn(f"{matrix} 200 300 Tm {{{text}}} Tj")
    (line,) = _placed(_make(tmp_path, build_pdf([page])))
    long = len(text) * EM
    assert (
        line.box
        == {
            "u": _near(2000 - 96, 2950 - long, EM, long),
            "d": _near(2000 - 24, 2950, EM, long),
            "l": _near(2000 - long, 2950 - 24, long, EM),
        }[direction]
    )
    assert (line.direction, line.advances) == (direction, [EM] * len(text))


def test_upright_letters_one_under_the_other(tmp_path):
    """As vertical Chinese is written."""
    letters = [
        f"1 0 0 1 200 {500 - 12 * i} Tm {{{c}}} Tj" for i, c in enumerate("lamb")
    ]
    (line,) = _placed(_make(tmp_path, build_pdf([_drawn(*letters)])))
    assert line.text == "lamb"
    assert line.box == _near(2000, 854, EM, 4 * EM)
    assert (line.direction, line.advances) == ("d", [EM] * 4)


def test_a_word_broken_at_the_end_of_a_column(tmp_path):
    page = _drawn("48 300 Td {lamb-} Tj 200 200 Td {skin} Tj")
    first, second = _placed(_make(tmp_path, build_pdf([page])))
    assert (first.text, second.text) == ("lamb", "skin")
    assert first.box == _near(480, 2854, 4 * EM, EM)
    assert second.box == _near(2480, 854, 4 * EM, EM)


def test_a_gap_goes_to_the_space_in_it_and_an_overlap_to_the_later_letter(tmp_path):
    # (A thousandth of the size, to the left, is what the numbers are in.)
    page = _drawn("48 500 Td [{la} -2000 {mb} 250 {s}] TJ")
    (line,) = _placed(_make(tmp_path, build_pdf([page])))
    assert line.text == "la mbs"  # a space of PDFium's making
    assert line.advances == [EM, EM, 2 * EM, EM, EM - 30, EM]


def test_a_character_outside_the_first_plane_is_two_units(tmp_path):
    (line,) = _placed(_make(tmp_path, build_pdf([PdfPage(["在𠮷野"])])))
    assert line.text == "在𠮷野"
    # (The test font has a glyph for either half.)
    assert line.advances == [EM, 2 * EM, 0, EM]


def test_the_text_of_the_whole_book_in_one_file(tmp_path):
    pages = [PdfPage(PROSE), PdfPage(), PdfPage(["燈塔 <&> 𠮷"])]
    out = _make(tmp_path, build_pdf(pages))
    texts = json.loads(_read(out, "v3/text.json"))
    assert texts == {"pages": [_paragraphs(out, n) for n in (1, 2, 3)]}
    assert texts["pages"][1:] == [[], ["燈塔 <&> 𠮷"]]
    opf = etree.fromstring(_read(out, "content.opf"))
    assert opf.find(".//{*}item[@id='text']").get("href") == "v3/text.json"


def test_a_book_without_text_has_no_file_of_it(tmp_path):
    out = _make(tmp_path, build_pdf([PdfPage(content=b"0 0 9 9 re f")] * 2))
    opf = etree.fromstring(_read(out, "content.opf"))
    assert opf.find(".//{*}item[@id='text']") is None
    with zipfile.ZipFile(out) as epub:
        assert "OEBPS/v3/text.json" not in epub.namelist()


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

    nav = etree.fromstring(_read(out, "v3/toc.xhtml"))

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
            "page-0002.xhtml",
            [("The Lamp", "page-0002.xhtml", []), ("港口", "page-0003.xhtml", [])],
        ),
        ("Notes & Queries", "page-0004.xhtml", []),
    ]
    # Each page is titled after what it is in, for the tools that go by it.
    titles = [
        html.fromstring(_read(out, f"v3/page-{n:04d}.xhtml")).findtext(".//title")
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


def test_links(tmp_path):
    pages = [
        PdfPage(
            ["See the lamp."],
            links=[
                ((48, 530, 100, 545), "/Dest [%(page 1)d 0 R /XYZ 60 400 null]"),
                ((48, 500, 100, 515), "/Dest [%(page 1)d 0 R /Fit]"),
                (
                    (48, 470, 200, 500),
                    "/QuadPoints [150 500 200 500 150 488 200 488 48 482 90 482 48 470 90 470]"
                    " /A << /S /URI /URI (https://lamps.example/?a=1&b=2) >>",
                ),
                (
                    (48, 440, 100, 455),
                    "/A << /S /URI /URI (javascript:alert\\(1\\)) >>",
                ),
                ((48, 410, 100, 425), "/A << /S /Launch /F (lamp.exe) >>"),
            ],
        ),
        PdfPage(["The lamp."], crop=(20, 70, 320, 570)),
    ]
    out = _make(tmp_path, build_pdf(pages))
    body = html.fromstring(_read(out, "v3/page-0001.xhtml"))
    assert [dict(a.attrib) for a in body.iter("a")] == [
        {
            "href": "page-0002.xhtml",
            "data-at": "480 500 520 150",
            "data-to": "400 1700",
        },
        {"href": "page-0002.xhtml", "data-at": "480 800 520 150"},
        {
            "href": "https://lamps.example/?a=1&b=2",
            "data-at": "1500 950 500 120;480 1130 420 120",
        },
    ]
    # They come after the text, and add nothing to it.
    assert [el.tag for el in body.find("body")] == ["p", "a", "a", "a"]
    assert body.find("body").text_content().split() == ["See", "the", "lamp."]


def test_a_link_to_a_page_that_is_turned(tmp_path):
    to = "/Dest [%(page 1)d 0 R /XYZ 100 200 null]"
    pages = [
        PdfPage(["See the lamp."], links=[((48, 530, 100, 545), to)]),
        PdfPage(["The lamp."], rotate=90),
    ]
    out = _make(tmp_path, build_pdf(pages))
    (link,) = html.fromstring(_read(out, "v3/page-0001.xhtml")).iter("a")
    # (A point above the bottom is one further from the left.)
    assert link.get("data-to") == "1990 1000"
