"""FB2 → EPUB: chapters into files, notes into footnotes, and a book out
of whatever state its file is in."""

import re
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from app.services import fb2epub
from app.services.epub_pages import read_page_manifest
from app.services.epub_parser import extract_cover, parse_epub_metadata
from app.services.epub_text import extract_book_text
from app.services.fb2epub import Fb2Error, convert_fb2_to_epub
from app.services.tag_mapping import map_raw_tags
from tests.factories.fb2 import LONG_TEXT, TITLE_INFO, build_fb2, picture, zipped

X = "{http://www.w3.org/1999/xhtml}"
EPUB_TYPE = "{http://www.idpf.org/2007/ops}type"


class Epub:
    """A converted book, every part of it parsed as XML."""

    def __init__(self, path: Path) -> None:
        self.path = str(path)
        with zipfile.ZipFile(path) as zf:
            self.names = zf.namelist()
            self.files = {name: zf.read(name) for name in self.names}
        self.parts = {
            name: etree.fromstring(data)
            for name, data in self.files.items()
            if name.endswith((".xhtml", ".opf", ".ncx", ".xml"))
        }

    def body(self, number: int) -> etree._Element:
        return self.parts[f"OEBPS/text/{number:04d}.xhtml"].find(f"{X}body")

    def markup(self, number: int) -> str:
        """A page's body as written, without the namespaces."""
        text = etree.tostring(self.body(number), encoding="unicode")
        return re.sub(r' xmlns(:\w+)?="[^"]*"', "", text)

    def contents(self) -> list:
        """The table of contents as nested (label, href, inner)."""

        def items(ol):
            if ol is None:
                return []
            return [
                (li.find(f"{X}a").text, li.find(f"{X}a").get("href")[5:], items(inner))
                for li in ol
                for inner in [li.find(f"{X}ol")]
            ]

        return items(self.parts["OEBPS/nav.xhtml"].find(f".//{X}ol"))

    def dangling_links(self) -> list[str]:
        ids = {
            name.rpartition("/")[2]: {el.get("id") for el in root.iter()}
            for name, root in self.parts.items()
        }
        found = []
        for root in self.parts.values():
            for a in root.iter(f"{X}a"):
                href = a.get("href").removeprefix("text/")
                file, _, fragment = href.partition("#")
                if ":" not in href and fragment and fragment not in ids[file]:
                    found.append(href)
        return found


@pytest.fixture
def convert(tmp_path):
    def run(data: bytes, hint: str = "book") -> Epub:
        source, out = tmp_path / "book.fb2", tmp_path / "book.epub"
        source.write_bytes(data)
        convert_fb2_to_epub(str(source), str(out), hint)
        epub = Epub(out)
        assert epub.names[0] == "mimetype"
        assert epub.dangling_links() == []
        return epub

    return run


def words(el) -> str:
    return " ".join("".join(el.itertext()).split())


# The description


def test_the_description_becomes_metadata_the_library_reads(convert, tmp_path):
    epub = convert(
        build_fb2(
            '<section><p>Туман.</p><image l:href="#cover"/></section>',
            title_info="""\
<genre>sf_fantasy</genre><genre match="60">det_irony</genre>
<genre>sf_steampunk_xyz</genre><genre>no_such_genre</genre>
<author><first-name>Нина</first-name><middle-name>Львовна</middle-name>
<last-name>Ветрова</last-name><nickname>nina</nickname></author>
<author><nickname>Старый Боцман</nickname></author>
<author><first-name/><last-name/></author>
<book-title>Маяк &amp; <!-- черновик -->море</book-title>
<annotation><p>Первый абзац.</p><poem><stanza><v>Раз</v><v>Два</v></stanza></poem></annotation>
<date value="1998-05-17">весна 1998</date>
<coverpage><image l:href="#cover"/></coverpage>
<lang>RU</lang>
<translator><first-name>Иван</first-name><last-name>Лоцман</last-name></translator>
<sequence name="Береговая &quot;стража&quot;" number="3"/>""",
            publish_info="""\
<publisher>Прибой</publisher><year>2004</year>
<isbn>5-17-000000-1, 978-5-17-080115-2</isbn>
<sequence name="Серия издателя" number="12"/>""",
            pictures={"cover": picture()},
        )
    )
    metadata = parse_epub_metadata(epub.path)
    assert metadata == {
        "epub_title": "Маяк & море",
        "epub_authors": ["Нина Львовна Ветрова", "Старый Боцман"],
        "epub_publisher": "Прибой",
        "epub_language": "ru",
        "epub_isbn": "9785170801152",
        "epub_description": "Первый абзац.\n\nРаз\nДва",
        "epub_published_date": "2004",
        "epub_series": 'Береговая "стража"',
        "epub_series_index": 3.0,
        "epub_tags": ["Fantasy", "Detective Fiction", "Humor", "Science Fiction"],
    }
    opf = epub.files["OEBPS/content.opf"].decode()
    assert ">Иван Лоцман</dc:contributor>" in opf and ">trl</meta>" in opf
    assert extract_cover(epub.path, str(tmp_path / "cover.jpg"))
    # The cover shown again in the text is one file.
    assert [n for n in epub.names if "images/" in n] == ["OEBPS/images/0001.png"]


