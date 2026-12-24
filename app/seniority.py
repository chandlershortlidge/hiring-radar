"""One seniority rule applied after the model's reading (HIR-537).

The model reads seniority from the posting, but the same kind of title or range came out
differently from job to job: "(Senior) X" was senior, null or mid; "2–5 years" was read
at its lowest number and came out junior; "Engineer 5" and "Engineer 1" were null; an
"Associate" title was senior; "Internal Acceleration" read as an intern. Chandler's ticket
(2026-12-01): one rule, applied after the reader, the same for every job.

Does: `settle(title, level, basis, signal, text)` gives the (level, basis, signal) to store.
  1. The title decides when it names one level: "(Senior)", Senior, Sr., Staff, Principal,
     Lead, Head → senior ("Member of Technical Staff" is not "Staff"); "(Junior)", Junior, Jr., Intern, Internship, Werkstudent, Working
     Student, Graduate, Entry level → junior; a level number after the role ("Engineer 1"
     or "I" → junior, 2–3 or II–III → mid, 4+ or IV+ → senior); "Associate" → junior.
     An "Associate" is never senior: "Senior Associate" is mid. "Associate Manager" and
     "Associate Director" are not junior, and "Mid-Market" is a sales segment, not "mid":
     both leave the reading alone (HIR-643). A title naming two levels
     ("(Mid)-Senior", "Junior/Senior", "all levels") leaves the reading alone, and so does
     one that offers the same role at several levels as "/" alternatives
     ("Consultant/Senior Consultant/Principal", "ML Engineer / Senior ML Engineer"): the
     plain "Consultant" is a level too, so one level word does not decide (HIR-643, job
     2703). "Senior/Staff" both mean senior and still decide. Basis "stated", the title's
     words as the signal.
  2. Otherwise a years range ("2–5 years", "Etwa 2–5 Jahre", "5-7+ years") is read at its
     midpoint, not its lowest number: under 3 junior, 3 to under 5 mid, 5 or more senior.
     A range from 0 or 1 to 10 or more years ("0 to 10+ years"), or one whose own sentence
     says it depends on the seniority level, welcomes every level and decides nothing.
     From the model's own quoted signal when it inferred the level from years; or, when the
     model gave no level, from the posting text when it holds exactly one such range about
     role experience (HIR-913).
  3. "Internal" is not "intern": a junior reading whose only signal is the word "internal"
     is dropped to no level.
  4. An Associate is never senior in the posting text either: a senior reading the model
     stated from a sentence naming a "Senior Associate" ("As a Senior Associate, you
     will...") is mid, as the same words in the title are (HIR-747, job 3747). Checked
     after the years range, which only applies to an inferred reading.

Does NOT: call a model, change the model's instructions (the prompt still says a range is
read at its lowest number; this rule overrides it on what is stored), touch the database,
or change German, degree or production.

Invariants: pure; a level always has a basis, and "stated" always has a signal (the
database checks both, app/invariants.py).
"""

import re

_JUNIOR = re.compile(
    r"\(junior\)|\bjunior\b|\bjr\.?(?=\s|$)|\bintern\b|\binternship\b|\bwerkstudent(?:in)?\b"
    r"|\bworking\s+student\b|\bgraduate\b|\bentry[\s-]level\b|\bpraktik(?:um|ant)\b",
    re.I,
)
_SENIOR = re.compile(
    r"\(senior\)|\bsenior\b|\bsr\.?(?=\s|$)|(?<!technical\s)\bstaff\b|\bprincipal\b|\blead\b"
    r"|\bhead\s+of\b",
    re.I,
)  # "Member of Technical Staff" is a job title at every level, not "Staff" (HIR-643)
# "Mid-Market", "Mid Market", "Mid-Size" are a customer segment and "Mid-Training" a
# training stage, not a level (HIR-643).
_MID = re.compile(
    r"\(mid\)|\bmid[\s-]?level\b|\bmedior\b"
    r"|\bmid\b(?![\s-]+(?:market|size[ds]?|cap|training)\b)",
    re.I,
)
_ALL_LEVELS = re.compile(r"\ball\s+levels\b|\bany\s+level\b", re.I)
_ASSOCIATE = re.compile(
    r"\bassociate\b(?!\s+(?:director|manager|principal|partner|vice|vp|head))", re.I
)
# "Senior Associate" in the model's quoted signal: rule 4 (HIR-747).
_SENIOR_ASSOCIATE = re.compile(
    r"\b(?:senior|sr\.?)\s+associate\b(?!\s+(?:director|manager|principal|partner|vice|vp|head))",
    re.I,
)
_NUMBER = re.compile(
    r"\b(?:engineer|scientist|developer|researcher|analyst)\s+(iv|v|i{1,3}|[1-9])(?![\w.])", re.I
)
_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5}

