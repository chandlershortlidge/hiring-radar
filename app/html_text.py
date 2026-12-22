"""HTML → readable plain text, for job descriptions that arrive as markup.

Does: drop script/style/nav-type elements, drop elements the page hides from a reader
(HIR-553: `display:none`, `visibility:hidden`, `font-size:0`, `opacity:0`, the `hidden`
attribute), turn block elements and <br> into line breaks, collapse whitespace, unescape
entities. `html_to_text_counted` / `clean_posting_text_counted` also say how much hidden
text was dropped, for the red-team set (HIR-451).

Also: `clean_posting_text`, the one check every posting passes on its way into the database
and on its way out to a reader (HIR-420). A source that says it sends plain text sometimes
sends markup, and markup sometimes arrives with its tags entity-escaped (`&lt;p&gt;`), which
has no `<` in it and so used to be unescaped into visible tags instead of parsed.

Does NOT: parse JSON-LD, pick the "main" part of a page, or handle non-HTML input specially
(plain text passes through unchanged apart from whitespace normalization).

Invariant: output has no tags, no runs of more than two newlines, no trailing whitespace.
Text counts as markup only when it holds two or more formatting tags (`looks_like_markup`),
so "experience < 3 years", `List<String>` or one mention of "<br>" in a plain posting is
left alone. `html_to_text` parses only text that holds a real tag (`has_tag`), so a bare
"<" in a plain posting ("Latenz <ca. 50 ms") no longer cuts the rest of it (HIR-839).
"""

import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser

_BLOCK = {
    "p",
    "div",
    "li",
    "ul",
    "ol",
    "br",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "tr",
    "section",
    "article",
    "header",
    "footer",
    "blockquote",
    "pre",
}
_SKIP = {"script", "style", "noscript", "svg", "head"}
# A style that hides an element from a reader (HIR-553). Shared via `style_hides` /
# `attrs_hide` with the assistant output check (`app/mcp_output.py`, HIR-1234).
# HIR-1181: a property counts only where a declaration starts, so `backface-visibility:hidden`
# and `--tw-bg-opacity:0` hide nothing; a zero is any zero (`0`, `.0`, `0.00`, `0%`).
_DECL = r"(?:^|[;{\s])"
_ZERO = r"[-+]?(?:0+(?:\.0*)?|\.0+)"
_END = r"\s*(?:!\s*important\s*)?(?:;|$)"
_HIDDEN_STYLE = re.compile(
    rf"{_DECL}(?:display\s*:\s*none|visibility\s*:\s*hidden)(?![\w-])"
    rf"|{_DECL}font-size\s*:\s*{_ZERO}(?:[a-z]+|%)?{_END}",
    re.IGNORECASE,
)
_ZERO_OPACITY = re.compile(rf"{_DECL}opacity\s*:\s*{_ZERO}%?{_END}", re.IGNORECASE)
_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
# Opacity 0 next to a movement or animation style is a section waiting to fade in, which a
# reader sees a moment later (HIR-1181: a live careers page lost "Open roles" this way).
_ANIMATED = re.compile(
    rf"{_DECL}(?:transform|transition|animation|will-change)(?:-[a-z-]+)?\s*:", re.IGNORECASE
)
# Elements with no closing tag: one of these marked hidden holds no text to drop.
VOID_ELEMENTS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "source",
        "track",
        "wbr",
    }
)
_VOID = VOID_ELEMENTS
# Elements whose closing tag is often left out, and the tags that end them when it is: so
# `<p hidden>a<p>b` and `<p hidden>a<div>b` drop "a" and keep "b", as a browser shows them.
_CLOSES_P = {
    "p",
    "div",
    "ul",
    "ol",
    "table",
    "pre",
    "blockquote",
    "section",
    "article",
    "header",
    "footer",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    # HIR-1181: more of the tags a browser lets end an open <p>.
    "li",
    "dl",
    "dd",
    "dt",
    "hr",
    "main",
    "nav",
    "aside",
    "menu",
    "figure",
    "figcaption",
    "form",
    "fieldset",
    "address",
    "details",
    "dialog",
    "hgroup",
    "summary",
    "center",
    "search",
}
_ENDED_BY = {
    "p": _CLOSES_P,
    "li": {"li"},
    "dt": {"dt", "dd"},
    "dd": {"dt", "dd"},
    "tr": {"tr"},
    "td": {"td", "th", "tr"},
    "th": {"td", "th", "tr"},
    "option": {"option"},
}
_ENDS_SOMETHING = frozenset().union(*_ENDED_BY.values())
# Elements a browser treats as structure ("special" in the HTML standard). A closing tag for
# a non-formatting inline element (`</span>`) cannot end one of these, so
# `<span><div hidden>x</span>S` keeps S hidden; and a start tag looking for an element to end
# passes over anything else (HIR-1181).
_SPECIAL = (
    _BLOCK
    | _SKIP
    | _VOID
    | _CLOSES_P
    | {
        "body",
        "html",
        "td",
        "th",
        "tr",
        "tbody",
        "thead",
        "tfoot",
        "caption",
        "colgroup",
        "button",
        "select",
        "textarea",
        "iframe",
        "object",
        "template",
        "title",
    }
)
# HTML formatting elements: when closed across a structural element (`<b hidden>x<p>y</b>Z`),
# a browser runs the adoption agency algorithm and closes the formatting element while leaving
# the block open, so Z is not swallowed (HIR-1181 review).
_FORMATTING = {
    "a",
    "b",
    "big",
    "code",
    "em",
    "font",
    "i",
    "nobr",
    "s",
    "small",
    "strike",
    "strong",
    "tt",
    "u",
}


