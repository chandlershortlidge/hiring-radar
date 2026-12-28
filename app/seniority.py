"""One seniority rule applied after the model's reading (HIR-537).

The model reads seniority from the posting, but the same kind of title or range came out
differently from job to job: "(Senior) X" was senior, null or mid; "2–5 years" was read
at its lowest number and came out junior; "Engineer 5" and "Engineer 1" were null; an
"Associate" title was senior; "Internal Acceleration" read as an intern. Chandler's ticket
(2026-12-01): one rule, applied after the reader, the same for every job.

Does: `settle(title, level, basis, signal, text)` gives the (level, basis, signal) to store.
  1. The title decides when it names one level: "(Senior)", Senior, Sr., Staff, Principal,
     Lead, Head → senior ("Member of Technical Staff" is not "Staff"); "(Intern)", Intern,
     Internship, Werkstudent(in), Working Student / Workingstudent, Praktikum,
     Pflichtpraktikum, Praktikant(in) → intern (always "stated"); "(Junior)", Junior, Jr.,
     Graduate, Entry level, Trainee → junior; a level number after the role ("Engineer 1"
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
  3. "Internal" is not "intern": an intern or junior reading whose only signal is the word
     "internal" is dropped to no level. "intern" is also never "inferred".
  4. An Associate is never senior in the posting text either: a senior reading the model
     stated from a sentence naming a "Senior Associate" ("As a Senior Associate, you
     will...") is mid, as the same words in the title are (HIR-747, job 3747). Checked
     after the years range, which only applies to an inferred reading.

Does NOT: call a model, change the model's instructions (the prompt and LABELING.md match
this midpoint rule as of HIR-634; this rule still enforces it on what is stored), touch the
database, or change German, degree or production.

Invariants: pure; a level always has a basis, "stated" always has a signal, and "intern" is
only ever "stated" (the database checks both, app/invariants.py).
"""

import re