_YEARS_RANGE = re.compile(
    r"(\d{1,2})\s*\+?\s*(?:-|–|—|to|bis)\s*(\d{1,2})\s*\+?\s*(?:years?|yrs?|jahren?)\b", re.I
)
# A range from 0 or 1 to 10+ years ("0 to 10+ years", "1 to 10+ years") welcomes every
# level; its midpoint is not a level. "2-10 years" still reads senior (HIR-643).
_ALL_LEVELS_LOW, _ALL_LEVELS_HIGH = 1, 10
# "2-6 years (depending on seniority level)": the range spans the levels being hired.
# Checked only in the range's own sentence, so a pay line that says "depending on level"
# does not silence the requirements (HIR-643).
_DEPENDS_ON_LEVEL = re.compile(r"depending\s+on\s+(?:the\s+)?(?:seniority|level)", re.I)
# Full-sentence boundaries for the level-is-None text fallback (HIR-913).
# Decimal points (3.12), leading dots (.NET), and common abbreviations (mind., e.g.) do not split.
_SENTENCE_BREAK = re.compile(r"(?<!\s)\.(?!\d)|[!?\n;•✓]")
_ABBREV = re.compile(
    r"\b(?:e\.g|i\.e|z\.b|d\.h|u\.a|mind|min|max|ca|approx|bzw|inkl|incl|ggf|evtl)\.",
    re.I,
)
# A range in the posting text only sets seniority when its sentence is about role experience (HIR-913).
_EXPERIENCE_CONTEXT = re.compile(
    r"\bexperience\b|erfahrung(?:en)?\b|berufspraxis\b|\bpraxis\b|ervaring\b"
    r"|\bbackground\b(?!\s+check)",
    re.I,
)
_NON_EXPERIENCE_CONTEXT = re.compile(
    r"\bfixed[\s-]term\b|\bcontract\s+(?:length|duration|term|period|for|of)\b"
    r"|\bbefristet\w*\b|\bvertrag(?:slaufzeit)?\s+(?:für|von|über)\b|\blaufzeit\b"
    r"|\bages?\s+\d|\baged\s+(?:\d|between\b)|\balter\s+(?:zwischen|von)\b"
    r"|\bfounded\b|\bgegründet\b|\bover\s+the\s+(?:past|last)\s+\d"
    r"|\b(?:in\s+den|über\s+die)\s+letzten\b|\b(?:familien)?unternehmen\s+mit\b"
    r"|\byears?\s+ago\b|\bjahren?\s+alt\b"
    r"|\bgrow\s+into\b|\bwithin\s+\d|\binnerhalb\s+von\b"
    r"|\b(?:over|in)\s+the\s+next\s+\d|\bin\s+den\s+nächsten\b",
    re.I,
)
_INTERNAL = re.compile(r"\binternal\b", re.I)
# Where a title's "/" alternatives end: a spaced dash, bar or colon, a comma, a bracket.
_CHUNK = re.compile(r"\s[-|:]\s|[,()\[\]|–—]")


def _level_of_years(years: float) -> str:
    return "junior" if years < 3 else "mid" if years < 5 else "senior"


def _number_level(n: int) -> str:
    return "junior" if n <= 1 else "mid" if n <= 3 else "senior"


def _levels_as_alternatives(title: str) -> bool:
    """True when "/" alternatives in the title name different levels: two level words
    ("Junior/Senior"), or the same role with and without one ("Consultant/Senior
    Consultant"). Pure."""
    patterns = (("junior", _JUNIOR), ("mid", _MID), ("senior", _SENIOR))
    for chunk in _CHUNK.split(title):
        parts = [" ".join(p.split()).lower() for p in chunk.split("/")]
        if len(parts) < 2:
            continue
        levels: set[str] = set()
        bare: set[str] = set()  # alternatives with no level word: "consultant"
        rest: set[str] = set()  # alternatives with their level word removed
        for part in parts:
            named = {level for level, pattern in patterns if pattern.search(part)}
            if named:
                levels |= named
                for _, pattern in patterns:
                    part = pattern.sub(" ", part)
                rest.add(" ".join(part.split()))
            elif part:
                bare.add(part)
        rest.discard("")
        if len(levels) > 1 or (levels and bare & rest):
            return True
    return False


