"""Two gaps left by the HIR-839 fix (HIR-1085).

1. Text holding one real tag and a stray "<" was parsed as HTML, and the parser read
   "<ca. 50 ms …" as an unclosed tag, dropping every word after it.
2. Text whose only tags were ones outside the short formatting list (header, footer, pre,
   hr, img …) was not seen as markup and was stored with its tags visible.
"""

import pytest

from app.html_text import (
    _BLOCK,
    Dropped,
    clean_posting_text,
    has_tag,
    html_to_text,
    html_to_text_counted,
)
from app.sources import arbeitsagentur

MIXED = (
    "**Aufgaben**<br>- Modelle mit Latenz <ca. 50 ms bauen\n\n"
    "**Profil**\n- Python, PyTorch, Kubernetes"
)


def test_real_tag_and_stray_angle_bracket_keeps_every_word():
    out = html_to_text(MIXED)
    assert "Latenz <ca. 50 ms bauen" in out
    assert "Python, PyTorch, Kubernetes" in out
    assert "<br>" not in out


def test_stray_angle_bracket_inside_a_paragraph_is_kept():
    assert html_to_text("<p>Latenz <ca. 50 ms</p><p>Python</p>") == "Latenz <ca. 50 ms\n\nPython"
    assert html_to_text("<p>5 <10 ms, x < 3</p><p>Map<String, Object></p>") == (
        "5 <10 ms, x < 3\n\nMap<String, Object>"
    )


def test_federal_board_posting_with_a_tag_is_stored_whole():
    listing = {"refnr": "R-2", "stellenangebotsTitel": "ML Engineer", "firma": "X"}
    p = arbeitsagentur.parse(listing, {"stellenangebotsBeschreibung": MIXED})
    assert p is not None
    assert "Python, PyTorch, Kubernetes" in p.description_text


def test_cleaning_stored_markup_keeps_the_words_after_a_stray_angle_bracket():
    text = "<p>Aufgaben</p><p>Latenz <ca. 50 ms</p><ul><li>Python</li></ul>"
    out = clean_posting_text(text)
    assert "Latenz <ca. 50 ms" in out and "- Python" in out


def test_real_tags_still_parse_around_a_stray_angle_bracket():
    assert html_to_text('<a title="x <y">link</a> <b>ok</b> <!-- c -->') == "link ok"
    assert html_to_text("<div>a <span\n class='x'>b</span> < c</div>") == "a b < c"


def test_header_footer_only_text_is_parsed():
    assert html_to_text("<header>Role</header><footer>Python</footer>") == "Role\n\nPython"


@pytest.mark.parametrize("tag", sorted(_BLOCK - {"br"}))
def test_text_made_only_of_one_block_tag_is_parsed(tag):
    out = html_to_text(f"<{tag}>Python</{tag}>")
    assert "<" not in out and out.endswith("Python")


@pytest.mark.parametrize(
    "markup", ["Role<hr>Python", 'Role<img src="x.png">Python', "<pre>Python</pre>"]
)
def test_other_lone_tags_are_not_left_visible(markup):
    out = html_to_text(markup)
    assert "<" not in out and "Python" in out


def test_plain_text_with_angle_brackets_is_not_taken_for_markup():
    for plain in (
        "Erfahrung mit Map<String, Object> und Python.",
        "Latenz <ca. 50 ms",
        "<your name>",
    ):
        assert not has_tag(plain)
        assert html_to_text(plain) == plain


# Review of PR #859: a tag whose quotes do not pair, `<br/ >` and `</ p>` are still tags.


def test_hidden_element_with_unpaired_quote_is_still_dropped_and_counted():
    out, dropped = html_to_text_counted(
        "<div hidden title='Chandler's team'>hidden</div><p>Python</p>"
    )
    assert out == "Python"
    assert dropped == Dropped(1, 6)


def test_link_with_unpaired_quote_leaves_no_tag():
    assert html_to_text("<p>a</p><a href='/o'reilly'>book</a><p>b</p>") == "a\nbook\nb"


@pytest.mark.parametrize("markup", ["<p>a</p><br/ ><p>b</p>", "<p>a</p></ p><p>b</p>"])
def test_tags_with_odd_spacing_leave_no_tag(markup):
    out = html_to_text(markup)
    assert "<" not in out and "a" in out and "b" in out
