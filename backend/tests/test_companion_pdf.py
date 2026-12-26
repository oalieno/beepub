"""What the reading companion is told of a PDF: its pages, up to the one the
reader is on."""

from app.services.companion import MAX_CURRENT_SECTION_CHARS, _pages_context


def test_the_pages_up_to_the_one_being_read_in_order():
    pages = [(5, "Six."), (4, "Five."), (2, "Three."), (1, "Two.")]
    assert _pages_context(pages, 4) == (
        "THE BOOK'S PAGES UP TO PAGE 5, WHICH THE USER IS ON:\n\n"
        "[Page 2]\nTwo.\n\n[Page 3]\nThree.\n\n[Page 5]\nFive."
    )


def test_what_is_nearest_is_kept():
    page = "a" * 4999
    pages = [(9, "Now. " + page), (8, "Before. " + page), (7, "Far. " + page + "end")]
    context = _pages_context(pages, 9)
    assert MAX_CURRENT_SECTION_CHARS < len(context) < MAX_CURRENT_SECTION_CHARS + 200
    assert "[Page 10]\nNow. " in context
    assert "[Page 9]\nBefore. " in context
    # (The page there is only some room for is cut at its beginning.)
    assert "[Page 8]\n…a" in context
    assert "aend\n" in context
    assert "Far" not in context


def test_a_page_with_more_than_fits_is_cut_at_its_end():
    context = _pages_context([(3, "Start. " + "a" * 50_000), (2, "Before.")], 3)
    assert "Start." in context
    assert "Before." not in context
    assert len(context) < MAX_CURRENT_SECTION_CHARS + 200


def test_nothing_up_to_here():
    assert _pages_context([(6, "Seven.")], 2) == ""