def title_level(title: str | None) -> tuple[str, str] | None:
    """(level, the title's words for it) when the title names exactly one level, else None. Pure."""
    t = title or ""
    if _ALL_LEVELS.search(t) or _levels_as_alternatives(t):
        return None
    found: dict[str, str] = {}
    for level, pattern in (("junior", _JUNIOR), ("mid", _MID), ("senior", _SENIOR)):
        m = pattern.search(t)
        if m:
            found[level] = m.group(0)
    associate = _ASSOCIATE.search(t)
    if associate:
        if set(found) == {"senior"}:
            return "mid", f"{found['senior']} {associate.group(0)}".strip()
        if not found:
            return "junior", associate.group(0)
    if len(found) == 1:
        level, words = next(iter(found.items()))
        return level, words
    if found:
        return None
    m = _NUMBER.search(t)
    if m:
        g = m.group(1).lower()
        return _number_level(_ROMAN.get(g) or int(g)), m.group(0)
    return None


def _range_level(signal: str | None) -> tuple[str, str] | None:
    text = signal or ""
    m = _YEARS_RANGE.search(text)
    if not m:
        return None
    return _range_level_for_match(text, m)


def _range_level_for_match(text: str, m: re.Match) -> tuple[str, str] | None:
    low, high = int(m.group(1)), int(m.group(2))
    if high < low or (low <= _ALL_LEVELS_LOW and high >= _ALL_LEVELS_HIGH):
        return None
    if _DEPENDS_ON_LEVEL.search(_sentence_from(text, m)):
        return None
    return _level_of_years((low + high) / 2), m.group(0)


def _sentence_from(text: str, m: re.Match) -> str:
    """The range and the rest of its sentence: up to the next full stop or line break."""
    end = re.search(r"[.\n]", text[m.end() :])
    return text[m.start() : m.end() + end.start()] if end else text[m.start() :]


def _sentence_around(text: str, m: re.Match) -> str:
    """The full sentence (or bullet line) containing match m (HIR-913)."""
    abbrev_spans = [a.span() for a in _ABBREV.finditer(text, 0, m.start())]
    start = 0
    for b in _SENTENCE_BREAK.finditer(text, 0, m.start()):
        if b.group(0) == "." and any(s <= b.start() < e for s, e in abbrev_spans):
            continue
        start = b.end()
    end_m = _SENTENCE_BREAK.search(text, m.end())
    end = end_m.start() if end_m else len(text)
    return text[start:end]


def _is_experience_range(sentence: str) -> bool:
    """True when the range's sentence is about role experience, not contract/age/history/path."""
    return bool(
        _EXPERIENCE_CONTEXT.search(sentence) and not _NON_EXPERIENCE_CONTEXT.search(sentence)
    )


def settle(
    title: str | None,
    level: str | None,
    basis: str | None,
    signal: str | None,
    text: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    """The (level, basis, signal) to store for a job (module docstring). Pure."""
    named = title_level(title)
    if named:
        if named[0] == level and basis:  # the reading already agrees: keep its own signal
            return level, basis, signal
        return named[0], "stated", named[1]
    if level and basis == "inferred":
        ranged = _range_level(signal)
        if ranged:
            return ranged[0], "inferred", signal
    if level is None:
        t = text or ""
        found = {
            m.group(0): m
            for m in _YEARS_RANGE.finditer(t)
            if _is_experience_range(_sentence_around(t, m))
        }
        if len(found) == 1:
            ranged = _range_level_for_match(t, next(iter(found.values())))
            if ranged:
                return ranged[0], "inferred", ranged[1]
    if level == "junior" and signal and _INTERNAL.search(signal) and not _JUNIOR.search(signal):
        return None, None, None
    if level == "senior" and basis == "stated" and signal and _SENIOR_ASSOCIATE.search(signal):
        return "mid", "stated", signal
    return level, basis, signal