@pytest.mark.parametrize(
    ("info", "field", "value"),
    [
        ("<date>1998</date>", "epub_published_date", "1998"),
        ("<date value='1998-05-17'>17 мая</date>", "epub_published_date", "1998-05-17"),
        ("<date>1863—1869</date>", "epub_published_date", "1863"),
        ("<date/>", "epub_published_date", None),
        ("<lang>en_US</lang>", "epub_language", "en-US"),
        ("<lang>Russian (Russia)</lang>", "epub_language", None),
        ("<sequence name='A' number='x'/>", "epub_series_index", None),
        ("<sequence name='A' number='2.5'/>", "epub_series_index", 2.5),
    ],
)
def test_single_fields(convert, info, field, value):
    epub = convert(build_fb2("<section><p>Text.</p></section>", title_info=info))
    assert parse_epub_metadata(epub.path)[field] == value


def test_a_book_without_a_title_takes_the_name_of_its_file(convert):
    data = build_fb2("<section><p>Text.</p></section>", title_info="")
    title = parse_epub_metadata(convert(data, "Old Harbour.fb2").path)["epub_title"]
    assert title == "Old Harbour"


def test_an_author_named_twice_is_one(convert):
    names = ["Старый Боцман", "Юнга", "Старый Боцман", "Кок", "Юнга"]
    info = "".join(f"<author><nickname>{n}</nickname></author>" for n in names)
    epub = convert(build_fb2("<section><p>Text.</p></section>", title_info=info))
    authors = parse_epub_metadata(epub.path)["epub_authors"]
    assert authors == ["Старый Боцман", "Юнга", "Кок"]


def test_an_isbn_with_a_cyrillic_x():
    assert fb2epub._isbn("ISBN 0-8044-2957-Х") == "080442957X"
    assert fb2epub._isbn("0-8044-2957-1") == ""


def test_genres_speak_the_language_of_the_tags():
    for code, tag in [
        ("sf_space", "space opera"),
        ("det_police", "police procedural"),
        ("love_history", "historical romance"),
        ("popadanec", "portal fantasy"),
        ("child_tale", "children"),
        ("nonf_biography", "biography"),
    ]:
        assert tag in [slug for _, slug in map_raw_tags(fb2epub._GENRES[code])], code


# Files, headings and the table of contents


def test_parts_open_into_chapters_and_scenes_stay_inside(convert):
    scene = "<section><title><p>{}</p></title><p>Короткая сцена.</p></section>"
    epub = convert(
        build_fb2(f"""\
<title><p>Нина Ветрова</p><p>Маяк</p></title>
<section><p>Посвящается маме.</p></section>
<section><title><p>Часть первая</p></title><epigraph><p>Эпиграф части.</p></epigraph>
 <section><p>Вступление без названия.</p></section>
 <section><title><p>Глава 1</p><p>Шторм</p></title>{LONG_TEXT}</section>
 <section><title><p>Глава 2</p></title>{LONG_TEXT}{scene.format("*")}</section>
</section>
<section><title><p>Эпилог</p></title>{scene.format("I")}{scene.format("II")}</section>""")
    )
    chunks = extract_book_text(epub.path).chunks
    assert [c.section_title for c in chunks] == [
        "Нина Ветрова Маяк",
        "Посвящается маме.",
        "Часть первая",
        "Глава 1 Шторм",
        "Глава 2",
        "Эпилог",
    ]
    assert "Вступление без названия." in chunks[2].text

    contents = epub.contents()
    assert [(label, href) for label, href, _ in contents] == [
        ("Нина Ветрова Маяк", "0001.xhtml"),
        ("Часть первая", "0003.xhtml"),
        ("Эпилог", "0006.xhtml"),
    ]
    chapters = contents[1][2]
    assert [(label, href) for label, href, _ in chapters] == [
        ("Глава 1 Шторм", "0004.xhtml"),
        ("Глава 2", "0005.xhtml"),
    ]
    assert [(label, href[:11]) for label, href, _ in contents[2][2]] == [
        ("I", "0006.xhtml#"),
        ("II", "0006.xhtml#"),
    ]
    ncx = epub.parts["OEBPS/toc.ncx"]
    assert len(list(ncx.iter("{*}navPoint"))) == 8

    assert "<h1>Глава 1" not in epub.markup(4)
    assert "<h2>Глава 1<br/> Шторм</h2>" in epub.markup(4)
    assert "<h2>I</h2>" in epub.markup(6)
    assert epub.markup(1).count("<h1>") == 1


