"""FB2 (FictionBook 2) → EPUB, the canonical file everything else reads.

An FB2 book is one XML file: a description, the text as nested sections,
the notes in a body of their own, and the pictures in base64 at the end.
Here every chapter becomes a file, the sections inside it headings, the
notes a file of footnotes that open where they are referred to, and the
pictures files again.

The files in circulation are often not quite XML: they are in another
encoding than they declare, an ampersand stands bare, a paragraph is
never closed. None of that is a reason to refuse a book; only a file
with no FictionBook in it is.
"""

from __future__ import annotations

import base64
import codecs
import io
import re
import uuid
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html import unescape
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr

from lxml import etree
from PIL import Image

from app import errors
from app.errors import BookFileError
from app.services.archive_limits import BookZip
from app.services.isbn import is_valid_isbn


class Fb2Error(BookFileError):
    """The file is no FB2 book we can convert."""


# --------------------------------------------------------------------------
# The file
# --------------------------------------------------------------------------


def _read_file(path: str) -> bytes:
    """The FB2 file, out of its zip if it is in one (.fb2.zip, .fbz).
    (What that may unpack to is limited before a book gets here: see
    archive_limits.)"""
    if not zipfile.is_zipfile(path):
        with open(path, "rb") as f:
            return f.read()
    try:
        with BookZip(path) as archive:
            return archive.read(_book_in(archive))
    # (RuntimeError: an encrypted entry, or a compression Python lacks.)
    except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError) as exc:
        raise Fb2Error(errors.ARCHIVE_DAMAGED) from exc


def _book_in(archive: zipfile.ZipFile) -> zipfile.ZipInfo:
    """The archive's one .fb2, or its only file, whatever that is called."""
    entries = [
        entry
        for entry in archive.infolist()
        if not entry.is_dir()
        and not any(p.startswith((".", "__MACOSX")) for p in entry.filename.split("/"))
    ]
    books = [e for e in entries if e.filename.lower().endswith(".fb2")]
    if not books and len(entries) == 1:
        books = entries
    if not books:
        raise Fb2Error(errors.FB2_INVALID)
    if len(books) > 1:
        raise Fb2Error(errors.FB2_SEVERAL)
    return books[0]


# A picture: its attributes, then base64 up to the next tag. (A file cut
# short has no closing one.)
_BINARY_RE = re.compile(
    rb"<(?:[\w.-]+:)?binary\b([^<>]*)>([^<]*)(?:</(?:[\w.-]+:)?binary\s*>)?"
)
_NUMBER = "beepub-number"


def _cut_out_pictures(data: bytes) -> tuple[bytes, list[slice]]:
    """The file without the base64 of its pictures, and where in it each
    one is. They are most of the file: the text is decoded and parsed
    without them, and they are decoded one by one as they are written.
    Each leaves its tag behind, numbered."""
    places: list[slice] = []

    def cut(match: re.Match[bytes]) -> bytes:
        places.append(slice(*match.span(2)))
        number = f' {_NUMBER}="{len(places) - 1}"/>'.encode()
        return b"<binary" + match[1].rstrip(b" /") + number

    return _BINARY_RE.sub(cut, data), places


# --------------------------------------------------------------------------
# The encoding
# --------------------------------------------------------------------------

_DECLARED_RE = re.compile(rb"""<\?xml[^<>]*?\bencoding\s*=\s*["']([\w.:-]+)""")
# Character sets, by the names they go under. (Python also knows encodings
# that are none, such as punycode.)
_CHARSET_RE = re.compile(r"windows|cp|koi8|iso|mac|gb|big5|shift|euc", re.IGNORECASE)
# What a tool that does not know the encoding declares.
_VAGUE = {"utf-8", "iso8859-1", "cp1252"}
_CYRILLIC = ("cp1251", "koi8-r", "cp866", "iso8859-5")
_CYRILLIC_WORD_RE = re.compile("[а-яё]{3}")
_SAMPLE_BYTES = 256 * 1024


def _utf16_as_utf8(data: bytes) -> bytes:
    """A file in UTF-16 as UTF-8: the pictures are looked for in the bytes."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace").encode()
    for start, encoding in ((b"<\0", "utf-16-le"), (b"\0<", "utf-16-be")):
        if data.startswith(start):
            return data.decode(encoding, errors="replace").encode()
    return data


def _decode(data: bytes) -> str:
    """The text of the file. The encoding it declares is often not the one
    it is in, so UTF-8 comes first — nothing else reads as UTF-8 by chance
    — then what it declares, then a guess."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("utf-8-sig", errors="replace")
    # Fewer bad bytes than good letters: UTF-8 with some damage.
    damaged = text.count("\ufffd")
    if damaged * 2 < len(text) - len(text.encode("ascii", errors="ignore")):
        return text

    declared = _DECLARED_RE.search(data[:1024])
    name = declared[1].decode() if declared else ""
    if _CHARSET_RE.match(name):
        try:
            encoding = codecs.lookup(name).name
        except LookupError:
            encoding = "utf-8"
        if encoding not in _VAGUE:
            return data.decode(encoding, errors="replace")

    # In the wrong one of these encodings Cyrillic words lose their small
    # letters. A Western text has no Cyrillic words in any of them.
    def words(encoding: str) -> int:
        sample = data[:_SAMPLE_BYTES].decode(encoding, errors="replace")
        return len(_CYRILLIC_WORD_RE.findall(sample))

    best = max(_CYRILLIC, key=words)
    return data.decode(best if words(best) else "cp1252", errors="replace")


# --------------------------------------------------------------------------
# The markup
# --------------------------------------------------------------------------

_ROOT_RE = re.compile(r"<(?:[\w.-]+:)?FictionBook\b")
# What XML allows in no text.
_CONTROL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_ENTITY_RE = re.compile(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]*);")
_QUOTES = {'"': "&quot;", "'": "&apos;"}


def _parse(text: str) -> etree._Element:
    """The book's root element."""
    root = _ROOT_RE.search(text)
    if root is None:
        raise Fb2Error(errors.FB2_INVALID)
    # Read from the root on: the parser never sees what stands before it,
    # a DTD with entities that expand without end being one such thing.
    text = _CONTROL_RE.sub("", text[root.start() :])
    # Entities as the characters they are: files use HTML's (&nbsp;,
    # &mdash;), which XML does not know.
    text = _ENTITY_RE.sub(lambda m: escape(unescape(m[0]), _QUOTES), text)
    try:
        return etree.fromstring(text.encode(), _parser())
    except etree.XMLSyntaxError:
        return etree.fromstring(_mend(text).encode(), _parser(recover=True))


