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
"<" in a plain posting ("Latenz <ca. 50 ms") no longer cuts the rest of it (HIR-839). A
"<" that does not start a tag is escaped before parsing, so a stray one beside real tags
keeps the words after it too (HIR-1085); a "<" inside a real tag is never touched, so
text a page hides stays hidden.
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
    # Less common block elements. A text made only of these is read as HTML since
    # HIR-1085, so each needs its line break or the words on either side become one.
    "hr",
    "dl",
    "dt",
    "dd",
    "nav",
    "main",
    "aside",
    "figure",
    "figcaption",
    "caption",
    "table",
    "form",
    "center",
}
# Elements that sit side by side on a line (table cells, the choices of a drop-down) or
# stand between two words (a picture): a space keeps the words apart.
_CELL = {"td", "th", "option", "img"}
_SKIP = {"script", "style", "noscript", "svg", "head"}
# A style that hides an element from a reader (HIR-553). The same list the assistant output
# check uses on text that still holds tags (app/mcp_output.py), here as a style value.
_HIDDEN_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden"
    r"|font-size\s*:\s*0(?:\.0*)?(?:[a-z%]*)?\s*(?:!important\s*)?(?:;|$)"
    r"|opacity\s*:\s*0(?:\.0*)?\s*(?:!important\s*)?(?:;|$)",
    re.IGNORECASE,
)
# Elements with no closing tag: one of these marked hidden holds no text to drop.
_VOID = {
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


def _hides(attrs) -> bool:
    for name, value in attrs:
        if name == "hidden":
            return True
        if name == "style" and value and _HIDDEN_STYLE.search(value):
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

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0
        self._open: list[str] = []
        self._hidden_at: int | None = None  # stack position of the outermost hidden element
        self._hidden_chars = 0  # text in the current hidden element
        self.dropped = Dropped()

    def _pop_to(self, depth: int):
        del self._open[depth:]
        if self._hidden_at is not None and len(self._open) <= self._hidden_at:
            if self._hidden_chars:
                self.dropped += Dropped(1, self._hidden_chars)
            self._hidden_at, self._hidden_chars = None, 0

    def handle_starttag(self, tag, attrs):
        if tag not in _VOID:
            while self._open and tag in _ENDED_BY.get(self._open[-1], ()):
                self._pop_to(len(self._open) - 1)
            self._open.append(tag)
            if self._hidden_at is None and _hides(attrs):
                self._hidden_at = len(self._open) - 1
        if self._hidden_at is not None:
            return
        if tag in _SKIP:
            self._skip += 1
        elif tag in _BLOCK:
            # A rule has no closing tag to add the second break a paragraph gets.
            self.parts.append("\n\n" if tag == "hr" else "\n")
            if tag == "li":
                self.parts.append("- ")
        elif tag in _CELL:
            self.parts.append(" ")

    def handle_startendtag(self, tag, attrs):
        # `<span hidden/>` holds nothing: open and close it at once.
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        # The tag closes a visible element unless that element is the hidden one or sits
        # inside it. A visible parent that also ends an unclosed hidden child still owes
        # its own bookkeeping: the skip counter for `</noscript>`, the line break for
        # `</div>` (HIR-553 review).
        visible = self._hidden_at is None
        if tag in self._open:
            at = len(self._open) - 1 - self._open[::-1].index(tag)
            visible = visible or at < self._hidden_at
            self._pop_to(at)
        if not visible:
            return
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._hidden_at is not None:
            self._hidden_chars += len("".join(data.split()))
        elif not self._skip:
            self.parts.append(data)

    def hiding(self) -> bool:
        """True inside an element whose text is dropped."""
        return self._hidden_at is not None or self._skip > 0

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


# Every element the parser above treats specially, plus a few common ones it reads as plain
# inline text. A text whose only tags are these (`<header>a</header><footer>b</footer>`) is
# still markup (HIR-1085); `_TAG` alone missed it and kept the tags visible.
_KNOWN = (
    _BLOCK
    | _CELL
    | _SKIP
    | _VOID
    | _CLOSES_P
    | set(_ENDED_BY)
    | {"dl", "center", "code", "small", "sup", "sub", "nav", "main", "aside", "figure"}
    | {"figcaption", "caption", "thead", "tfoot", "label", "button", "form", "select"}
)
_KNOWN_TAG = re.compile(
    r"</?(?:" + "|".join(sorted(_KNOWN, key=len, reverse=True)) + r")(?:\s[^<>]*)?/?>",
    re.IGNORECASE,
)


def has_tag(text: str) -> bool:
    """True when the text holds at least one real tag. A bare "<" is not one: plain text
    says "Latenz <ca. 50 ms" or "Map<String, Object>", and parsing those as HTML threw
    away everything after the "<" (HIR-839)."""
    return bool(_TAG.search(text) or _PAGE_TAG.search(text) or _KNOWN_TAG.search(text))


# Which "<" is text (HIR-1085). The parser reads every "<" plus a letter as the start of a
# tag and, when that tag never ends, throws away the rest of the posting ("<br>- Latenz
# <ca. 50 ms …"). So `_feed_escaping_stray_lt` walks the text left to right and at each "<"
# recognises one whole tag, comment or declaration the way a browser finds its end, hands
# it to the parser unchanged and carries on after it; a "<" that starts none of these is
# handed over as "&lt;". A quoted attribute value is stepped over whole, so a "<" inside one
# is never looked at, and markup with no stray "<" reaches the parser exactly as it would
# without this step.
#
# A "<" is text in two cases only:
# - nothing closes it: the text ends before any ">" outside a quoted value ("<ca 50 ms" at
#   the end of a posting). When the text ends inside or after a quoted value instead
#   (`<div class="x`), it is a page cut short and the rest goes to the parser as it is.
# - its name is no tag name ("<ca.", "<String,", "<b)": something other than letters,
#   digits, ":" and "-" before the first space, "/" or ">"), although a browser would read
#   it as a tag up to the next ">". Unless reading it as words could show text the page
#   hides: see `_tags_inside`.
_TAG_NAME = re.compile(r"</?[A-Za-z][A-Za-z0-9:-]*(?=[\s/>])")
_BETWEEN_ATTRS = re.compile(r"[\s/]*")
_ATTR_NAME = re.compile(r"=?[^\s/>=]*")
_EQUALS = re.compile(r"\s*=\s*")
_UNQUOTED = re.compile(r"[^\s>]*")
# A "<" and a letter with something else in the name: "<ca.", "<String,", "<b)".
_ODD_NAME = re.compile(r"</?[A-Za-z][^\s/>]*")
_RAW_TEXT_END = {
    name: re.compile(rf"</{name}(?=[\s/>])", re.IGNORECASE) for name in ("script", "style")
}
_MAY_HIDE = re.compile(r"hidden|style", re.IGNORECASE)
_OPENS_QUOTED = re.compile(r"=\s*[\"']")
# More attributes than any real tag has. Past it the scan stops guessing (see `_UNSURE`),
# which also keeps a text of many unfinished tags from being walked once per tag.
_MAX_ATTRS = 500
_NO_END = -1  # the text ends inside the tag: nothing closes it
_UNSURE = -2  # it ends inside or after a quoted value, or the tag is absurdly long


def _tag_end(text: str, i: int) -> int:
    """Index just past the ">" closing the tag whose name ends at `i`, found as a browser
    finds it: attribute by attribute, a quoted value running to its closing quote whatever
    it holds, an unquoted one to the next whitespace or ">". `_NO_END` / `_UNSURE` if none."""
    n = len(text)
    # A text that ends inside a tag with a quoted value is a page cut short, not a
    # sentence with a "<" in it: a browser shows none of it, and neither do we.
    no_end = _NO_END
    for _ in range(_MAX_ATTRS):
        i = _BETWEEN_ATTRS.match(text, i).end()
        if i >= n:
            return no_end
        if text[i] == ">":
            return i + 1
        i = _ATTR_NAME.match(text, i).end()
        m = _EQUALS.match(text, i)
        if not m:
            continue
        i = m.end()
        if i >= n:
            return no_end
        if text[i] in "\"'":
            close = text.find(text[i], i + 1)
            if close < 0:
                return _UNSURE
            i = close + 1
            no_end = _UNSURE
        else:
            i = _UNQUOTED.match(text, i).end()
    return _UNSURE


def _tags_inside(text: str, lt: int, end: int) -> bool | None:
    """What stands inside `text[lt:end]`, which a browser reads as one tag with an odd name
    ("<ca. 50 ms … >"), when it is read as words instead. False: no tag. True: only closing
    tags and tags that hold nothing ("</p>", "<br>"). None: something that would leave the
    parser elsewhere than a browser is after that ">" (a comment, a script, an element
    left open, a hiding style), so the whole of it has to stay the one tag it is."""
    if _MAY_HIDE.search(text, lt, end):
        return None
    inside = text[lt + 1 : end]
    found = False
    pos = 0
    while (at := inside.find("<", pos)) >= 0:
        nxt = inside[at + 1 : at + 2]
        if not (nxt.isalpha() or nxt in ("/", "!", "?")):
            pos = at + 1  # "< 3", "<3"
            continue
        m = _TAG_NAME.match(inside, at)
        if not m or not (m.group()[1] == "/" or m.group()[1:].lower() in _VOID):
            return None
        pos = _tag_end(inside, m.end())
        if pos < 0:
            return None
        found = True
    return found


def _first_gt(text: str, lt: int) -> int:
    gt = text.find(">", lt)
    return gt + 1 if gt >= 0 else _NO_END


def _feed_escaping_stray_lt(parser: _Extractor, text: str) -> None:
    """Feed `text` to the parser with every "<" that is text written as "&lt;"."""
    out: list[str] = []
    # Past the last ">" and the last opening quote of a value, a "<name" can only be an
    # unfinished tag: knowing where that is saves walking the text once per "<".
    quotes = [m.end() for m in _OPENS_QUOTED.finditer(text)]
    settled_from = max(text.rfind(">"), quotes[-1] if quotes else -1)
    pos = 0
    while True:
        lt = text.find("<", pos)
        if lt < 0:
            out.append(text[pos:])
            break
        out.append(text[pos:lt])
        if text.startswith("<!--", lt):
            close = text.find("-->", lt + 4)
            end = close + 3 if close >= 0 else _UNSURE
        elif text.startswith(("<!", "<?"), lt):
            end = _first_gt(text, lt)
        elif m := _TAG_NAME.match(text, lt):
            end = _NO_END if m.end() > settled_from else _tag_end(text, m.end())
            if end > 0 and (closing := _RAW_TEXT_END.get(m.group()[1:].lower())):
                # The parser reads nothing inside a script or a style sheet, "&lt;"
                # included, so their contents go through as they are.
                found = closing.search(text, end)
                end = found.start() if found else _UNSURE
        elif m := _ODD_NAME.match(text, lt):
            end = _NO_END if m.end() > settled_from else _tag_end(text, m.end())
            if end > 0 and m.group()[1] != "/":  # "</x.y>" stays the closing tag it is
                tags = _tags_inside(text, lt, end)
                if tags:
                    # "<ca. 50 ms</p>": the "</p>" comes to life. Inside a hidden or
                    # skipped element it could end that element early, so there the
                    # whole stays one tag. The parser is asked where it is.
                    parser.feed("".join(out))
                    out.clear()
                    tags = None if parser.hiding() else True
                if tags is not None:
                    end = _NO_END
        elif text.startswith("</", lt) and not text[lt + 2 : lt + 3].isalpha():
            # "</>", "</ p>", "</3>": not a tag, but the parser drops it up to the ">".
            end = _first_gt(text, lt)
        else:
            end = _NO_END
        if end == _UNSURE:
            # A browser shows nothing from here on. Calling this "<" text would show what
            # the page hides, so the rest goes to the parser as it is.
            out.append(text[lt:])
            break
        if end == _NO_END:
            out.append("&lt;")
            pos = lt + 1
        else:
            out.append(text[lt:end])
            pos = end
    parser.feed("".join(out))


def html_to_text(markup: str) -> str:
    return html_to_text_counted(markup)[0]


def html_to_text_counted(markup: str) -> tuple[str, Dropped]:
    """`html_to_text`, and the hidden text it dropped (HIR-553)."""
    dropped = Dropped()
    parse = has_tag(markup)
    if not parse:
        markup = html.unescape(markup)  # plain text, or markup whose tags were escaped
        parse = looks_like_markup(markup)
    if parse:
        p = _Extractor()
        _feed_escaping_stray_lt(p, markup)
        p.close()
        text = "".join(p.parts)
        dropped = p.dropped
    else:
        text = markup
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip(), dropped
