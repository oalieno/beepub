"""Build small FB2 books in memory, the way FB2 editors write them."""

from __future__ import annotations

import base64
import io
import zipfile

from PIL import Image

XLINK = "http://www.w3.org/1999/xlink"

TITLE_INFO = """\
<genre>sf_fantasy</genre>
<author><first-name>Нина</first-name><middle-name>Львовна</middle-name>\
<last-name>Ветрова</last-name></author>
<book-title>Маяк на краю карты</book-title>
<lang>ru</lang>"""

# Long enough for a section to count as a chapter of its own.
LONG_TEXT = "<p>" + "Смотритель зажёг лампу и записал погоду. " * 90 + "</p>"


def picture(fmt: str = "PNG", size: tuple[int, int] = (40, 60)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, "#336699").save(out, fmt)
    return out.getvalue()


def build_fb2(
    body: str,
    *,
    title_info: str = TITLE_INFO,
    publish_info: str = "",
    more: str = "",
    pictures: dict[str, bytes] | None = None,
    encoding: str = "utf-8",
    declared: str | None = "utf-8",
) -> bytes:
    """An FB2 file. ``body`` is the markup of the main body, ``more`` that
    of whatever follows it (other bodies). ``encoding`` is what the bytes
    are in, ``declared`` what the file says, None for no declaration."""
    declaration = f'<?xml version="1.0" encoding="{declared}"?>\n' if declared else ""
    binaries = "".join(
        f'<binary id="{name}" content-type="image/jpeg">'
        f"{base64.encodebytes(data).decode()}</binary>\n"
        for name, data in (pictures or {}).items()
    )
    return (
        f"{declaration}"
        '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" '
        f'xmlns:l="{XLINK}">\n'
        f"<description><title-info>{title_info}</title-info>"
        f"<publish-info>{publish_info}</publish-info></description>\n"
        f"<body>{body}</body>\n{more}{binaries}</FictionBook>\n"
    ).encode(encoding)


def zipped(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return out.getvalue()