def _parser(recover: bool = False) -> etree.XMLParser:
    return etree.XMLParser(
        recover=recover,
        resolve_entities=False,
        load_dtd=False,
        no_network=True,
        remove_comments=True,
        remove_pis=True,
    )


_INLINE_NAMES = frozenset(
    "strong emphasis style a strikethrough sub sup code image b i u br".split()
)
# These hold text and inline markup only.
_LINE_NAMES = frozenset(
    """p v subtitle text-author genre first-name middle-name last-name nickname
    home-page email book-title keywords date lang src-lang program-used src-url
    src-ocr id version book-name city year isbn""".split()
)
_TOP_NAMES = frozenset("stylesheet description body binary".split())
_OTHER_NAMES = frozenset(
    """title-info src-title-info document-info publish-info custom-info author
    translator annotation coverpage sequence history publisher section title
    epigraph cite poem stanza empty-line table tr td th div ul ol li""".split()
)
_NAMES = _INLINE_NAMES | _LINE_NAMES | _TOP_NAMES | _OTHER_NAMES | {"FictionBook"}
_EMPTY_NAMES = frozenset("image empty-line br".split())
# The parser goes no deeper than 256 levels.
_MAX_DEPTH = 200

_TAG_RE = re.compile(r"<(/?)(?:[\w.-]+:)?([A-Za-z][\w-]*)(?=[\s/>])([^<>]*)>")
_ATTRIBUTE_RE = re.compile(
    r"""([A-Za-z_][\w.:-]{0,60})\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"']+))"""
)
_BARE_AMPERSAND_RE = re.compile(r"&(?!(?:amp|lt|gt|quot|apos);)")


def _mend(text: str) -> str:
    """The markup of a file that is not well-formed, made so. (The
    parser's own ``recover`` drops the text at a bare & or <, and puts all
    that follows a paragraph with no end inside that paragraph.)

    What is no tag of the format is text. An element without an end ends
    where one begins that it cannot hold. An end tag closes all that is
    still open inside its element, and is passed over when there is no such
    element."""
    text = _BARE_AMPERSAND_RE.sub("&amp;", _without_comments(text))
    out = ["<FictionBook>"]
    opened = ["FictionBook"]

    def close_to(depth: int) -> None:
        while len(opened) > depth:
            out.append(f"</{opened.pop()}>")

    done = 0
    for tag in _TAG_RE.finditer(text):
        end, name, rest = tag.groups()
        if name not in _NAMES:
            continue
        out.append(text[done : tag.start()].replace("<", "&lt;"))
        done = tag.end()
        if end:
            if name in opened:
                close_to(len(opened) - 1 - opened[::-1].index(name))
            if not opened:
                return "".join(out)
            continue
        if name == "FictionBook":
            continue
        for depth, outer in enumerate(opened[1:], start=1):
            if _ends(outer, name):
                close_to(depth)
                break
        start = f"<{name}{_attributes(rest.rstrip('/'))}"
        if name in _EMPTY_NAMES or rest.endswith("/"):
            out.append(f"{start}/>")
        elif len(opened) < _MAX_DEPTH:
            out.append(f"{start}>")
            opened.append(name)
    out.append(text[done:].replace("<", "&lt;"))
    close_to(0)
    return "".join(out)


def _ends(outer: str, name: str) -> bool:
    """Whether ``outer`` is over where ``name`` begins, the format never
    having the one inside the other."""
    if name in _INLINE_NAMES:
        return outer == name == "a"
    if outer == "title":
        return name not in ("p", "empty-line")
    return name in _TOP_NAMES or outer in _LINE_NAMES or outer in _INLINE_NAMES


def _attributes(text: str) -> str:
    """The attributes of a tag, each quoted and each there once."""
    values = {key: a or b or c for key, a, b, c in _ATTRIBUTE_RE.findall(text)}
    return "".join(f" {k}={quoteattr(unescape(v))}" for k, v in values.items())


def _without_comments(text: str) -> str:
    kept = []
    at = 0
    while (start := text.find("<!--", at)) >= 0:
        end = text.find("-->", start)
        if end < 0:
            break
        kept.append(text[at:start])
        at = end + len("-->")
    return "".join(kept) + text[at:]


def _name(el: etree._Element) -> str:
    """An element's name without its namespace: files declare the format's
    own, another version's, or none."""
    return el.tag.rpartition("}")[2]


def _find(el: etree._Element, *path: str) -> etree._Element:
    """The element down this path; when there is none, an empty one."""
    for name in path:
        el = next((c for c in el if _name(c) == name), etree.Element("none"))
    return el


def _words(el: etree._Element) -> str:
    """What an element says, on one line."""
    return " ".join("".join(el.itertext()).split())


def _sections(el: etree._Element) -> list[etree._Element]:
    return [child for child in el if _name(child) == "section"]


def _shows_pictures(el: etree._Element) -> bool:
    return next(el.iter("{*}image"), None) is not None


def _href(el: etree._Element) -> str:
    """Where an <a> or an <image> points. The prefix of the attribute is
    any, and not always declared."""
    # (Not items(): lxml looks up the value of each from the first one on.)
    for key in el.keys():
        if re.split("[}:]", key)[-1] == "href":
            return el.get(key).strip()
    return ""


# --------------------------------------------------------------------------
# The description
# --------------------------------------------------------------------------

