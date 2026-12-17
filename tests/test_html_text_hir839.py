"""A "<" in a plain-text posting does not make it web-page code (HIR-839).

The federal job board sends Markdown. Before the fix, any "<" followed by a letter sent the
text through the HTML parser, which read "<ca. 50 ms …" as an unclosed tag and dropped
everything after it, so the posting's later skills never reached the model.
"""

from app.html_text import html_to_text
from app.sources import arbeitsagentur

FEDERAL = (
    "**Aufgaben**\n- Modelle mit Latenz <ca. 50 ms bauen\n\n"
    "**Profil**\n- Python, PyTorch, Kubernetes"
)


def test_plain_text_with_a_lone_angle_bracket_keeps_the_rest_of_the_text():
    out = html_to_text(FEDERAL)
    assert "Latenz <ca. 50 ms bauen" in out
    assert "Python, PyTorch, Kubernetes" in out


def test_generics_in_plain_text_are_kept():
    assert (
        html_to_text("Erfahrung mit Map<String, Object> und Python.")
        == "Erfahrung mit Map<String, Object> und Python."
    )
    assert html_to_text("Kenntnisse in List<String> & Java") == "Kenntnisse in List<String> & Java"


def test_federal_board_posting_is_stored_whole():
    listing = {"refnr": "R-1", "stellenangebotsTitel": "ML Engineer", "firma": "X"}
    p = arbeitsagentur.parse(listing, {"stellenangebotsBeschreibung": FEDERAL})
    assert p is not None
    assert "Python, PyTorch, Kubernetes" in p.description_text


def test_real_markup_is_still_parsed():
    assert html_to_text("<p>Hello</p><ul><li>Python</li></ul>") == "Hello\n\n- Python"
    assert html_to_text("Line one<br>Line two") == "Line one\nLine two"
    assert html_to_text("<div>Team <b>ML</b></div>") == "Team ML"
    assert html_to_text("<script>x()</script>Text") == "Text"
    assert html_to_text("&lt;p&gt;Escaped&lt;/p&gt;&lt;p&gt;tags&lt;/p&gt;") == "Escaped\n\ntags"


def test_markup_with_a_stray_angle_bracket_is_still_parsed():
    assert html_to_text("<p>Latenz &lt;ca. 50 ms</p><p>Python</p>") == "Latenz <ca. 50 ms\n\nPython"
