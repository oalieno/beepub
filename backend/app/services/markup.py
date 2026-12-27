"""Finding things in a book's markup, in a time that grows with its length.

Books are not always well-formed, and a tag may have no end. A search for
``<img[^>]*>`` then reads on to the end of the text from every ``<img`` in
it, and nothing else runs in Python until it is through. So a pattern for a
book's text is written to go over each part of it once:

- it asks for no end: ``<img\\b[^>]*`` takes in all that it has read, and
  the search goes on after it;
- or it is only given text in which the end is there (``replace_tags``);
- and what is in a tag is looked for in that tag, with a pattern of its own.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator

# (In books the two quotes are not always the same one.)
_VALUE_RE = re.compile(r"([^\"']*)[\"']")
_BODY_RE = re.compile(r"<body\b", re.IGNORECASE)
_BODY_END_RE = re.compile(r"</body>", re.IGNORECASE)


def attribute_values(
    attribute: re.Pattern[str], text: str, start: int, end: int
) -> Iterator[re.Match[str]]:
    """The values, as group 1, of an attribute in the tag that is at
    ``text[start:end]``. The pattern is of all that comes before a value,
    the quote included. (A value may have a ``>`` in it, and so go on after
    what was taken for the end of the tag.)"""
    for opening in attribute.finditer(text, start, end):
        if value := _VALUE_RE.match(text, opening.end()):
            yield value


def replace_tags(
    tag: re.Pattern[str], replacement: str | Callable[[re.Match[str]], str], text: str
) -> str:
    """``tag.sub``, for a pattern that goes from a ``<`` to the next ``>``:
    whatever comes after the last ``>`` is no tag."""
    head, end, rest = text.rpartition(">")
    return tag.sub(replacement, head + end) + rest


def body_of(document: str) -> str | None:
    """What is between ``<body>`` and the last ``</body>``."""
    body = _BODY_RE.search(document)
    start = document.find(">", body.end()) + 1 if body else 0
    if not start:
        return None
    ends = [end.start() for end in _BODY_END_RE.finditer(document, start)]
    return document[start : ends[-1]] if ends else None