# Subjects and the genre codes they stand for, in the words the tags know
# (tag_mapping.SYNONYM_MAP) where they have one. The codes are those of
# FictionBook 2.0 to 2.2. One that is missing goes by its family, the part
# before the underscore: every sf_* is science fiction at least.
_SUBJECTS = {
    "Science Fiction": "sf sf_humor child_sf foreign_sf love_sf",
    "Military Science Fiction": "sf_action",
    "Space Opera": "sf_space",
    "Cyberpunk": "sf_cyberpunk",
    "Alternate History": "sf_history",
    "Fantasy": "fantasy sf_fantasy sf_heroic fantasy_fight dragon_fantasy "
    "historical_fantasy humor_fantasy love_fantasy magician_book russian_fantasy "
    "foreign_fantasy",
    "Urban Fantasy": "city_fantasy sf_fantasy_city",
    "Portal Fantasy": "popadanec",
    "Horror": "horror sf_horror vampire_book",
    "Detective Fiction": "det detective det_classic det_history det_irony "
    "sf_detective child_det love_detective foreign_detective",
    "Crime Fiction": "det_crime det_maniac",
    "Police Procedural": "det_police",
    "Noir": "det_hard",
    "Spy Fiction": "det_espionage",
    "Thriller": "thriller det_action det_political foreign_action",
    "Literary Fiction": "prose literature narrative literature_20 foreign_novel "
    "foreign_prose",
    "Contemporary Fiction": "prose_contemporary russian_contemporary "
    "foreign_contemporary foreign_contemporary_lit",
    "Classics": "prose_classic prose_rus_classic prose_su_classics literature_18 "
    "literature_19",
    "Russian Literature": "prose_rus_classic prose_su_classics antique_russian",
    "Historical Fiction": "prose_history adv_history det_history historical_fantasy",
    "War": "prose_military military",
    "Counterculture": "prose_counter",
    "Short Stories": "short_story",
    "Romance": "love romance love_detective love_fantasy love_sf foreign_love",
    "Contemporary Romance": "love_contemporary",
    "Historical Romance": "love_history",
    "Erotica": "love_erotica home_sex",
    "Adventure": "adv adventure adv_history child_adv foreign_adventure",
    "Western": "adv_western adv_indian",
    "Sea Stories": "adv_maritime",
    "Travel": "travel adv_geo geo_guides",
    "Nature": "adv_animal",
    "Children's": "child children child_adv child_det child_education child_sf "
    "child_tale child_verse foreign_children",
    "Fairy Tales": "child_tale",
    "Young Adult": "teens",
    "Poetry": "poetry child_verse humor_verse foreign_poetry",
    "Drama": "drama dramaturgy foreign_dramaturgy",
    "Ancient Literature": "antique antique_russian foreign_antique",
    "Mythology": "antique_myths",
    "Humor": "humor sf_humor humor_fantasy humor_verse det_irony foreign_humor",
    "Essays": "essays sketch",
    "Quotations": "aphorism_quote",
    "Journalism": "nonf_publicism foreign_publicism",
    "Biography": "nonf_biography biogr biography",
    "Literary Criticism": "nonf_criticism",
    "Non-fiction": "nonf nonfiction",
    "Art": "art design visual_arts",
    "Architecture": "architecture_book",
    "Music": "music_dancing",
    "Film and Theatre": "cinema_theatre",
    "Science": "sci science",
    "History": "history sci_history",
    "Psychology": "psy sci_psychology foreign_psychology",
    "Philosophy": "sci_philosophy",
    "Politics": "sci_politics",
    "Law": "sci_juris",
    "Linguistics": "sci_linguistic",
    "Foreign Languages": "foreign_language",
    "Cultural Studies": "sci_culture",
    "Sociology": "sociology_book",
    "Medicine": "sci_medicine",
    "Physics": "sci_phys",
    "Mathematics": "sci_math",
    "Chemistry": "sci_chem",
    "Biology": "sci_biology",
    "Geography": "geography_book",
    "Technology": "sci_tech",
    "Education": "child_education pedagogy_book foreign_edu",
    "Economics": "economics global_economy",
    "Business": "biz sci_business accounting industries job_hunting management "
    "marketing org_behavior paper_work popular_business real_estate "
    "small_business foreign_business",
    "Finance": "banking personal_finance stock",
    "Computers": "comp computers foreign_comp",
    "Programming": "comp_programming",
    "Reference": "ref reference foreign_desc",
    "Encyclopedias": "ref_encyc",
    "Dictionaries": "ref_dict",
    "Religion": "religion chris sci_religion foreign_religion",
    "Esotericism": "religion_esoterics",
    "Self-Help": "religion_self psy_personal",
    "Home and Family": "home foreign_home",
    "Family": "family psy_sex_and_family",
    "Parenting": "psy_childs upbringing_book",
    "Cooking": "cook home_cooking",
    "Health": "health home_health",
    "Sports": "home_sport",
    "Gardening": "home_garden",
    "Pets": "home_pets",
    "Crafts and Hobbies": "home_crafts home_diy",
    "Cars": "auto_regulations",
    "Periodicals": "newspapers periodic",
}
_GENRES: dict[str, list[str]] = {}
for _subject, _codes in _SUBJECTS.items():
    for _code in _codes.split():
        _GENRES.setdefault(_code, []).append(_subject)


@dataclass
class _Info:
    """What the description says of the book."""

    title: str
    authors: list[str]
    translators: list[str]
    language: str
    description: str
    published: str
    publisher: str
    isbn: str
    series: str
    series_number: str
    subjects: list[str]

    @property
    def right_to_left(self) -> bool:
        return self.language.split("-")[0] in ("ar", "fa", "he", "ur", "yi")

    @property
    def notes_heading(self) -> str:
        """What notes go under when the file gives them no title."""
        headings = {"ru": "Примечания", "uk": "Примітки"}
        return headings.get(self.language.split("-")[0], "Notes")


def _read_info(book: etree._Element, title_hint: str) -> _Info:
    about = _find(book, "description", "title-info")
    printed = _find(book, "description", "publish-info")
    # (An author's series. The one in publish-info is the publisher's: a
    # line of books that have nothing to do with each other.)
    series = _find(about, "sequence")
    number = re.match(r"\d{1,6}(?:[.,]\d{1,3})?", series.get("number", "").strip())
    return _Info(
        title=_words(_find(about, "book-title"))
        or re.sub(r"\.fb2$", "", title_hint, flags=re.IGNORECASE).strip()
        or "Untitled",
        authors=_people(about, "author"),
        translators=_people(about, "translator"),
        language=_language(_words(_find(about, "lang"))) or "und",
        description=_plain_text(_find(about, "annotation")),
        published=_date_published(about, printed),
        publisher=_words(_find(printed, "publisher")),
        isbn=_isbn(_words(_find(printed, "isbn"))),
        series=" ".join(series.get("name", "").split()),
        series_number=number[0].replace(",", ".") if number else "",
        subjects=_genres(about),
    )


def _people(about: etree._Element, role: str) -> list[str]:
    names: dict[str, None] = {}  # each once, in order
    for person in about:
        if _name(person) != role:
            continue
        parts = ("first-name", "middle-name", "last-name")
        name = " ".join(filter(None, (_words(_find(person, part)) for part in parts)))
        name = name or _words(_find(person, "nickname"))
        if name:
            names[name] = None
    return list(names)


def _language(value: str) -> str:
    """A language code as one, or nothing: files also say "Russian". (Ten
    characters are what books.epub_language holds.)"""
    code, *rest = value.replace("_", "-").split("-")
    value = "-".join([code.lower(), *rest])
    known = re.fullmatch(r"[a-z]{2,3}(-[A-Za-z0-9]{2,4})*", value)
    return value if known and len(value) <= 10 else ""


def _plain_text(annotation: etree._Element) -> str:
    """The annotation with a blank line between paragraphs and none
    between verses."""
    text = ""
    before = ""
    for line in annotation.iter():
        name = _name(line)
        if name in _LINE_NAMES and (words := _words(line)):
            text += ("\n" if name == before == "v" else "\n\n") + words
            before = name
    return text.strip() or _words(annotation)


