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


# HIR-1085: before parsing, a "<" that starts no tag is turned into text. The rule this
# must keep: markup with no stray "<" in it reads exactly as it would without that step,
# whatever its quoted attribute values hold. Three reviews each found a tag (a hidden one)
# that the step had taken for text.

QUOTED = (
    "a <b>team</b>",
    "x > y",
    "<",
    ">",
    "</span>",
    "<!-- c -->",
    "it's",
    'say "hi"',
    "",
    "plain",
)


@st.composite
def well_formed_tag(draw, name: str) -> str:
    attrs = []
    for _ in range(draw(st.integers(0, 3))):
        key = draw(st.sampled_from(("title", "data-x", "class", "style", "hidden", "href")))
        if key == "hidden" or draw(st.integers(0, 5)) == 0:
            attrs.append(f" {key}")
            continue
        value = draw(st.sampled_from(QUOTED + ("display:none", "color:red", "visibility: hidden")))
        quote = "'" if '"' in value else '"' if "'" in value else draw(st.sampled_from("\"'"))
        attrs.append(f" {key}={quote}{value}{quote}")
    return f"<{name}{''.join(attrs)}{draw(st.sampled_from(('', ' ', chr(10))))}>"


@st.composite
def well_formed_markup(draw, depth: int = 0) -> str:
    """Markup with no stray "<": every "<" opens a complete tag or comment, or sits inside
    a quoted attribute value. Words with "<" in them are written escaped."""
    parts = []
    for _ in range(draw(st.integers(1, 4))):
        kind = draw(st.sampled_from(("element", "element", "void", "comment", "words")))
        if kind == "void":
            parts.append(draw(well_formed_tag(draw(st.sampled_from(("br", "hr", "img"))))))
            if draw(st.booleans()):
                parts[-1] = parts[-1][:-1] + "/>"
        elif kind == "comment":
            parts.append(f"<!-- {draw(st.sampled_from(('note', 'a <b> c', 'x > y')))} -->")
        elif kind == "words":
            parts.append(html.escape(" ".join(draw(st.lists(word, max_size=3))), quote=False))
        else:
            name = draw(st.sampled_from(TAGS[:3] + TAGS[4:] + ("x-foo", "o:p", "DIV", "script")))
            if name == "script":
                inner = "if (a < b && c > d) { e = '<p>'; }"
            elif depth < 2 and draw(st.booleans()):
                inner = draw(well_formed_markup(depth + 1))
            else:
                inner = html.escape(" ".join(draw(st.lists(word, max_size=3))), quote=False)
            parts.append(f"{draw(well_formed_tag(name))}{inner}</{name}>")
    return "<p>start</p>" + "".join(parts) if depth == 0 else "".join(parts)


@given(well_formed_markup())
def test_well_formed_markup_reads_the_same_with_and_without_the_stray_bracket_step(text):
    with_step = html_text.html_to_text_counted(text)
    real = html_text._feed_escaping_stray_lt
    html_text._feed_escaping_stray_lt = lambda parser, markup: parser.feed(markup)
    try:
        without = html_text.html_to_text_counted(text)
    finally:
        html_text._feed_escaping_stray_lt = real
    assert with_step == without


@given(st.text(alphabet="<>/!?-='\" ab.p\n", max_size=40))
def test_the_stray_bracket_step_changes_nothing_but_stray_brackets(text):
    fed: list[str] = []

    class Recorder(html_text._Extractor):
        def feed(self, data):
            fed.append(data)
            super().feed(data)

    html_text._feed_escaping_stray_lt(Recorder(), text)
    assert "".join(fed).replace("&lt;", "<") == text.replace("&lt;", "<")