def test_a_book_with_no_titles_has_one_line_of_contents(convert):
    epub = convert(build_fb2("<section><p>Текст.</p></section>"))
    assert epub.contents() == [("Маяк на краю карты", "0001.xhtml", [])]


def test_a_huge_section_is_cut_where_it_can_be(convert, monkeypatch):
    monkeypatch.setattr(fb2epub, "FILE_CHARS", 10_000)
    part = f"<subtitle>* * *</subtitle>{LONG_TEXT}"
    epub = convert(
        build_fb2(
            f"<section><title><p>По подзаголовкам</p></title>{part * 5}</section>"
            f"<section>{f'<section>{LONG_TEXT}</section>' * 5}</section>"
            f"<section><title><p>Целиком</p></title>{LONG_TEXT * 5}</section>"
        )
    )
    sizes = [len(words(epub.body(i))) for i in range(1, 8)]
    assert len([n for n in epub.names if "/text/" in n]) == 7
    assert all(size < 10_000 for size in sizes[:6]) and sizes[6] > 15_000
    text = " ".join(words(epub.body(i)) for i in range(1, 8))
    assert text.count("Смотритель") == 15 * 90


def test_text_after_an_inner_section_is_kept_in_its_place(convert):
    chapter = f"<section><title><p>Глава</p></title>{LONG_TEXT}</section>"
    epub = convert(
        build_fb2(
            f"<section>{chapter}<p>Между.</p>Голый текст{chapter}<p>После.</p></section>"
        )
    )
    first, second = words(epub.body(1)), words(epub.body(2))
    assert first.endswith("Между. Голый текст") and second.endswith("После.")


def test_a_second_body_without_the_name_of_notes_is_more_of_the_book(convert):
    epub = convert(
        build_fb2(
            "<section><p>Один.</p></section>",
            more="<body><section><p>Два.</p></section></body>"
            "<body name='notes'><title><p>Пустые примечания</p></title></body>",
        )
    )
    assert [page.linear for page in read_page_manifest(epub.path).pages] == [True, True]


# Text


def test_every_block_of_the_format(convert):
    epub = convert(
        build_fb2("""\
<section id="s"><title><p>Глава</p></title>
<epigraph><p>Эпиграф.</p><text-author>Боцман</text-author></epigraph>
<annotation><p>Аннотация.</p></annotation>
<p>Строка
   с   переносом.</p>
<subtitle>* * *</subtitle>
<cite><p>Цитата.</p><text-author>Юнга</text-author></cite>
<poem><title><p>Песня</p></title><stanza><v>Раз,</v><v>\u00a0\u00a0два.</v></stanza>
<text-author>Кок</text-author><date>1901</date></poem>
<empty-line/>
<table><tr align="right"><th>А</th><td colspan="2" rowspan="x" valign="middle">Б</td></tr></table>
<p xml:lang="en">Harbour</p>
</section>""")
    )
    assert (
        epub.markup(1)
        == """\
<body><section><h1>Глава</h1>
<blockquote class="epigraph"><p>Эпиграф.</p>
<p class="text-author">Боцман</p>
</blockquote>
<div class="annotation"><p>Аннотация.</p>
</div>
<p>Строка с переносом.</p>
<p class="subtitle">* * *</p>
<blockquote class="cite"><p>Цитата.</p>
<p class="text-author">Юнга</p>
</blockquote>
<div class="poem"><p class="subtitle">Песня</p>
<div class="stanza"><p class="verse">Раз,</p>
<p class="verse">\u00a0\u00a0два.</p>
</div>
<p class="text-author">Кок</p>
<p class="text-author">1901</p>
</div>
<p><br/></p>
<table><tr><th style="text-align: right">А</th>
<td colspan="2" style="text-align: right; vertical-align: middle">Б</td>
</tr>
</table>
<p xml:lang="en" lang="en">Harbour</p>
</section>
</body>"""
    )