def _date_published(about: etree._Element, printed: etree._Element) -> str:
    """The year the book was printed, else the date it was written — a day,
    where the file gives one to read by, or a year."""
    if year := re.search(r"\d{4}", _words(_find(printed, "year"))):
        return year[0]
    date = _find(about, "date")
    text = _words(date)
    if re.fullmatch(r"\d{4}(-\d\d){0,2}", text):
        return text
    if re.fullmatch(r"\d{4}-\d\d-\d\d", value := date.get("value", "").strip()):
        return value
    year = re.search(r"\d{4}", text)
    return year[0] if year else ""


def _isbn(text: str) -> str:
    """The first ISBN in the text whose check digit is right. (Several may
    be given, and the X of an old one is often a Cyrillic Х.)"""
    text = text.upper().replace("Х", "X")
    for found in re.finditer(r"(?:97[89][\s-]?)?(?:\d[\s-]?){9}[\dX]", text):
        digits = re.sub(r"[\s-]", "", found[0])
        if is_valid_isbn(digits):
            return digits
    return ""


def _genres(about: etree._Element) -> list[str]:
    subjects = []
    for genre in about:
        if _name(genre) != "genre":
            continue
        code = _words(genre).lower()
        family = code.partition("_")[0]
        for subject in _GENRES.get(code) or _GENRES.get(family, []):
            if subject not in subjects:
                subjects.append(subject)
    return subjects


# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------

# What the bodies that hold notes are called. A second body of another
# name, or of none, is more of the book.
_NOTES = {"notes", "comments", "footnotes", "примечания", "комментарии"}

# Sections this long on average, some two printed pages, are chapters:
# each gets a file, and with it a page of its own. Shorter ones — scenes,
# recipes, poems — run on in the section they are in.
CHAPTER_CHARS = 3000
# A file longer than this is cut, where there is a section to cut it at.
FILE_CHARS = 200_000


@dataclass
class _Piece:
    """A section as it goes into a file: all of it, or only what it opens
    with (a title, an epigraph) when the sections in it have files of their
    own. A body is one too: what it opens with is the book's title page."""

    section: etree._Element
    level: int
    whole: bool = True

    def elements(self) -> Iterator[etree._Element]:
        yield self.section
        for child in self.section:
            if self.whole or _name(child) != "section":
                yield from child.iter()


@dataclass
class _File:
    name: str
    notes: bool = False
    pieces: list[_Piece] = field(default_factory=list)
    chars: int = 0


def _bodies(book: etree._Element) -> tuple[list[etree._Element], list[etree._Element]]:
    """The bodies that are the book, and those that are its notes."""
    texts: list[etree._Element] = []
    notes: list[etree._Element] = []
    for body in book.iterchildren("{*}body"):
        if not texts or body.get("name", "").strip().lower() not in _NOTES:
            texts.append(body)
        elif any(_words(child) for child in body if _name(child) != "title"):
            notes.append(body)
    return texts, notes


def _lay_out(texts: list[etree._Element], notes: list[etree._Element]) -> list[_File]:
    """What goes into which file: the book, then each body of notes."""
    files: list[_File] = []
    for body in texts:
        _divide(body, files)
    if not files:
        raise Fb2Error(errors.FB2_EMPTY)
    for body in notes:
        files.append(_File(_file_name(files), notes=True, pieces=[_Piece(body, 1)]))
    return files


def _file_name(files: list[_File]) -> str:
    return f"{len(files) + 1:04d}.xhtml"


def _divide(body: etree._Element, files: list[_File]) -> None:
    """Add the files of one body: one for each section at the top, and one
    for each chapter in those that are parts rather than chapters."""
    _regroup(body)
    chars: dict[etree._Element, int] = {}
    _measure(body, chars)
    due = True  # the next piece starts a file

    def add(piece: _Piece, length: int) -> None:
        nonlocal due
        if not any(_name(el) == "image" or _says(el) for el in piece.elements()):
            return
        if due or files[-1].chars + length > FILE_CHARS:
            files.append(_File(_file_name(files)))
        due = False
        files[-1].pieces.append(piece)
        files[-1].chars += length

    def place(section: etree._Element, level: int) -> None:
        nonlocal due
        inner = _sections(section)
        titled = {s for s in inner if _words(_find(s, "title"))}
        chapters = sum(chars[s] for s in titled) >= CHAPTER_CHARS * (len(titled) or 1)
        if not inner or not (chapters or chars[section] > FILE_CHARS):
            add(_Piece(section, level), chars[section])
            return
        opening = chars[section] - sum(chars[s] for s in inner)
        add(_Piece(section, level, whole=False), opening)
        for child in inner:
            due = due or (chapters and child in titled)
            place(child, level + 1)

    tops = _sections(body)
    opening = chars[body] - sum(chars[s] for s in tops)
    add(_Piece(body, 1, whole=False), opening)
    for section in tops:
        due = True
        place(section, 1)


def _says(el: etree._Element) -> bool:
    return bool((el.text or "").strip() or (el.tail or "").strip())


def _regroup(body: etree._Element) -> None:
    """Give sections the shape the format means them to have: what they
    open with, then either text or sections. Text after an inner section
    goes into a section of its own. So does, in one too long for a file
    and with no sections in it, each part that a subtitle begins."""
    for section in [body, *body.iter("{*}section")]:
        flat = not _sections(section)
        if flat and sum(map(len, section.itertext())) <= FILE_CHARS:
            continue
        opening, group = True, None
        for child in list(section):
            if _name(child) == "section":
                opening, group = False, None
                if (child.tail or "").strip():
                    group = etree.Element("section")
                    group.text, child.tail = child.tail, None
                    child.addnext(group)
                continue
            if flat and _name(child) == "subtitle":
                opening, group = False, None
            if not opening and group is None:
                group = etree.Element("section")
                child.addprevious(group)
            if group is not None:
                group.append(child)


def _measure(section: etree._Element, chars: dict[etree._Element, int]) -> int:
    """Count the characters of a section, and of every one inside it."""
    chars[section] = sum(
        _measure(child, chars)
        if _name(child) == "section"
        else sum(map(len, child.itertext()))
        for child in section
    )
    return chars[section]


# --------------------------------------------------------------------------
# Links
# --------------------------------------------------------------------------