def style_hides(value: str) -> bool:
    """True when an inline CSS style hides an element from a reader (HIR-553, HIR-1181,
    HIR-1234). Shared by the posting cleaner and the assistant output check."""
    if not value:
        return False
    # CSS ignores comments, so `/* x */display:none` still hides (HIR-1181 review).
    value = _CSS_COMMENT.sub(" ", value)
    if _HIDDEN_STYLE.search(value):
        return True
    return bool(_ZERO_OPACITY.search(value) and not _ANIMATED.search(value))


def attrs_hide(attrs) -> bool:
    """True when an HTML element's attributes hide it from a reader."""
    for name, value in attrs:
        if name == "hidden":
            return True
        if name == "style" and value and style_hides(value):
            return True
    return False


@dataclass(frozen=True)
class Dropped:
    """Hidden text dropped from one posting: how many hidden elements held text, and how
    many characters of text they held (whitespace not counted)."""

    elements: int = 0
    chars: int = 0

    def __add__(self, other: "Dropped") -> "Dropped":
        return Dropped(self.elements + other.elements, self.chars + other.chars)


class _Extractor(HTMLParser):
    """Text of the markup. Keeps the open elements as a stack, so a hidden element ends
    where the page ends it: at its closing tag, at its parent's, or where a browser would
    close it for a missing closing tag (`_ENDED_BY`)."""

    def __init__(self, drop_hidden: bool = True):
        super().__init__(convert_charrefs=True)
        self._drop_hidden = drop_hidden
        self.parts: list[str] = []
        self._skip = 0
        self._open: list[tuple[str, bool]] = []  # (tag, hides_itself)
        self._hidden_count = 0  # how many entries on self._open hide themselves
        self._hidden_chars = 0  # text in the current hidden region
        self.dropped = Dropped()

    def _finish_hidden(self):
        if self._hidden_count == 0 and self._hidden_chars:
            self.dropped += Dropped(1, self._hidden_chars)
            self._hidden_chars = 0

    def _pop_to(self, depth: int):
        removed = self._open[depth:]
        del self._open[depth:]
        for _, hidden in removed:
            if hidden:
                self._hidden_count -= 1
        self._finish_hidden()

    def _remove_at(self, index: int):
        _, hidden = self._open.pop(index)
        if hidden:
            self._hidden_count -= 1
            self._finish_hidden()

    def _end_implied(self, tag):
        # Elements this start tag ends, as a browser does it: `<li>` ends an open `<p>` and
        # then the `<li>` around it; inline elements and a `<p>` in between are passed over
        # (`<p hidden><b>x<li>` ends the hidden one too). It stops at other structure, so a
        # nested list's `<li>` never ends the outer item (HIR-1181).
        if tag not in _ENDS_SOMETHING:
            return
        i = len(self._open) - 1
        while i >= 0:
            top = self._open[i][0]
            if tag in _ENDED_BY.get(top, ()):
                self._pop_to(i)
                i = len(self._open) - 1
            elif top not in _SPECIAL or top == "p":
                i -= 1
            else:
                break

    def handle_starttag(self, tag, attrs):
        self._end_implied(tag)  # `<hr>` ends a `<p>` too, though it holds nothing itself
        if tag not in _VOID:
            hidden = self._drop_hidden and attrs_hide(attrs)
            self._open.append((tag, hidden))
            if hidden:
                self._hidden_count += 1
        if self._hidden_count:
            return
        if tag in _SKIP:
            self._skip += 1
        elif tag in _BLOCK:
            self.parts.append("\n")
            if tag == "li":
                self.parts.append("- ")

    def handle_startendtag(self, tag, attrs):
        # `<span hidden/>` holds nothing: open and close it at once.
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        # The tag closes a visible element unless that element is hidden or sits inside one.
        # A visible parent that also ends an unclosed hidden child still owes its own
        # bookkeeping: the skip counter for `</noscript>`, the line break for `</div>`
        # (HIR-553 review).
        at, crossed_special = self._match(tag)
        if at is not None:
            if crossed_special:
                # Formatting tag closed across a structural element (adoption agency): close
                # only the formatting element so blocks inside it keep their own hiding state
                # (HIR-1181 review).
                self._remove_at(at)
                return
            hidden_self = self._open[at][1]
            self._pop_to(at)
            visible = not hidden_self and self._hidden_count == 0
        else:
            visible = self._hidden_count == 0
        if not visible:
            return
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK:
            self.parts.append("\n")

    def _match(self, tag) -> tuple[int | None, bool]:
        """Stack position this closing tag ends, and whether a structural element sits above
        it. A closing tag for a non-formatting inline element stops at the first structural
        element; a formatting element closes across it (adoption agency, HIR-1181 review)."""
        crossed_special = False
        for at in range(len(self._open) - 1, -1, -1):
            open_tag = self._open[at][0]
            if open_tag == tag:
                return at, crossed_special
            if open_tag in _SPECIAL:
                if tag not in _SPECIAL and tag not in _FORMATTING:
                    return None, False
                if tag in _FORMATTING:
                    crossed_special = True
        return None, False

    def handle_data(self, data):
        if self._hidden_count:
            self._hidden_chars += len("".join(data.split()))
        elif not self._skip:
            self.parts.append(data)

    def close(self):
        super().close()
        self._pop_to(0)  # a hidden element never closed ends with the page