def test_inline_markup_and_links(convert):
    epub = convert(
        build_fb2("""\
<section><p><strong>ж</strong><emphasis>к</emphasis><strikethrough>з</strikethrough>\
H<sub>2</sub>O<sup>+</sup> <code>a   b</code> <style name="x">с</style> 1 &lt; 2 &amp; 3</p>
<p><a l:href="https://example.org/a b?x=1&amp;y=2">сайт</a>
<a l:href="javascript:alert(1)">скрипт</a> <a l:href="#нет">никуда</a>
<a l:href="#там">туда</a></p></section>
<section id="там"><p>Здесь.</p></section>""")
    )
    page = epub.markup(1)
    assert (
        "<strong>ж</strong><em>к</em><s>з</s>H<sub>2</sub>O<sup>+</sup> "
        "<code>a   b</code> <span>с</span> 1 &lt; 2 &amp; 3" in page
    )
    assert '<a href="https://example.org/a%20b?x=1&amp;y=2">сайт</a>' in page
    assert "</a> скрипт никуда <a" in page and "javascript" not in page
    link = [a for a in epub.body(1).iter(f"{X}a")][-1]
    file, _, target = link.get("href").partition("#")
    assert file == "0002.xhtml" and epub.body(2)[0].get("id") == target


def test_misplaced_text_is_kept(convert):
    epub = convert(
        build_fb2(
            "<section>Голый <emphasis>текст</emphasis><p>раз<p>два</p>три</p>"
            "<unknown>четыре</unknown><title>пять</title></section>"
        )
    )
    assert words(epub.body(1)) == "Голый текст раз дватри четыре пять"
    # No paragraph inside a paragraph, which HTML does not have.
    assert epub.body(1).find(f".//{X}p//{X}p") is None


def test_markup_of_another_format_does_not_break_the_line(convert):
    epub = convert(
        build_fb2(
            "<section><p>раз <u>два</u> <font>три</font> <b>четыре</b></p></section>"
        )
    )
    assert "<p>раз два три <strong>четыре</strong></p>" in epub.markup(1)


def test_a_right_to_left_book(convert):
    epub = convert(
        build_fb2("<section><p>שלום</p></section>", title_info="<lang>he</lang>")
    )
    assert epub.parts["OEBPS/text/0001.xhtml"].get("dir") == "rtl"
    assert read_page_manifest(epub.path).direction == "rtl"


# Notes


NOTES = """\
<body name="notes"><title><p>Сноски</p></title>
<section id="n1"><title><p>1</p></title><p>Первая.</p><p>Ещё.</p></section>
<section id="n2"><cite><p>Вторая.</p></cite></section>
<section><title><p>3</p></title><p>Ничья.</p></section>
</body>"""


def test_notes_are_footnotes_with_a_way_back(convert):
    mark = '<a l:href="#{}" type="note">[{}]</a>'
    epub = convert(
        build_fb2(
            f"<section><title><p>Глава{mark.format('n1', 1)}</p></title>"
            f"<p>Раз{mark.format('n1', 1)}, <a l:href='#n2'>два</a>.</p></section>",
            more=NOTES,
        )
    )
    marks = [a for a in epub.body(1).iter(f"{X}a")]
    assert [a.get(EPUB_TYPE) for a in marks] == ["noteref"] * 3
    notes = [a for a in epub.body(2).iter(f"{X}aside")]
    assert [n.get(EPUB_TYPE) for n in notes] == ["footnote"] * 3
    # The mark names the element with the whole note in it, which is what
    # the reader shows; the note leads back to its first mark.
    assert marks[1].get("href") == f"0002.xhtml#{notes[0].get('id')}"
    assert [words(n) for n in notes] == [
        "1 Первая. Ещё.",
        "↩\ufe0e Вторая.",
        "3 Ничья.",
    ]
    back = notes[0].find(f".//{X}a")
    assert back.get(EPUB_TYPE) == "backlink"
    assert back.get("href") == f"0001.xhtml#{marks[0].get('id')}"
    # In the contents, but out of the way of who reads on.
    assert epub.contents() == [
        ("Глава", "0001.xhtml", []),
        ("Сноски", "0002.xhtml", []),
    ]
    assert [p.linear for p in read_page_manifest(epub.path).pages] == [True, False]