@dataclass
class _Links:
    """What the links of the book come to. Settled before any of it is
    written: a link may lead to a later file, and a note leads back to an
    earlier one."""

    ids: dict[etree._Element, str] = field(default_factory=dict)
    # Where each <a> leads.
    hrefs: dict[etree._Element, str] = field(default_factory=dict)
    # Those of them that are the marks of notes.
    marks: set[etree._Element] = field(default_factory=set)
    # From a note back to the first mark that refers to it.
    backs: dict[etree._Element, str] = field(default_factory=dict)
    # Where each file, and each section with a title, begins.
    places: dict[etree._Element, str] = field(default_factory=dict)

    def address(self, file: _File, el: etree._Element) -> str:
        """The address of an element, which gets an id for it."""
        return f"{file.name}#{self.ids.setdefault(el, f'id{len(self.ids) + 1}')}"


def _settle_links(files: list[_File]) -> _Links:
    links = _Links()
    targets: dict[str, tuple[_File, etree._Element]] = {}
    anchors: list[tuple[_File, etree._Element]] = []
    for file in files:
        links.places[file.pieces[0].section] = file.name
        for piece in file.pieces:
            for el in piece.elements():
                if key := el.get("id"):
                    targets.setdefault(key, (file, el))
                if _name(el) == "a":
                    anchors.append((file, el))
                elif (
                    _name(el) == "section"
                    and el not in links.places
                    and _words(_find(el, "title"))
                ):
                    links.places[el] = links.address(file, el)
    for file, anchor in anchors:
        href = _href(anchor)
        target = targets.get(href.removeprefix("#"))
        if target is None:
            if outside := _outside_link(href):
                links.hrefs[anchor] = outside
            continue
        there, el = target
        links.hrefs[anchor] = links.address(there, el)
        if there.notes or anchor.get("type") == "note":
            links.marks.add(anchor)
            if el not in links.backs:
                links.backs[el] = links.address(file, anchor)
    return links


def _outside_link(href: str) -> str | None:
    """A link out of the book, if it is of a kind a reader may follow."""
    if not re.match(r"(?:https?|ftp)://[^/\s]|mailto:\S", href, re.IGNORECASE):
        return None
    return quote(href, safe="%/:=&?~#+!$,;'@()*")


# --------------------------------------------------------------------------
# Contents
# --------------------------------------------------------------------------


@dataclass
class _Entry:
    """A line in the table of contents."""

    label: str
    href: str
    inner: list[_Entry] = field(default_factory=list)


def _contents(
    texts: list[etree._Element],
    notes: list[etree._Element],
    links: _Links,
    info: _Info,
) -> list[_Entry]:
    entries: list[_Entry] = []
    for body in texts:
        if label := _label(_find(body, "title"), links):
            entries.append(_Entry(label, links.places[body]))
        entries += _section_entries(_sections(body), links)
    for body in notes:
        groups = [
            _Entry(_label(_find(group, "title"), links), links.places[group])
            for group in _note_groups(body)
        ]
        label = _label(_find(body, "title"), links)
        if label or not groups:
            label = label or info.notes_heading
            groups = [_Entry(label, links.places[body], groups)]
        entries += groups
    return entries or [_Entry(info.title, next(iter(links.places.values())))]


def _section_entries(sections: list[etree._Element], links: _Links) -> list[_Entry]:
    """The sections that have a title, nested as they are. What is inside
    one that has none moves up to its place."""
    entries: list[_Entry] = []
    for section in sections:
        inner = _section_entries(_sections(section), links)
        if label := _label(_find(section, "title"), links):
            entries.append(_Entry(label, links.places[section], inner))
        else:
            entries += inner
    return entries


def _note_groups(body: etree._Element) -> list[etree._Element]:
    """The sections of a notes body that are no notes but have several in
    them: some files keep notes and comments apart that way."""
    return [
        section
        for section in _sections(body)
        if len(_sections(section)) > 1 and _words(_find(section, "title"))
    ]


def _label(title: etree._Element, links: _Links) -> str:
    """A title on one line, without the marks of its notes."""

    def read(el: etree._Element) -> str:
        text = el.text or ""
        for child in el:
            if child not in links.marks:
                text += read(child)
            # (Its paragraphs need not have anything between them.)
            text += " " if _name(child) == "p" else ""
            text += child.tail or ""
        return text

    return " ".join(read(title).split())


# --------------------------------------------------------------------------
# Pictures
# --------------------------------------------------------------------------

# Kept as they are, by what Pillow finds them to be. (MPO is a JPEG with a
# second one in it, as some cameras write them.)
_FORMATS = {
    "JPEG": ("jpg", "image/jpeg"),
    "MPO": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "GIF": ("gif", "image/gif"),
}


class _Pictures:
    """The pictures of the book. Each is decoded, and written to the EPUB,
    when something first shows it."""

    def __init__(
        self,
        data: bytes,
        places: list[slice],
        book: etree._Element,
        epub: zipfile.ZipFile,
    ) -> None:
        self._data = data
        self._places = {
            el.get("id"): places[int(el.get(_NUMBER))]
            for el in book.iter("{*}binary")
            if el.get(_NUMBER)
        }
        self._epub = epub
        self._hrefs: dict[str, str | None] = {}
        # What has been written: (href, media type).
        self.written: list[tuple[str, str]] = []

    def href(self, image: etree._Element) -> str | None:
        """The file an <image> shows. None when the book has no such
        picture, or it cannot be read."""
        key = _href(image).removeprefix("#")
        if key not in self._hrefs:
            self._hrefs[key] = self._write(key) if key in self._places else None
        return self._hrefs[key]

    def _write(self, key: str) -> str | None:
        picture = _from_base64(self._data[self._places[key]])
        try:
            with Image.open(io.BytesIO(picture), formats=["JPEG", "PNG", "GIF"]) as im:
                extension, media_type = _FORMATS[im.format or ""]
        # (Pillow says in many ways that a file is no picture, or one of a
        # size nobody could show.)
        except Exception:
            return None
        href = f"images/{len(self.written) + 1:04d}.{extension}"
        self._epub.writestr(f"OEBPS/{href}", picture, zipfile.ZIP_STORED)
        self.written.append((href, media_type))
        return href


def _from_base64(data: bytes) -> bytes:
    """What the base64 decodes to, whatever strays into it or is cut off."""
    data = re.sub(rb"[^A-Za-z0-9+/]", b"", data)
    if len(data) % 4 == 1:
        data = data[:-1]
    return base64.b64decode(data + b"=" * (-len(data) % 4))


# --------------------------------------------------------------------------
# Text
# --------------------------------------------------------------------------

_XHTML_NS = "http://www.w3.org/1999/xhtml"
_EPUB_NS = "http://www.idpf.org/2007/ops"
_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
_EPUB_TYPE = f"{{{_EPUB_NS}}}type"
_X = f"{{{_XHTML_NS}}}"