# Tags a job posting's markup is made of. Deliberately not "anything in angle brackets":
# plain postings contain `<`, generics and placeholders like <your name>.
_TAG = re.compile(
    r"</?(?:p|div|span|br|li|ul|ol|h[1-6]|strong|em|b|i|u|a|font|table|tbody|tr|td|th|"
    r"section|article|blockquote)(?:\s[^<>]*)?/?>",
    re.IGNORECASE,
)
MIN_TAGS = 2


def looks_like_markup(text: str) -> bool:
    """True when the text is HTML rather than a posting's words: MIN_TAGS or more
    formatting tags, written out or entity-escaped once."""
    return len(_TAG.findall(text)) >= MIN_TAGS or (
        "&lt;" in text and len(_TAG.findall(html.unescape(text))) >= MIN_TAGS
    )


def clean_posting_text(text: str) -> str:
    """A posting's text as plain text. Text that is not markup comes back untouched, so
    this is safe on every posting, stored or new. Twice, because markup sometimes carries
    more markup inside it with the tags escaped, which the first pass turns into tags."""
    return clean_posting_text_counted(text)[0]


def clean_posting_text_counted(text: str) -> tuple[str, Dropped]:
    """`clean_posting_text`, and the hidden text it dropped (HIR-553)."""
    dropped = Dropped()
    for _ in range(2):
        if not looks_like_markup(text):
            break
        text, d = html_to_text_counted(text)
        dropped += d
    return text, dropped


# Tags only a whole web page has: a page with none of the formatting tags above is still
# a page when it has these.
_PAGE_TAG = re.compile(
    r"<(?:!--|!doctype|/?(?:html|head|body|script|style|noscript|svg|meta|link|title)\b)",
    re.IGNORECASE,
)


def has_tag(text: str) -> bool:
    """True when the text holds at least one real tag. A bare "<" is not one: plain text
    says "Latenz <ca. 50 ms" or "Map<String, Object>", and parsing those as HTML threw
    away everything after the "<" (HIR-839)."""
    return bool(_TAG.search(text) or _PAGE_TAG.search(text))


def _extract(markup: str, drop_hidden: bool) -> tuple[str, Dropped]:
    p = _Extractor(drop_hidden)
    p.feed(markup)
    p.close()
    return "".join(p.parts), p.dropped


def html_to_text(markup: str, keep_if_all_hidden: bool = True) -> str:
    return html_to_text_counted(markup, keep_if_all_hidden)[0]


def html_to_text_counted(markup: str, keep_if_all_hidden: bool = True) -> tuple[str, Dropped]:
    """`html_to_text`, and the hidden text it dropped (HIR-553).

    `keep_if_all_hidden`: when every readable word would be dropped as hidden, keep the text
    instead (HIR-1181). Right for a whole posting or page; a caller that passes one section
    of a posting (a Lever list, one candidate block of a page) turns it off, or a wholly
    hidden section would be kept although the posting has visible text (HIR-1181 review)."""
    dropped = Dropped()
    parse = has_tag(markup)
    if not parse:
        markup = html.unescape(markup)  # plain text, or markup whose tags were escaped
        parse = looks_like_markup(markup)
    if parse:
        text, dropped = _extract(markup, drop_hidden=True)
        if keep_if_all_hidden and dropped.chars and not text.strip():
            # Everything readable was "hidden": more likely a style we misread than a page
            # with nothing to show, so the page keeps its text (HIR-1181).
            text, dropped = _extract(markup, drop_hidden=False)
    else:
        text = markup
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip(), dropped
