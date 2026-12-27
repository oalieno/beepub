"""Looking for things in a book's markup, well-formed or not."""

import re

import pytest

from app.services.markup import attribute_values, body_of, replace_tags

TAG = re.compile(r"<b\b[^>]*>")
SRC = re.compile(r"\ssrc=[\"']")


@pytest.mark.parametrize(
    ("text", "replaced"),
    [
        ("a<b>c</b>", "a_c</b>"),
        ("<b\n class='x'><b/>字", "__字"),
        ("<b> 1 > 0, <b", "_ 1 > 0, <b"),
        ("<b <b> <b ", "_ <b "),
        ("no tag", "no tag"),
        ("", ""),
    ],
)
def test_replace_tags(text, replaced):
    assert replace_tags(TAG, "_", text) == replaced


@pytest.mark.parametrize(
    ("tag", "values"),
    [
        ('<img src="a.png" alt="">', ["a.png"]),
        ("<img alt=''\n src='圖.png'/>", ["圖.png"]),
        ('<img data-src="a" src="" src="b">', ["", "b"]),
        ('<img src="never closed>', []),
        ("<img>", []),
    ],
)
def test_attribute_values(tag, values):
    end = tag.find(">")
    assert [v[1] for v in attribute_values(SRC, tag, 0, end)] == values


def test_an_attribute_is_looked_for_in_its_tag_only():
    text = '<img src="1 > 0.png"><p src="b">'
    end = text.index(">")
    # The value goes on after the first ">", the search does not.
    assert [v[1] for v in attribute_values(SRC, text, 0, end)] == ["1 > 0.png"]


@pytest.mark.parametrize(
    ("document", "body"),
    [
        ("<html><body>a<p>b</p></body></html>", "a<p>b</p>"),
        ('<BODY\nclass="x">a</Body>', "a"),
        ("<body>a</body>b</body>", "a</body>b"),
        ("<body><body>a</body>", "<body>a"),
        ("<body></body>", ""),
        ("</body><body>a", None),
        ("<body a</body", None),
        ("<p>a</p></body>", None),
    ],
)
def test_body_of(document, body):
    assert body_of(document) == body