_INLINE = {
    "strong": "strong",
    "emphasis": "em",
    "strikethrough": "s",
    "sub": "sub",
    "sup": "sup",
    "code": "code",
    "style": "span",
    "b": "strong",
    "i": "em",
}
# Lines of text, and the class each gets.
_LINES = {
    "p": None,
    "empty-line": None,
    "v": "verse",
    "subtitle": "subtitle",
    "text-author": "text-author",
    "date": "text-author",
}
_CONTAINERS = {
    "epigraph": ("blockquote", "epigraph"),
    "cite": ("blockquote", "cite"),
    "annotation": ("div", "annotation"),
    "poem": ("div", "poem"),
    "stanza": ("div", "stanza"),
}
# A line break after each of these keeps their texts apart for whoever
# reads them without the markup.
_BLOCKS = frozenset(
    """head section aside blockquote div p h1 h2 h3 h4 h5 h6 figure figcaption
    table tr td th""".split()
)

# Structure only: typeface, size, colour and justification are the
# reader's. (Headings do get sizes, relative to the text: a browser's own
# make the lowest smaller than it.)
_CSS = """\
h1, h2, h3, h4, h5, h6 { text-align: center; line-height: 1.3; margin: 1.5em 0 1em; page-break-after: avoid; }
h1 { font-size: 1.4em; }
h2 { font-size: 1.2em; }
h3 { font-size: 1.1em; }
h4, h5, h6 { font-size: 1em; }
section + section { margin-top: 2em; }
p { margin: 0; text-indent: 1.5em; }
.subtitle { text-align: center; text-indent: 0; font-weight: bold; margin: 1em 0; page-break-after: avoid; }
.epigraph { margin: 1em 0 1em 30%; }
.cite, .annotation, .poem { margin: 1em 0 1em 2em; }
.text-author { text-align: right; text-indent: 0; margin: 0.3em 0; }
.stanza { margin: 0 0 1em; }
.verse { margin: 0 0 0 1.5em; text-indent: -1.5em; }
figure { margin: 1em 0; text-align: center; }
img { max-width: 100%; }
table { border-collapse: collapse; margin: 1em auto; }
th, td { border: 1px solid; padding: 0.3em 0.5em; text-align: left; vertical-align: top; }
td p, th p { text-indent: 0; }
code { white-space: pre-wrap; }
.noteref { vertical-align: super; font-size: 0.75em; line-height: 0; }
.noteref sup, sup .noteref { vertical-align: baseline; font-size: 1em; }
.note { margin: 0 0 0.8em; }
.note > p { text-indent: 0; }
"""


def _add(
    out: etree._Element, tag: str, kind: str | None = None, **attributes: str
) -> etree._Element:
    el = etree.SubElement(out, _X + tag, attributes)
    if kind:
        el.set("class", kind)
    if tag in _BLOCKS:
        el.tail = "\n"
    return el


def _last(el: etree._Element) -> etree._Element | None:
    """The last child. (Asking for ``len(el)`` first counts them all.)"""
    return next(el.iterchildren(reversed=True), None)