def test_text_right_after_the_number_of_a_note_is_kept(convert):
    more = (
        "<body name='notes'><section id='n'><title><p>1</p></title>Голый текст."
        "<p>Нота.</p></section></body>"
    )
    epub = convert(build_fb2("<section><p>Т</p></section>", more=more))
    assert words(epub.body(2).find(f".//{X}aside")) == "1 Голый текст. Нота."


def test_notes_without_a_title_get_one_in_the_language_of_the_book(convert):
    more = "<body name='notes'><section id='n'><p>Нота.</p></section></body>"
    text = "<section><p>Т</p></section>"
    assert convert(build_fb2(text, more=more)).contents()[-1][0] == "Примечания"
    english = build_fb2(text, more=more, title_info="<lang>en</lang>")
    assert words(convert(english).body(2)).startswith("Notes")


def test_notes_and_comments_kept_apart_in_one_body(convert):
    note = "<section id='{0}'><title><p>{0}</p></title><p>Нота.</p></section>"
    group = "<section><title><p>{}</p></title>{}{}</section>"
    more = (
        "<body name='notes'>"
        + group.format("Примечания", note.format("n1"), note.format("n2"))
        + group.format("Комментарии", note.format("c1"), note.format("c2"))
        + "</body>"
    )
    epub = convert(build_fb2("<section><p>Т</p></section>", more=more))
    assert [label for label, *_ in epub.contents()] == ["Примечания", "Комментарии"]
    assert len(list(epub.body(2).iter(f"{X}aside"))) == 4


# Pictures


def test_pictures_are_kept_by_what_they_are(convert):
    jpeg, png, gif = picture("JPEG"), picture("PNG"), picture("GIF")
    epub = convert(
        build_fb2(
            '<section><image l:href="#a" alt="Лодка" title="Лодка у причала"/>'
            '<p>Слово <image l:href="#b"/> слово</p><p><image l:href="#c"/></p>'
            '<image l:href="#bad"/><image l:href="#none"/><image l:href="#a"/></section>',
            pictures={"a": jpeg, "b": png, "c": gif, "bad": b"<html>"},
        )
    )
    assert epub.files["OEBPS/images/0001.jpg"] == jpeg
    assert epub.files["OEBPS/images/0002.png"] == png
    assert epub.files["OEBPS/images/0003.gif"] == gif
    page = epub.markup(1)
    assert (
        '<figure><img src="../images/0001.jpg" alt="Лодка"/>'
        "<figcaption>Лодка у причала</figcaption>" in page
    )
    assert '<p>Слово <img src="../images/0002.png" alt=""/> слово</p>' in page
    assert '<figure><img src="../images/0003.gif" alt=""/></figure>' in page
    assert page.count("<figure>") == 3
    types = re.findall(
        r'media-type="(image/\w+)"', epub.files["OEBPS/content.opf"].decode()
    )
    assert types == ["image/jpeg", "image/png", "image/gif"]


def test_base64_with_junk_or_an_end_missing():
    assert fb2epub._from_base64(b"aGVs\n bG8=") == b"hello"
    assert fb2epub._from_base64(b"aGVsbG8") == b"hello"
    assert fb2epub._from_base64(b"aGVsb") == b"hel"


# Files as they come


RUSSIAN = "<section><p>Смотритель зажёг лампу и записал погоду.</p></section>"


@pytest.mark.parametrize(
    ("encoding", "declared"),
    [
        ("cp1251", "windows-1251"),
        ("cp1251", "utf-8"),
        ("cp1251", "win-1251"),
        ("cp1251", "iso-8859-1"),
        ("cp1251", None),
        ("koi8-r", None),
        ("cp866", None),
        ("utf-8", "windows-1251"),
        ("utf-8-sig", None),
        ("utf-16", "utf-16"),
        ("utf-16-be", None),
    ],
)
def test_encodings_right_wrong_and_missing(convert, encoding, declared):
    epub = convert(build_fb2(RUSSIAN, encoding=encoding, declared=declared))
    assert words(epub.body(1)) == "Смотритель зажёг лампу и записал погоду."


