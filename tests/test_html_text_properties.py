"""Rules cleaning a posting's text must keep for every input (HIR-494).

The bug this family grew from: a job page showed the posting as raw HTML (HIR-420, job
1679), because the markup arrived with its tags entity-escaped and was unescaped into
visible tags instead of parsed. The example test pins that one posting; these state the
rule it broke, for any markup Hypothesis can build: written out, escaped once, or holding
escaped markup inside real markup.

"Tag" means what app/html_text.py means by it: one of the formatting tags a posting's
markup is made of (`_TAG`). Plain text with a lone "<br>" or "List<String>" is not markup
and is left alone, by design (`looks_like_markup`).
"""

import html

from hypothesis import given, strategies as st

from app import html_text

TAGS = (
    "p",
    "div",
    "span",
    "br",
    "li",
    "ul",
    "ol",
    "h2",
    "strong",
    "em",
    "b",
    "a",
    "table",
    "tr",
    "td",
)
WORDS = (
    "Python",
    "RAG",
    "we",
    "build",
    "agents",
    "Berlin",
    "5+ years",
    "C++",
    "a < b",
    "List<String>",
    "&",
    "Müller",
    "&amp;",
    "#",
    "—",
    "\n",
    "  ",
)

word = st.sampled_from(WORDS)
attr = st.sampled_from(("", ' class="x"', " style='color:red'", ' href="https://a.b/c?d=1&e=2"'))


@st.composite
def markup(draw, depth: int = 0) -> str:
    """A posting's HTML: words and formatting tags, nested a little, at least two tags."""
    parts = []
    for _ in range(draw(st.integers(1, 5))):
        tag = draw(st.sampled_from(TAGS))
        if tag == "br":
            parts.append(draw(st.sampled_from(("<br>", "<br/>", "<br />", "<BR>"))))
            continue
        inner = (
            draw(markup(depth + 1))
            if depth < 2 and draw(st.booleans())
            else " ".join(draw(st.lists(word, max_size=4)))
        )
        parts.append(f"<{tag}{draw(attr)}>{inner}</{tag}>")
    out = "".join(parts)
    return out if len(html_text._TAG.findall(out)) >= html_text.MIN_TAGS else f"<p>{out}</p><p></p>"


@st.composite
def posting_html(draw) -> str:
    """Markup the way sources send it: as is, escaped once, or escaped markup inside real
    markup (what Personio-style descriptions carry)."""
    m = draw(markup())
    shape = draw(st.sampled_from(("plain", "escaped", "nested")))
    if shape == "escaped":
        return html.escape(m, quote=False)
    if shape == "nested":
        return f"<div><p>{html.escape(m, quote=False)}</p></div>"
    return m


plain = st.lists(word, max_size=20).map(" ".join)


@given(posting_html())
def test_cleaned_markup_has_no_tags_left(text):
    out = html_text.clean_posting_text(text)
    assert not html_text._TAG.search(out), out
    assert not html_text.looks_like_markup(out)


@given(st.one_of(posting_html(), plain, st.text(max_size=80)))
def test_cleaning_twice_changes_nothing(text):
    once = html_text.clean_posting_text(text)
    assert html_text.clean_posting_text(once) == once


@given(st.one_of(plain, st.text(max_size=80)))
def test_text_that_is_not_markup_comes_back_untouched(text):
    if html_text.looks_like_markup(text):
        return
    assert html_text.clean_posting_text(text) == text