class _Text:
    """Writes the text of the book as XHTML."""

    def __init__(self, links: _Links, pictures: _Pictures, info: _Info) -> None:
        self._links = links
        self._pictures = pictures
        self._info = info
        self._in_notes = False
        # Text on its way to one place: at the start of an element, or after
        # its last child. It is put there in one go. (Each time lxml is given
        # a text it takes a copy: with a thousand pieces, a thousand times.)
        self._out: etree._Element | None = None
        self._after: etree._Element | None = None
        self._pieces: list[str] = []
        self._blank = True  # nothing but blanks there so far

    def _write(
        self, out: etree._Element, text: str | None, as_typed: bool = False
    ) -> None:
        """Add text at the end of an element. The line breaks and runs of
        blanks in a file are how it was typed, not what it says; in code they
        are."""
        if not text:
            return
        if not as_typed:
            text = re.sub(r"[ \t\r\n]+", " ", text)
        last = _last(out)
        if out is not self._out or last is not self._after:
            self._put_text()
            self._out, self._after = out, last
            there = out.text if last is None else last.tail
            self._blank = not (there or "").strip()
        self._pieces.append(text)
        self._blank = self._blank and not text.strip()

    def _put_text(self) -> None:
        """Put the text that is on its way in its place."""
        text = "".join(self._pieces)
        self._pieces.clear()
        if not text or self._out is None:
            return
        if self._after is None:
            self._out.text = (self._out.text or "") + text
        else:
            self._after.tail = (self._after.tail or "") + text

    def _starts_with_text(self, el: etree._Element) -> bool:
        if el is self._out and self._after is None:
            return not self._blank
        return bool((el.text or "").strip())

    def page(self, file: _File) -> bytes:
        language = self._info.language
        html = etree.Element(
            _X + "html",
            {_XML_LANG: language, "lang": language},
            nsmap={None: _XHTML_NS, "epub": _EPUB_NS},
        )
        if self._info.right_to_left:
            html.set("dir", "rtl")
        titles = (_find(piece.section, "title") for piece in file.pieces)
        labels = (_label(title, self._links) for title in titles)
        head = _add(html, "head")
        _add(head, "meta", charset="utf-8")
        _add(head, "title").text = next(filter(None, labels), self._info.title)
        _add(head, "link", rel="stylesheet", type="text/css", href="../style.css")
        body = _add(html, "body")
        self._in_notes = file.notes
        for piece in file.pieces:
            if file.notes:
                self._notes(piece.section, body)
            else:
                self._section(piece.section, body, piece.level, piece.whole)
        self._put_text()
        return etree.tostring(
            html, encoding="utf-8", xml_declaration=True, doctype="<!DOCTYPE html>"
        )

    def _put(
        self,
        source: etree._Element,
        out: etree._Element,
        tag: str,
        kind: str | None = None,
        **attributes: str,
    ) -> etree._Element:
        """The element that stands for one of the book's: with the id that
        links find it by, and the language it says it is in."""
        el = _add(out, tag, kind, **attributes)
        if source in self._links.ids:
            el.set("id", self._links.ids[source])
        if language := _language(source.get(_XML_LANG, "")):
            el.set(_XML_LANG, language)
            el.set("lang", language)
        return el

    # Blocks

    def _section(
        self,
        source: etree._Element,
        out: etree._Element,
        level: int,
        whole: bool = True,
    ) -> None:
        # (In a body of notes, a section with sections inside only groups
        # them, unless a mark refers to it.)
        if self._in_notes and (source in self._links.backs or not _sections(source)):
            self._note(source, out)
        else:
            self._blocks(source, self._put(source, out, "section"), level, whole)

    def _blocks(
        self,
        source: etree._Element,
        out: etree._Element,
        level: int = 0,
        whole: bool = True,
    ) -> None:
        """What a section, a cite or another container holds. ``level`` is
        that of its title among the headings; 0, and the title is none."""
        stray = self._stray(source.text, out, None)
        for child in source:
            name = _name(child)
            if name in _INLINE or name == "a":
                if stray is None:
                    stray = _add(out, "p")
                self._inline_element(child, stray)
            else:
                stray = None
                if name == "section":
                    if whole:
                        self._section(child, out, level + 1)
                elif name == "title":
                    self._title(child, out, level)
                elif name in _LINES:
                    self._line(child, out, _LINES[name])
                elif name in _CONTAINERS:
                    tag, kind = _CONTAINERS[name]
                    self._blocks(child, self._put(child, out, tag, kind))
                elif name == "image":
                    self._figure([child], _add(out, "figure"), child.get("title", ""))
                elif name == "table":
                    self._table(child, out)
                else:
                    self._blocks(child, self._put(child, out, "div"))
            stray = self._stray(child.tail, out, stray)

    def _stray(
        self, text: str | None, out: etree._Element, line: etree._Element | None
    ) -> etree._Element | None:
        """Text that stands in no paragraph gets one, shared with the
        inline markup next to it."""
        if text and text.strip():
            if line is None:
                line = _add(out, "p")
            self._write(line, text)
        return line

    def _title(self, source: etree._Element, out: etree._Element, level: int) -> None:
        if _words(source) or _shows_pictures(source):
            tag, kind = (f"h{min(level, 6)}", None) if level else ("p", "subtitle")
            self._inline(source, self._put(source, out, tag, kind))

    def _line(
        self, source: etree._Element, out: etree._Element, kind: str | None
    ) -> None:
        if _words(source):
            line = self._put(source, out, "p", kind)
            self._inline(source, line)
            if source in self._links.backs:
                self._write(line, " ")
                line.append(self._way_back(source))
        elif _shows_pictures(source):
            # Alone in its paragraph, a picture is an illustration.
            images = list(source.iter("{*}image"))
            self._figure(images, self._put(source, out, "figure"))
        else:
            _add(self._put(source, out, "p"), "br")

    def _figure(
        self, images: list[etree._Element], figure: etree._Element, caption: str = ""
    ) -> None:
        for image in images:
            self._image(image, figure)
        if _last(figure) is None:
            figure.getparent().remove(figure)
        elif caption.strip():
            self._write(_add(figure, "figcaption"), caption)

    def _table(self, source: etree._Element, out: etree._Element) -> None:
        table = self._put(source, out, "table")
        for row in source.iter("{*}tr"):
            line = self._put(row, table, "tr")
            for cell in row:
                if _name(cell) in ("td", "th"):
                    self._cell(cell, line, row.get("align", ""))

    def _cell(self, source: etree._Element, row: etree._Element, align: str) -> None:
        cell = self._put(source, row, _name(source))
        for span in ("colspan", "rowspan"):
            if re.fullmatch(r"[1-9]\d{0,2}", source.get(span, "")):
                cell.set(span, source.get(span))
        style = []
        if (align := source.get("align", align).lower()) in ("center", "right"):
            style.append(f"text-align: {align}")
        if (valign := source.get("valign", "").lower()) in ("middle", "bottom"):
            style.append(f"vertical-align: {valign}")
        if style:
            cell.set("style", "; ".join(style))
        if any(_name(child) in _LINES for child in source):
            self._blocks(source, cell)
        else:
            self._inline(source, cell)

    # Notes

    def _notes(self, source: etree._Element, out: etree._Element) -> None:
        """A body of notes, with a heading if it has none of its own."""
        notes = self._put(source, out, "section", role="doc-endnotes")
        notes.set(_EPUB_TYPE, "endnotes")
        if not _words(_find(source, "title")) and not _note_groups(source):
            _add(notes, "h1").text = self._info.notes_heading
        self._blocks(source, notes, level=1)

    def _note(self, source: etree._Element, out: etree._Element) -> None:
        """One note. Its number stands at the head of its first line, and
        leads back to the text."""
        note = self._put(source, out, "aside", "note", role="doc-footnote")
        note.set(_EPUB_TYPE, "footnote")
        title = _find(source, "title")
        number = _label(title, self._links)
        if number:
            title.clear(keep_tail=True)
        self._blocks(source, note)
        if source in self._links.backs:
            head = self._way_back(source, number)
        elif number:
            head = etree.Element(_X + "span")
            head.text = number
        else:
            return
        self._put_text()
        line = next(note.iterchildren(), None)
        if line is None or line.tag != _X + "p" or line.get("class"):
            line = _add(note, "p")
            note.insert(0, line)
        head.tail, line.text = f" {line.text or ''}", None
        line.insert(0, head)

    def _way_back(self, note: etree._Element, number: str = "") -> etree._Element:
        """The link from a note to where it is referred to."""
        back = etree.Element(
            _X + "a", href=self._links.backs[note], role="doc-backlink"
        )
        back.set(_EPUB_TYPE, "backlink")
        # (The second character asks for the arrow as text, not an emoji.)
        back.text = number or "↩\ufe0e"
        return back

    # Lines

    def _plain(self, source: etree._Element, out: etree._Element) -> etree._Element:
        """Where the text of an element goes that has no tag here: a span
        if something links to it, else what it stands in."""
        return self._put(source, out, "span") if source in self._links.ids else out

    def _inline(
        self, source: etree._Element, out: etree._Element, as_typed: bool = False
    ) -> None:
        """Text with its inline markup."""
        self._write(out, source.text, as_typed)
        for child in source:
            self._inline_element(child, out, as_typed)
            # (Blanks between the paragraphs of a title are no text.)
            if _name(child) not in _LINES or (child.tail or "").strip():
                self._write(out, child.tail, as_typed)

    def _inline_element(
        self, source: etree._Element, out: etree._Element, as_typed: bool = False
    ) -> None:
        name = _name(source)
        if name == "image":
            self._image(source, out)
        elif name in ("empty-line", "br"):
            _add(out, "br")
        elif name == "a":
            self._link(source, out, as_typed)
        elif name in _INLINE:
            el = self._put(source, out, _INLINE[name])
            self._inline(source, el, as_typed or name == "code")
        else:
            # A paragraph inside a line, as in every title: a new line.
            block = name in _NAMES and name not in _INLINE_NAMES
            if block and (_last(out) is not None or self._starts_with_text(out)):
                _add(out, "br").tail = " "
            self._inline(source, self._plain(source, out), as_typed)

    def _image(self, source: etree._Element, out: etree._Element) -> None:
        if href := self._pictures.href(source):
            self._put(source, out, "img", src=f"../{href}", alt=source.get("alt", ""))
        else:
            self._plain(source, out)

    def _link(
        self, source: etree._Element, out: etree._Element, as_typed: bool
    ) -> None:
        href = self._links.hrefs.get(source)
        in_link = out.tag == _X + "a" or any(
            outer.tag == _X + "a" for outer in out.iterancestors()
        )
        if href is None or in_link:
            self._inline(source, self._plain(source, out), as_typed)
            return
        link = self._put(source, out, "a", href=href)
        if source in self._links.marks:
            link.set("class", "noteref")
            link.set("role", "doc-noteref")
            link.set(_EPUB_TYPE, "noteref")
        self._inline(source, link, as_typed)


