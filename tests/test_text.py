from gh_desk_widget.app import shorten, wrap


def test_shorten_keeps_text_that_fits():
    assert shorten("abcde", len, 5) == "abcde"
    assert shorten("abcdef", len, 5) == "abcd\u2026"


def test_wrap_breaks_between_words_and_cuts_the_last_line():
    assert wrap("one two three", len, 7, 2) == "one two\nthree"
    assert wrap("one two three four", len, 7, 2) == "one two\nthree\u2026"
    assert wrap("unbreakable word", len, 6, 2) == "unbre\u2026\nword"