@pytest.mark.parametrize(
    ("text", "encoding", "declared"),
    [
        ("Déjà vu à l’hôtel", "cp1252", None),
        ("Żółw i źdźbło", "cp1250", "windows-1250"),
        ("Ο φάρος στην άκρη του χάρτη", "cp1253", "windows-1253"),
    ],
)
def test_other_alphabets(convert, text, encoding, declared):
    data = build_fb2(
        f"<section><p>{text}</p></section>",
        title_info="",
        encoding=encoding,
        declared=declared,
    )
    assert words(convert(data).body(1)) == text


def test_a_file_that_is_not_well_formed_loses_no_text(convert):
    epub = convert(
        build_fb2(
            "<section><title><p>Глава 1</title><p>R&D, AT&T &nbsp;&mdash; a < b."
            "<p>Он сказал <неразборчиво> и <emphasis>ушёл</p>"
            '<p>Дальше<a l:href=#n1 type="note" type="note">[1]</a></strong>.</p></section>'
            "<section><title><p>Глава 2</p></title><p>Конец.</p>",
            more="<body name='notes'><section id='n1'><p>Нота.</p></section></body>",
        )
    )
    assert [label for label, *_ in epub.contents()] == [
        "Глава 1",
        "Глава 2",
        "Примечания",
    ]
    paragraphs = [" ".join(words(p).split()) for p in epub.body(1).iter(f"{X}p")]
    assert paragraphs == [
        "R&D, AT&T — a < b.",
        "Он сказал <неразборчиво> и ушёл",
        "Дальше[1].",
    ]
    assert epub.body(1).find(f".//{X}a").get(EPUB_TYPE) == "noteref"


def test_a_file_cut_short_is_read_as_far_as_it_goes(convert):
    data = build_fb2(
        f'<section>{LONG_TEXT}<image l:href="#a"/></section>',
        pictures={"a": picture("JPEG", (400, 400))},
    )
    epub = convert(data[: data.index(b"<binary") + 1500])
    assert "Смотритель" in words(epub.body(1))
    assert "OEBPS/images/0001.jpg" in epub.names
    assert "Смотр" in words(convert(data[: data.index(b"<p>") + 60]).body(1))


def test_no_entity_is_expanded_or_fetched(convert, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("секрет")
    dtd = (
        f'<!DOCTYPE FictionBook [<!ENTITY f SYSTEM "{secret.as_uri()}">'
        '<!ENTITY a "ха"><!ENTITY b "&a;&a;&a;">]>'
    )
    data = build_fb2("<section><p>[&f;][&b;]</p></section>").decode()
    head, root, rest = data.partition("<FictionBook")
    assert words(convert((head + dtd + root + rest).encode()).body(1)) == "[&f;][&b;]"


@pytest.mark.parametrize("tag", ["section", "cite", "emphasis", "p", "title"])
@pytest.mark.parametrize("depth", [240, 3000])
def test_nesting_without_measure(convert, tag, depth):
    body = f"<section>{f'<{tag}>' * depth}Дно{f'</{tag}>' * depth}</section>"
    assert words(convert(build_fb2(body)).body(1)) == "Дно"


# Archives, and files that are no book


def test_a_zipped_book_is_told_by_its_content(convert):
    book = build_fb2(RUSSIAN)
    for files in (
        {"Маяк.fb2": book, "readme.txt": b"-", "__MACOSX/._Маяк.fb2": b"-"},
        {"12345": book},
    ):
        assert "лампу" in words(convert(zipped(files)).body(1))


DAMAGED_ZIP = zipped({"a.fb2": build_fb2(RUSSIAN)}).replace(
    b"\x00\x00a.fb2", b"\x00\x00a.fb2\xff\xff\xff", 1
)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"", "not an FB2 book"),
        (b"<html><body><p>Text</p></body></html>", "not an FB2 book"),
        (zipped({"page.html": b"<html/>"}), "not an FB2 book"),
        (zipped({"a.txt": b"", "b.txt": b""}), "not an FB2 book"),
        (zipped({"a.fb2": b"", "b.fb2": b""}), "more than one book"),
        (DAMAGED_ZIP, "damaged or not supported"),
        (build_fb2("<section><p/><empty-line/></section>"), "no text"),
        (build_fb2("", title_info=TITLE_INFO), "no text"),
    ],
)
def test_what_is_no_book_is_refused_and_leaves_nothing(tmp_path, data, message):
    source, out = tmp_path / "x.fb2", tmp_path / "x.epub"
    source.write_bytes(data)
    with pytest.raises(Fb2Error, match=message):
        convert_fb2_to_epub(str(source), str(out), "x")
    assert not out.exists()