# --------------------------------------------------------------------------
# The package
# --------------------------------------------------------------------------

_CONTAINER = """\
<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""


def _package(
    info: _Info,
    uid: str,
    files: list[_File],
    pictures: list[tuple[str, str]],
    cover: str | None,
) -> str:
    """The package document: what the book is, and what it is made of."""
    modified = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    metadata = [
        f'<dc:identifier id="uid">{uid}</dc:identifier>',
        f"<dc:title>{escape(info.title)}</dc:title>",
        f"<dc:language>{info.language}</dc:language>",
        f'<meta property="dcterms:modified">{modified}</meta>',
    ]
    metadata += [f"<dc:creator>{escape(name)}</dc:creator>" for name in info.authors]
    for i, name in enumerate(info.translators, start=1):
        metadata += [
            f'<dc:contributor id="translator{i}">{escape(name)}</dc:contributor>',
            f'<meta refines="#translator{i}" property="role" '
            'scheme="marc:relators">trl</meta>',
        ]
    for tag, value in (
        ("publisher", info.publisher),
        ("date", info.published),
        ("identifier", info.isbn),
        ("description", info.description),
    ):
        if value:
            metadata.append(f"<dc:{tag}>{escape(value)}</dc:{tag}>")
    metadata += [f"<dc:subject>{escape(s)}</dc:subject>" for s in info.subjects]
    if info.series:
        metadata.append(
            f'<meta name="calibre:series" content={quoteattr(info.series)}/>'
        )
        if info.series_number:
            metadata.append(
                f'<meta name="calibre:series_index" content="{info.series_number}"/>'
            )
    if cover:
        metadata.append('<meta name="cover" content="cover-image"/>')

    manifest = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="style.css" media-type="text/css"/>',
    ]
    spine = []
    for i, file in enumerate(files, start=1):
        manifest.append(
            f'<item id="s{i:04d}" href="text/{file.name}" '
            'media-type="application/xhtml+xml"/>'
        )
        # Notes are read where they are referred to: the book ends with its
        # text, not with them.
        linear = ' linear="no"' if file.notes else ""
        spine.append(f'<itemref idref="s{i:04d}"{linear}/>')
    for i, (href, media_type) in enumerate(pictures, start=1):
        item_id, properties = f"img{i:04d}", ""
        if href == cover:
            item_id, properties = "cover-image", ' properties="cover-image"'
        manifest.append(
            f'<item id="{item_id}" href="{href}" media-type="{media_type}"{properties}/>'
        )
    direction = ' page-progression-direction="rtl"' if info.right_to_left else ""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
        f'unique-identifier="uid" xml:lang="{info.language}">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n    '
        + "\n    ".join(metadata)
        + "\n  </metadata>\n  <manifest>\n    "
        + "\n    ".join(manifest)
        + f'\n  </manifest>\n  <spine toc="ncx"{direction}>\n    '
        + "\n    ".join(spine)
        + "\n  </spine>\n</package>\n"
    )


def _nav(info: _Info, contents: list[_Entry]) -> str:
    def items(entries: list[_Entry]) -> str:
        return "<ol>\n" + "".join(map(item, entries)) + "</ol>\n"

    def item(entry: _Entry) -> str:
        inner = "\n" + items(entry.inner) if entry.inner else ""
        return (
            f'<li><a href="text/{entry.href}">{escape(entry.label)}</a>{inner}</li>\n'
        )

    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        f'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{info.language}">\n'
        f"<head>\n<title>{escape(info.title)}</title>\n</head>\n<body>\n"
        '<nav epub:type="toc" id="toc">\n<h1>Contents</h1>\n'
        f"{items(contents)}</nav>\n</body>\n</html>\n"
    )


def _ncx(info: _Info, uid: str, contents: list[_Entry]) -> str:
    """The same for e-readers that know EPUB 2 only."""
    count = 0

    def point(entry: _Entry) -> str:
        nonlocal count
        count += 1
        return (
            f'<navPoint id="np{count}" playOrder="{count}">'
            f"<navLabel><text>{escape(entry.label)}</text></navLabel>"
            f'<content src="text/{entry.href}"/>\n'
            + "".join(map(point, entry.inner))
            + "</navPoint>\n"
        )

    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        f'<head>\n<meta name="dtb:uid" content="{uid}"/>\n</head>\n'
        f"<docTitle><text>{escape(info.title)}</text></docTitle>\n"
        f"<navMap>\n{''.join(map(point, contents))}</navMap>\n</ncx>\n"
    )


def convert_fb2_to_epub(src_path: str, out_path: str, title_hint: str) -> None:
    """Write the EPUB for the FB2 at ``src_path``, zipped or not, to
    ``out_path``. Raises Fb2Error for a file that is no book."""
    data = _utf16_as_utf8(_read_file(src_path))
    markup, places = _cut_out_pictures(data)
    book = _parse(_decode(markup))
    info = _read_info(book, title_hint)
    texts, notes = _bodies(book)
    files = _lay_out(texts, notes)
    links = _settle_links(files)

    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as epub:
        epub.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        epub.writestr("META-INF/container.xml", _CONTAINER)
        epub.writestr("OEBPS/style.css", _CSS)
        pictures = _Pictures(data, places, book, epub)
        coverpage = _find(book, "description", "title-info", "coverpage")
        cover = next(filter(None, map(pictures.href, coverpage)), None)
        text = _Text(links, pictures, info)
        for file in files:
            epub.writestr(f"OEBPS/text/{file.name}", text.page(file))
        contents = _contents(texts, notes, links, info)
        uid = f"urn:uuid:{uuid.uuid4()}"
        epub.writestr("OEBPS/nav.xhtml", _nav(info, contents))
        epub.writestr("OEBPS/toc.ncx", _ncx(info, uid, contents))
        epub.writestr(
            "OEBPS/content.opf", _package(info, uid, files, pictures.written, cover)
        )
