"""The copy a PDF is read from: the same to look at, and laid out so that
little of it has to be fetched."""

import io
import os
import time

import pikepdf
import pypdfium2
import pytest
from pikepdf import Array, Dictionary, Name

from app.services import pdf_reading
from app.services.pdf_reading import (
    make_reading_copy,
    mark_read,
    remove_unread_copies,
)
from tests.factories.pdf import PdfPage, build_pdf


def _copy(tmp_path, data: bytes) -> bytes:
    source, out = tmp_path / "book.pdf", tmp_path / "book.reading.pdf"
    source.write_bytes(data)
    make_reading_copy(str(source), str(out))
    assert source.read_bytes() == data
    assert sorted(p.name for p in tmp_path.iterdir()) == [source.name, out.name]
    return out.read_bytes()


def _pages(data: bytes) -> list[tuple]:
    pdf = pypdfium2.PdfDocument(data)
    return [(page.get_size(), page.get_textpage().get_text_range()) for page in pdf]


def test_it_has_the_same_pages(tmp_path):
    """(More of them than fit in one stream of records.)"""
    data = build_pdf(
        [PdfPage([f"Page {n} of the log"], size=(400 + n, 600)) for n in range(450)]
        + [PdfPage(["Turned"], rotate=90), PdfPage(["Cut"], crop=(10, 20, 300, 400))]
    )
    copy = _copy(tmp_path, data)
    assert _pages(copy) == _pages(data)


def test_the_records_of_the_pages_are_at_the_end(tmp_path):
    """Whatever is between them in the original."""
    drawing = b"%" + bytes(range(65, 91)) * 4000 + b"\n"
    pages = [PdfPage(content=drawing + b"%%%d" % n) for n in range(60)]
    copy = _copy(tmp_path, build_pdf(pages))
    # Without the end, the pages are gone; and the end is small.
    end = copy.rindex(b"%%EOF", 0, len(copy) - 10)
    assert len(copy) - end < 8000
    with pikepdf.open(io.BytesIO(copy)) as pdf:
        streams = {
            number: obj
            for number in range(1, int(pdf.trailer.Size))
            if isinstance(obj := pdf.get_object(number, 0), pikepdf.Stream)
            and obj.get("/Type") == "/ObjStm"
        }
        head = streams[max(streams)].read_bytes().split(b"\n", 1)[0].split()
        gathered = {int(number) for number in head[::2]}
        assert {page.obj.objgen[0] for page in pdf.pages} <= gathered


def test_a_page_refers_only_to_what_it_shows(tmp_path):
    with pikepdf.open(io.BytesIO(build_pdf([PdfPage()] * 3))) as pdf:
        pictures = Dictionary()
        for n in range(3):
            picture = pdf.make_stream(bytes([n * 80]) * 300)
            for key, value in {
                "/Type": Name.XObject,
                "/Subtype": Name.Image,
                "/Width": 10,
                "/Height": 10,
                "/ColorSpace": Name.DeviceRGB,
                "/BitsPerComponent": 8,
            }.items():
                picture[key] = value
            pictures[f"/Im{n}"] = picture
        shared = pdf.make_indirect(Dictionary(XObject=pictures))
        for n, page in enumerate(pdf.pages):
            page.obj.Resources = shared
            page.obj.Contents = pdf.make_stream(b"100 0 0 100 0 0 cm /Im%d Do" % n)
        data = io.BytesIO()
        pdf.save(data)
    copy = _copy(tmp_path, data.getvalue())
    with pikepdf.open(io.BytesIO(copy)) as pdf:
        assert [list(page.resources.XObject.keys()) for page in pdf.pages] == [
            ["/Im0"],
            ["/Im1"],
            ["/Im2"],
        ]


def test_a_field_on_every_page_becomes_part_of_the_page(tmp_path):
    with pikepdf.open(io.BytesIO(build_pdf([PdfPage(["Text"])] * 3))) as pdf:
        field = pdf.make_indirect(Dictionary(FT=Name.Tx, T="owner", Kids=Array()))
        for page in pdf.pages:
            look = pdf.make_stream(b"0 0 1 rg 0 0 50 20 re f")
            look.Type, look.Subtype = Name.XObject, Name.Form
            look.BBox = Array([0, 0, 50, 20])
            widget = pdf.make_indirect(
                Dictionary(
                    Type=Name.Annot,
                    Subtype=Name.Widget,
                    Rect=Array([20, 20, 70, 40]),
                    F=4,
                    Parent=field,
                    AP=Dictionary(N=look),
                )
            )
            field.Kids.append(widget)
            page.obj.Annots = Array([widget])
        pdf.Root.AcroForm = Dictionary(Fields=Array([field]))
        data = io.BytesIO()
        pdf.save(data)
    copy = _copy(tmp_path, data.getvalue())
    with pikepdf.open(io.BytesIO(copy)) as pdf:
        assert "/AcroForm" not in pdf.Root
        assert not any(len(page.obj.get("/Annots", [])) for page in pdf.pages)
    for page in pypdfium2.PdfDocument(copy):
        picture = page.render(may_draw_forms=False).to_pil().convert("RGB")
        assert picture.getpixel((45, picture.height - 30)) == (0, 0, 255)


def test_restrictions_stay(tmp_path):
    copy = _copy(tmp_path, build_pdf([PdfPage(["Text"])] * 2, password=""))
    assert len(_pages(copy)) == 2
    with pikepdf.open(io.BytesIO(copy)) as pdf:
        assert pdf.is_encrypted


@pytest.mark.parametrize(
    "data",
    [b"", b"no PDF", build_pdf(password="dusk")],
    ids=["empty", "text", "locked"],
)
def test_one_that_cannot_be_made_is_empty(tmp_path, data):
    assert _copy(tmp_path, data) == b""


def test_one_that_takes_too_long_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf_reading, "_TIME_LIMIT", 0.01)
    assert _copy(tmp_path, build_pdf()) == b""


def test_made_again_it_is_the_same_file(tmp_path):
    data = build_pdf([PdfPage(["One"]), PdfPage(["Two"])])
    first = _copy(tmp_path, data)
    (tmp_path / "book.reading.pdf").unlink()
    assert _copy(tmp_path, data) == first


def test_copies_nobody_reads_go(tmp_path):
    day = 24 * 3600
    ages = {"old": 8 * day, "read": 8 * day, "new": 2 * day}
    for name, age in ages.items():
        path = tmp_path / f"{name}.reading.pdf"
        path.write_bytes(b"%PDF")
        os.utime(path, (time.time() - age,) * 2)
    book = tmp_path / "old.pdf"
    book.write_bytes(b"%PDF")
    os.utime(book, (0, 0))

    mark_read(str(tmp_path / "read.reading.pdf"))
    assert remove_unread_copies(str(tmp_path)) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "new.reading.pdf",
        "old.pdf",
        "read.reading.pdf",
    ]