_INTERN = re.compile(
    r"\(intern\)|\bintern(?:ship)?\b|\bwerkstudent(?:in|en)?\b"
    r"|\bworking[\s-]*student\b|\b(?:pflicht)?praktik(?:um|ant(?:in|en)?)\b",
    re.I,
)
_JUNIOR = re.compile(
    r"\(junior\)|\bjunior\b|\bjr\.?(?=\s|$)|\bgraduate\b|\bentry[\s-]level\b|\btrainee\b",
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
# Bounded full-sentence context for the level-is-None text fallback (HIR-913).
_SENTENCE_WINDOW = 200
_SENTENCE_BREAK = re.compile(r"[.!?\n;•✓]")
# Dots inside common abbreviations, tech names, and versions do not split sentences.
_NON_BREAK_TOKEN = re.compile(
    r"\b(?:e\.g|i\.e|z\.b|d\.h|u\.a|b\.sc|m\.sc|ph\.d|u\.s|u\.k"
    r"|mind|min|max|ca|approx|bzw|inkl|incl|ggf|evtl|etc|vs|dr)\."
    r"|\b[a-z][a-z0-9]*\.js\b|\basp\.net\b|(?<!\w)\.net\b"
    r"|\b\d+\.(?:\d+|x)\b",
    re.I,
)
# Positive evidence of role experience, after removing non-role phrases (e.g. UX, medical Praxis).
_EXPERIENCE_CONTEXT = re.compile(
    r"\bexperience\b|erfahrung(?:en)?\b|berufspraxis\b|\bpraxis\b|ervaring\b"
    r"|\bbackground\b(?!\s+check)",
    re.I,
)
_NON_ROLE_TERM = re.compile(
    r"\b(?:user|customer|developer|candidate|employee|patient|guest)\s+experience\b"
    r"|\b(?:arzt|zahnarzt|facharzt|tierarzt|medizinische\w*|ärztliche\w*|klinische\w*)"
    r"[\s-]*praxis\b|\bmedical\s+praxis\b"
    r"|\b(?:in|bei|aus)\s+(?:unserer|der|einer|seiner)\s+praxis\b",
    re.I,
)
_QUAL = (
    r"(?:(?:over|more\s+than|at\s+least|up\s+to|between|approx\.?|about|around|roughly|combined"
    r"|a|an|ca\.?|etwa|mind\.?|über|mehr\s+als|bis\s+zu|rund)\s+){0,2}"
)
# Reject ranges immediately introduced by contract, age, company-history, or horizon wording.
_NON_EXP_BEFORE = re.compile(
    r"(?:"
    # Contract length
    r"\b(?:contract(?:\s+(?:lasts|lasting)(?:\s+(?:for|of))?|\s+(?:is\s+)?(?:for|of|length|duration|term|period)"
    r"|(?:\s+is)?\s*:)"
    r"|fixed[\s-]term(?:\s+(?:contract|position|role))?(?:\s+(?:for|of))?"
    r"|vertrag(?:slaufzeit)?(?:\s+(?:läuft(?:\s+(?:für|über|auf))?|für|von|über|auf)|:)"
    r"|(?:projekt)?laufzeit(?:\s+(?:von|für|über|ist|beträgt)|:)?"
    r"|befristet\w*(?:\s+(?:vertrag|stelle|position))?(?:\s+(?:für|von|über|auf))?)"
    # Age
    r"|\b(?:ages?|aged(?:\s+between)?|alter\s+(?:zwischen|von))"
    # Company / team / past history
    r"|\b(?:founded|gegründet|seit|track\s+record\s+of"
    r"|(?:over|in|during)\s+the\s+(?:past|last)"
    r"|in\s+den\s+(?:letzten|vergangenen)|über\s+die\s+letzten"
    r"|(?:company|firm|familienunternehmen|unternehmen)\s+(?:with|mit)"
    r"|(?:we|our\s+(?:(?:\w+\s+)?team|startup|company|firm|founders|org(?:anization)?)"
    r"|the\s+(?:company|team|firm|startup)"
    r"|unser(?:e|en|er)?\s+(?:(?:\w+\s+)?team|firma|unternehmen|startup|gründer)"
    r"|gründer|wir)"
    r"\s+(?:already\s+|collectively\s+|combined\s+)?"
    r"(?:have|has|brings?|had|hat|bringt|bringen|verfügt\s+über|verfügen\s+über|haben))"
    # Career-path / future horizon
    r"|\b(?:within|innerhalb\s+von|(?:over|in|for)\s+the\s+next|in\s+den\s+nächsten"
    r"|(?:grow|reach|become|advance|progress|promote\w*|entwickel\w*)\b[^.,;]{0,25}\bin)"
    r")\s+" + _QUAL + r"$",
    re.I,
)
# Inviting a candidate to join/support our company with X years of experience is a role requirement.
_JOIN_COMPANY = re.compile(
    r"\b(?:join|support|help|strengthen|verstärke\w*|unterstütze\w*)"
    r"\s+(?:our|unser(?:e|en|er)?)\s+"
    r"(?:company|firm|familienunternehmen|unternehmen)\s+(?:with|mit)\s+" + _QUAL + r"$",
    re.I,
)
_AFTER_INTRO = r"(?:[,:]\s*)?(?:(?:e\.g\.?|i\.e\.?|z\.b\.?|such\s+as),?\s+)?(?:\(\s*)?"
# Reject ranges immediately followed by contract, age, or "ago" wording.
_NON_EXP_AFTER = re.compile(
    r"^\s*(?:"
    + _AFTER_INTRO
    + r"(?:(?:fixed[\s-]term\s+)?(?:contract\b(?![\s-]+(?:management|negotiation|administration"
    r"|drafting|review|law|operations|lifecycle)\b)|vertrag\b)"
    r"|(?:fixed[\s-]term|befristet\w*)\b)"
    r"|dauernd\w*\s+vertrag\b"
    r"|(?:old|ago|alt(?:e[rn]?|es)?)\b"
    r")",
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
    patterns = (("intern", _INTERN), ("junior", _JUNIOR), ("mid", _MID), ("senior", _SENIOR))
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
    for level, pattern in (
        ("intern", _INTERN),
        ("junior", _JUNIOR),
        ("mid", _MID),
        ("senior", _SENIOR),
    ):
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
    m = _YEARS_RANGE.search(signal or "")
    if not m:
        return None
    low, high = int(m.group(1)), int(m.group(2))
    if high < low or (low <= _ALL_LEVELS_LOW and high >= _ALL_LEVELS_HIGH):
        return None
    if _DEPENDS_ON_LEVEL.search(_sentence_from(signal or "", m)):
        return None
    return _level_of_years((low + high) / 2), m.group(0)


def _sentence_from(text: str, m: re.Match) -> str:
    """The range and the rest of its sentence, preserving abbreviations and tech dots."""
    return m.group(0) + _sentence_around(text, m)[1]


def _sentence_around(text: str, m: re.Match) -> tuple[str, str]:
    """(before, after) for m inside a bounded window of its sentence/bullet (HIR-913)."""
    lo = max(0, m.start() - _SENTENCE_WINDOW)
    hi = min(len(text), m.end() + _SENTENCE_WINDOW)
    win = text[lo:hi]
    rel_start, rel_end = m.start() - lo, m.end() - lo
    non_breaks = [t.span() for t in _NON_BREAK_TOKEN.finditer(win)]

    def is_break(b: re.Match) -> bool:
        if b.group(0) != ".":
            return True
        pos = b.start()
        return not any(s <= pos < e for s, e in non_breaks)

    start = 0
    for b in _SENTENCE_BREAK.finditer(win, 0, rel_start):
        if is_break(b):
            start = b.end()
    end = len(win)
    for b in _SENTENCE_BREAK.finditer(win, rel_end):
        if is_break(b):
            end = b.start()
            break
    return win[start:rel_start], win[rel_end:end]


def _is_experience_range(before: str, after: str) -> bool:
    """True when m's immediate context is about role experience, not contract/age/history/path."""
    if (_NON_EXP_BEFORE.search(before) and not _JOIN_COMPANY.search(before)) or (
        _NON_EXP_AFTER.search(after)
    ):
        return False
    cleaned = _NON_ROLE_TERM.sub(" ", f"{before} {after}")
    return bool(_EXPERIENCE_CONTEXT.search(cleaned))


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
        if named[0] == level and basis and (level != "intern" or basis == "stated"):
            # the reading already agrees: keep its own signal
            return level, basis, signal
        return named[0], "stated", named[1]
    if level == "intern" and basis != "stated":
        level = basis = signal = None
    if level and basis == "inferred":
        ranged = _range_level(signal)
        if ranged:
            return ranged[0], "inferred", signal
    if (
        level in ("intern", "junior")
        and signal
        and _INTERNAL.search(signal)
        and not (_INTERN.search(signal) or _JUNIOR.search(signal))
    ):
        level = basis = signal = None
    if level is None:
        t = text or ""
        found: dict[tuple[int, int], tuple[str, bool]] = {}
        for m in _YEARS_RANGE.finditer(t):
            before, after = _sentence_around(t, m)
            if not _is_experience_range(before, after):
                continue
            key = (int(m.group(1)), int(m.group(2)))
            depends = bool(_DEPENDS_ON_LEVEL.search(after))
            if key in found:
                # Any level-dependent occurrence silences that range regardless of order.
                prev_raw, prev_depends = found[key]
                found[key] = (prev_raw, prev_depends or depends)
            else:
                found[key] = (m.group(0), depends)
        if len(found) == 1:
            (low, high), (raw, depends) = next(iter(found.items()))
            if (
                not depends
                and high >= low
                and not (low <= _ALL_LEVELS_LOW and high >= _ALL_LEVELS_HIGH)
            ):
                return _level_of_years((low + high) / 2), "inferred", raw
    if level == "senior" and basis == "stated" and signal and _SENIOR_ASSOCIATE.search(signal):
        return "mid", "stated", signal
    return level, basis, signal
