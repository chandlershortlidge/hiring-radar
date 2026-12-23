"""Decide whether a new posting is one we already have.

Does: normalize company names and titles into comparison keys, measure text similarity
between job descriptions, and pick the best existing match for a new posting.

Does NOT: read or write the database (callers pass candidate rows in), or know about
sources — "same source id" short-circuiting happens in ingest before this runs.

Invariants: pure and deterministic; similarity is symmetric and in [0, 1]; a match within
one company (the same `company_key`) requires one of three tests, so two different roles at
one company never merge on company alone. The three: an exact `title_key` match (same company, byte-
identical normalized title — HIR-108: a feed-quirk rewrite of the same posting can diverge
from the original text almost completely, so this path needs no text corroboration at all);
Jaccard >= THRESHOLD; or — for the aggregator-snippet case, where one source stores a short
extract of a posting another stores in full — the shorter text almost entirely contained in
the longer one, with the title corroborating. See `is_same_posting`. A *non-identical* title
is still never enough on its own — only an exact normalized match skips the text test, and
one narrow extension of it (HIR-117): the same posting in German and in English, whose
titles differ only by a bracketed work-mode tag such as "(on-site)" / "(vor Ort)". And the
two text tests never run for titles that name different roles (HIR-776, `titles_conflict`):
another level, another kind of role, one title plus a specialism, team or place, or two
titles alike but for one later piece (sibling specialisms or teams, HIR-877).
Under a name that posts for many employers (a recruiter's own board such as Clera's, a "via
<recruiter>" mark, "Unnamed client"; HIR-817) neither title-only path applies: one title
there can be several employers' jobs, so the texts must agree.

Across two different company names (HIR-538) a match needs much more: both names non-blank,
the shorter title's words all in the longer one, enough text to mean something, and the texts
near-identical or one wholly inside the other. That is the same posting reposted by a job
board or a recruiter under its own name. See `is_repost_elsewhere`.
"""

import re
from dataclasses import dataclass
from functools import lru_cache

THRESHOLD = 0.7  # shingle Jaccard at or above this = same posting
SHINGLE = 3  # words per shingle

# The second path: a short text wholly inside a long one. Jaccard cannot see this, because
# the union it divides by grows with the longer text — Cloover's snippet sat at 0.68 against
# the full posting it is a literal prefix of. Containment is 1.0 there. All three guards
# below are needed together; the numbers come from the 246 stored jobs (HIR-113):
CONTAINED = 0.9  # of the shorter text's shingles must appear in the longer one...
MIN_CONTAINED = 60  # ...which must itself be at least this many shingles (~60 words),
#    since less text than that cannot establish identity; and
TITLE_CONTAINED = 1.0  # every word of the shorter title must appear in the longer one.
#    Without this last guard two different pplwise roles sharing a
#    recruiter's boilerplate reach containment 0.93 and would merge.
# The tag without slashes, "(fmd)" or "(mwd)" (HIR-829), counts only in brackets and only as
# m and f/w in either order, then d or x. Other orders and letters name a subject: "(MDX)" is
# a file format, "(DFM)" design for manufacturing, "(FDM)" a 3D-printing method.
# HIR-889: the other ways one tag is written are dropped too. In brackets: up to four
# letters, "div"/"divers" for d, "|" for "/" ("(m/w/d/x)", "(m/w/divers)", "(m|w|d)"), "(gn)",
# "(all gender)". Without brackets only the slashed m-and-f/w-then-d-or-x form ("AI Engineer
# m/w/d"), which nothing else is written as. The German ending for the female form glued to a
# word ("Entwickler:in", "Entwickler/in", "Entwickler*in", "Entwickler(in)", "…:innen").
_GENDER_TAG = re.compile(
    r"\(\s*(?:divers|div|[mfwdx])\s*([/|]\s*(?:divers|div|[mfwdx])\s*){1,3}\)"
    r"|\(\s*(?:m[fw]|[fw]m)[dx]\s*\)"
    r"|\(\s*(?:gn|all\s+genders?)\s*\)|\ball\s+genders?\b"
    r"|(?<![\w/])(?:m\s*/\s*[fw]|[fw]\s*/\s*m)\s*/\s*(?:divers|div|[dx])(?:\s*/\s*[dx])?(?![\w/])"
    r"|(?<=[a-zäöüß])(?:[:*_]|/-?)in(?:nen)?(?![\w-])|(?<=[a-zäöüß])\(in(?:nen)?\)",
    re.I,
)
# "Working Student" is the English for "Werkstudent" (HIR-889): one level, written two ways.
# Also "Working-Student" (HIR-1177).
_WORKING_STUDENT = re.compile(r"\bworking[\s-]+students?\b", re.I)
_SUFFIX = re.compile(r"\b(gmbh|ag|se|inc\.?|ltd\.?|llc|co\.?|kg|ug|b\.?v\.?|s\.?a\.?)\b\.?", re.I)
_NONWORD = re.compile(r"[^a-z0-9]+")

# The translated twin (HIR-117): one posting stored once in English and once in German.
# No measure over words can see it (Cloover's pair read Jaccard 0.013), so the evidence is
# the title instead, as on the exact-title path, with only a bracketed work-mode tag allowed
# to differ, because that tag is the part of a title that gets translated ("(on-site)",
# "(vor Ort)"). A bracket that names anything else ("Werkstudent (Marketing)") is part of
# the role and has to match like the rest of the title.
_BRACKET = re.compile(r"\(([^()]*)\)|\[([^\[\]]*)\]")
_MODE_WORDS = frozenset(
    (
        "on site onsite on-site vor ort remote hybrid hybride homeoffice home office mobile mobiles "
        "arbeiten full time fulltime part parttime vollzeit teilzeit in and or und oder"
    ).split()
)
# The language of a posting, from words every posting in it uses and the other language
# never does. Words both languages share ("in", "an", "also", "will", "die") are left out.
_DE_WORDS = frozenset(
    (
        "und der das ist wir ihr ihre ihren ihrer mit für von zu auf bei ein eine einen einem "
        "einer nicht auch oder dich dein deine deinen uns unser unsere unseren werden wird sind "
        "im den dem des sowie über als du"
    ).split()
)
_EN_WORDS = frozenset(
    (
        "the and is we you your our with for of to on at not or are be this that from have "
        "will as by"
    ).split()
)
LANG_MIN = 8  # common words needed before a text is said to be in a language at all,
LANG_RATIO = 3.0  # and how many times the other language's count they must reach.

# Two different company names may only share a posting when their texts are this alike
# (HIR-538): the aggregator repost. Well above THRESHOLD, because nothing else (no shared
# company) vouches for the pair.
ELSEWHERE = 0.9

# A recruiter's own board (`employer.is_recruiter_board`, HIR-965, HIR-1235): the same title is
# not enough there (HIR-817), because a recruiter posts different clients' jobs under one title,
# but a job taken down and posted again with its sentences reworded keeps the title while sharing
# much less wording than the 0.7 bar. On 19 Dec 2026 a human review of Clera's four kept-apart
# same-title pairs (HIR-1179) showed all four were reworded reposts reading 0.14–0.26, while
# Clera's different jobs under one title read 0.01–0.04. 0.1 sits between the two groups with room
# on both sides, and applies only under one exact title on a recruiter's own board.
RECRUITER_SAME_TITLE = 0.1

# Words that end a company name without naming a different employer (HIR-538): legal forms
# beyond the ones _SUFFIX already removes, group/holding words, and country or region
# branches ("AWS EMEA SARL", "Google Germany", "Control Risks Group Holdings Ltd"). Removed
# only from the end of the name, and never the name's last word.
_TRAILING = frozenset(
    (
        "gmbh ag se inc ltd llc co kg ug bv sa sarl sas sl srl spa plc limited corp corporation "
        "nv ab oy pte pty kgaa mbh holding holdings group "
        "emea europe eu dach germany deutschland uk us usa ireland france netherlands international"
    ).split()
)

# One employer known under two names, as seen in stored jobs (HIR-526's audit). Keys and
# values are names after the rest of company_key has run. Add a pair only from a split
# actually seen; a wrong pair merges two employers' postings.
_ALIASES = {
    "aws": "amazonwebservices",
    "ernstandyoung": "ey",
    "ernstyoung": "ey",
    "facebook": "meta",
    "metaplatforms": "meta",
}


# Titles that name a different role (HIR-776). One employer's postings share most of their
# text (its boilerplate), so at one company the text paths matched pairs like DoorDash
# "Senior ML Engineer, Drive" / "Senior ML Scientist, Applied Causal Inference" and OpenAI
# "Applied Scientist, Life Sciences - Genomics" / "Applied Scientist, Life Sciences". A pair
# is refused before any text test when the titles disagree on level, on the kind of role, or
# when one title is the other plus a whole extra piece (a specialism, team or place).
_LEVELS = {
    "intern": "intern",
    "internship": "intern",
    "werkstudent": "werkstudent",
    "werkstudentin": "werkstudent",
    "junior": "junior",
    "jr": "junior",
    "senior": "senior",
    "sr": "senior",
    "staff": "staff",
    "principal": "principal",
    "lead": "lead",
    "head": "head",
    "director": "director",
    "distinguished": "distinguished",
}
_LEVEL_WORDS = frozenset(_LEVELS.values())
_ROLE_NOUNS = frozenset(
    "engineer scientist analyst researcher architect developer designer manager consultant "
    "entwickler berater".split()
)


@lru_cache(maxsize=1)
def _job_word_re() -> re.Pattern[str]:
    """A word that names a job on its own, with its "s" and "-in" endings: the union of
    app/titles.py's job-noun list (imported lazily to avoid a titles -> employer -> dedup
    import cycle, without copying the list) and _ROLE_NOUNS (which also has "designer" and
    "berater", and itself stays unchanged because it decides when two titles name different
    kinds of role; HIR-1177)."""
    from app.titles import _JOB_NOUN

    return re.compile(
        rf"(?:{_JOB_NOUN}|(?:{'|'.join(sorted(_ROLE_NOUNS))})(?:s|in)?)",
        re.I,
    )


# Where a title's pieces split: brackets, a comma, a dash or bar with spaces around it, a
# slash, a colon. "Production-Grade" keeps its hyphen; "AI/UI" splits.
_PIECE_SPLIT = re.compile(r"[()\[\],/|:;]|\s[-–—]\s")
# A numbered level closing a piece of the title: "AI Engineer II", "Software Engineer 3"
# (HIR-877), "Software Engineer L5" (HIR-966). Only at a piece's end or right after a role
# noun ("Software Engineer II Backend", HIR-966), so "3D Artist" or "I/O" never count.
_NUMBERED_LEVELS = frozenset("1 2 3 4 5".split()) | frozenset(f"l{n}" for n in range(1, 10))
# One word written another way in a title (HIR-967): a Roman numeral as its digit, so
# "Software Engineer II" / "Software Engineer 2" compare as the same title.
_SPELLINGS = {
    "i": ("1",),
    "ii": ("2",),
    "iii": ("3",),
    "iv": ("4",),
    "v": ("5",),
}
# A field written out as its short form (HIR-967), so "Data Scientist, GenAI" / "Data
# Scientist, Generative AI" compare as the same title. Short, not long (HIR-1177): written
# out, "GenAI" brought in the word "AI", which every AI title has, so "AI Engineer, GenAI"
# shared a word with "AI Engineer" and lost the rule that keeps a title plus a specialism
# apart; and "AI/ML" / "AI/NLP" stopped reading as one word swapped for another.
_SHORT_FORMS = {("machine", "learning"): "ml", ("generative", "ai"): "genai"}
# A slash between two AI-field short forms ("AI/ML", "ML/AI", "GenAI/LLM") joins one field,
# not two pieces (HIR-967): split there, "AI/ML Engineer, Growth & Customer Impact" got a
# piece "AI" it shared with "AI/ML Engineer: Growth Models", and two shared pieces beside a
# reworded headline read as siblings. Any other slash still splits ("Early Careers AI/UI").
_FIELD_SLASH = re.compile(
    r"(?i)\b(ai|ml|genai|llms?|nlp|dl)\s*/\s*(?=(?:ai|ml|genai|llms?|nlp|dl)\b)"
)


def _short_forms(words: list[str]) -> tuple[str, ...]:
    """`words` with Roman numerals as digits and a written-out field as its short form
    ("machine learning" -> "ml", "generative ai" -> "genai")."""
    out: list[str] = []
    i = 0
    while i < len(words):
        pair = tuple(words[i : i + 2])
        if pair in _SHORT_FORMS:
            out.append(_SHORT_FORMS[pair])
            i += 2
            continue
        out.extend(_SPELLINGS.get(words[i], (words[i],)))
        i += 1
    return tuple(out)


def _fold(s: str) -> str:
    """`s` with letter case removed, the same way however the text was capitalized.

    Not `lower()`: German writes "ß" as "SS" in capitals, so "Großkunden" and "GROSSKUNDEN"
    lower to different strings and the same posting in capitals stopped matching itself
    (HIR-333, found by tests/test_dedup_properties.py). Upper-casing first and then
    case-folding gives one answer for every way of capitalizing a text; for plain a-z and
    for ä, ö, ü it is exactly what `lower()` gave.
    """
    return s.upper().casefold()


@lru_cache(maxsize=65536)
def company_key(company: str | None) -> str:
    """The company name as dedup compares it: case, spaces and punctuation gone, legal
    forms and branch words dropped from the end, a leading "the" dropped, known second
    names mapped to one (HIR-538). So "Alexander Thamm" and "alexanderthamm" are one
    company, and so are "AWS EMEA SARL" and "Amazon Web Services". Empty means blank."""
    s = _fold(company or "")
    s = _SUFFIX.sub(" ", s)
    words = _NONWORD.sub(" ", s).split()
    if len(words) > 1 and words[0] == "the":
        words = words[1:]
    while len(words) > 1 and words[-1] in _TRAILING:
        words = words[:-1]
    key = "".join(words)
    return _ALIASES.get(key, key)


@lru_cache(maxsize=65536)
def title_key(title: str) -> str:
    s = _GENDER_TAG.sub(" ", _fold(title))
    return _NONWORD.sub(" ", s).strip()


def _words(text: str) -> list[str]:
    return _NONWORD.sub(" ", _fold(text)).split()


@lru_cache(maxsize=16384)
def shingles(text: str, n: int = SHINGLE) -> frozenset[str]:
    """The text's word n-grams. Cached (HIR-591): the stored-job duplicate scan compares
    each open job with every job kept before it, so without the cache each posting's
    shingles were rebuilt on every comparison and the scan on the live site's few thousand
    open jobs ran past the repair workflow's 20-minute limit. Frozen, so a caller can never
    change the cached copy another caller gets."""
    w = _words(text)
    if len(w) < n:
        return frozenset({" ".join(w)}) if w else frozenset()
    return frozenset(" ".join(w[i : i + n]) for i in range(len(w) - n + 1))


def similarity(a: str, b: str) -> float:
    sa, sb = shingles(a), shingles(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def containment(a: str, b: str) -> float:
    """How much of the shorter text appears in the longer one: |A∩B| / min(|A|,|B|).

    Symmetric, in [0, 1], and 1.0 when either text's shingles are a subset of the other's.
    """
    sa, sb = shingles(a), shingles(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / min(len(sa), len(sb))


def titles_agree(a: str, b: str) -> bool:
    """Every word of the shorter normalized title is in the longer one. Cheap: callers use
    it to pick which stored jobs are worth a text comparison across company names."""
    return _title_containment(a, b) >= TITLE_CONTAINED


@lru_cache(maxsize=65536)
def _title_words(title: str) -> frozenset[str]:
    return frozenset(title_key(title).split())


def _title_containment(a: str, b: str) -> float:
    wa, wb = _title_words(a), _title_words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / min(len(wa), len(wb))


def _spelled_title_containment(a: str, b: str) -> float:
    """`_title_containment` over the words as the sibling check writes them: "II" as "2",
    "Generative AI" as "GenAI" (HIR-1177), so a short copy on a job site that also spells
    the title another way still finds the full posting."""
    wa, wb = _conflict_words(a), _conflict_words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / min(len(wa), len(wb))


def _same_title(a: str, b: str) -> bool:
    """The same normalized title, "&" and "and" counted as one (HIR-1177): a recruiter's
    repost wrote "Research & Product" where the first said "Research and Product"."""
    ka, kb = title_key(a.replace("&", " and ")), title_key(b.replace("&", " and "))
    return bool(ka) and ka == kb


def language(text: str) -> str | None:
    """ "de", "en", or None when the text is too short or too mixed to say. Offline: counts
    common words of each language, no model call. Used only to recognise a translated twin."""
    words = _words(text)
    de = sum(w in _DE_WORDS for w in words)
    en = sum(w in _EN_WORDS for w in words)
    if de >= LANG_MIN and de >= LANG_RATIO * en:
        return "de"
    if en >= LANG_MIN and en >= LANG_RATIO * de:
        return "en"
    return None


def _drop_mode_tag(match: re.Match) -> str:
    inner = match.group(1) if match.group(1) is not None else match.group(2)
    words = re.split(r"[\s/,&+-]+", _fold(inner).strip())
    words = [w for w in words if w]
    return " " if words and all(w in _MODE_WORDS for w in words) else match.group(0)


def title_core(title: str) -> str:
    """`title_key` with any bracketed work-mode tag removed: "AI Specialist (on-site)" and
    "AI Specialist (vor Ort)" share one core; "Werkstudent (Marketing)" keeps its bracket."""
    return title_key(_BRACKET.sub(_drop_mode_tag, title))


def is_translated_twin(title_a: str, text_a: str, title_b: str, text_b: str) -> bool:
    """The same posting, stored once in German and once in English (HIR-117)? Both texts
    must be clearly in a language and the two languages must differ, and the titles must be
    identical once a bracketed work-mode tag is removed. Like the exact-title path it asks
    nothing more of the text, because a translation shares almost no words with its original.
    A same-language pair never passes here: its text can speak for itself."""
    core = title_core(title_a)
    if not core or core != title_core(title_b):
        return False
    la, lb = language(text_a), language(text_b)
    return la is not None and lb is not None and la != lb


def _abbreviates(word: str, piece: list[str]) -> bool:
    """Is `word` the initials of a run of at least two words in `piece`? "fde" for "sr
    forward deployed engineer", "ml" for "senior machine learning engineer"."""
    if len(word) < 2 or not word.isalpha():
        return False
    initials = "".join(w[0] for w in piece)
    return len(piece) >= 2 and word in initials


@lru_cache(maxsize=65536)
def _title_piece_words(title: str, keep_abbreviations: bool = False) -> tuple[tuple[str, ...], ...]:
    """The title's pieces as word lists, in order, gender tags and bracketed work-mode tags
    removed, level words written one way ("Sr." and "Senior" are both "senior", HIR-966),
    Roman numerals as digits and "Machine Learning" / "Generative AI" as "ML" / "GenAI"
    (HIR-967, HIR-1177), "Working Student"
    as "Werkstudent" (HIR-889), a slash between
    AI-field short forms ("AI/ML") not splitting, and a one-word piece that only abbreviates the piece before it dropped ("Forward
    Deployed Engineer (FDE)" is one piece, HIR-966) unless `keep_abbreviations`."""
    s = _GENDER_TAG.sub(" ", _BRACKET.sub(_drop_mode_tag, title))
    s = _WORKING_STUDENT.sub("werkstudent", s)
    s = _FIELD_SLASH.sub(r"\1 ", s)
    pieces: list[tuple[str, ...]] = []
    before: list[str] = []  # the piece before, as written: "ML" abbreviates "Machine Learning"
    for p in _PIECE_SPLIT.split(s):
        raw = [_LEVELS.get(w, w) for w in _NONWORD.sub(" ", _fold(p)).split()]
        if not raw:
            continue
        if not keep_abbreviations and len(raw) == 1 and before and _abbreviates(raw[0], before):
            before = raw
            continue
        before = raw
        pieces.append(_short_forms(raw))
    return tuple(pieces)


def _conflict_words(title: str) -> frozenset[str]:
    """Every word of the title's pieces: `_title_words` with levels written one way, and
    work-mode tags and abbreviation pieces left out (HIR-966)."""
    return frozenset(w for p in _title_piece_words(title) for w in p)


def _title_pieces(title: str) -> list[frozenset[str]]:
    """The title's pieces as word sets, gender tags and bracketed work-mode tags removed:
    "Applied Scientist, Life Sciences - Genomics" -> {applied, scientist}, {life, sciences},
    {genomics}."""
    return [frozenset(p) for p in _title_piece_words(title)]


def _abbreviation_pieces(title: str) -> frozenset[str]:
    """The one-word pieces `_title_piece_words` drops as abbreviations: {"fde"} for
    "Forward Deployed Engineer (FDE) - Life Sciences"."""
    kept = {p for p in _title_piece_words(title, True) if len(p) == 1}
    return frozenset(p[0] for p in kept - set(_title_piece_words(title)))


# Words that do not name a specialism when one title adds them to a piece: "&" written
# out, or "Team" ("Search & Ranking Team" is "Search Ranking"). HIR-1177: nor does
# widening a place or a market by a word ("New York City", "San Francisco Bay Area",
# "Enterprise Customers") or "the" in front ("The Public Sector").
_FILLER = frozenset(
    {"and", "und", "team", "the", "city", "bay", "area", "region", "customers", "clients"}
)


def _adds_a_specialism(pa: list[frozenset[str]], pb: list[frozenset[str]]) -> bool:
    """Two titles alike but for pieces where one only adds words to the other: "…,
    Healthcare & Life Sciences" / "…, Life Sciences", "…, Data & AI Platform" / "…,
    Platform" (HIR-1090). Filler words do not count, so "Healthcare and Life Sciences" is
    "Healthcare & Life Sciences". A reworded piece, where each side has words the other
    lacks ("Growth & Customer Impact" / "Growth Models"), is not this, and is left to the
    rest of the check."""
    if len(pa) != len(pb) or len(pa) < 2 or pa[0] != pb[0]:
        return False
    differ = [(a - _FILLER, b - _FILLER) for a, b in zip(pa, pb) if a - _FILLER != b - _FILLER]
    return bool(differ) and all(a < b or b < a for a, b in differ)


def _numbered_level(title: str) -> frozenset[str]:
    """The numbered levels in the title: closing a piece ("AI Engineer II" -> {ii}) or
    right after a role noun ("Software Engineer III Backend" -> {iii}, HIR-966)."""
    found = set()
    for p in _title_piece_words(title):
        if p[-1] in _NUMBERED_LEVELS:
            found.add(p[-1])
        found.update(
            w for prev, w in zip(p, p[1:]) if prev in _ROLE_NOUNS and w in _NUMBERED_LEVELS
        )
    return frozenset(found)


def _one_word_swapped(a: frozenset[str], b: frozenset[str]) -> bool:
    """Two pieces alike but for one word swapped for another: "Computational Chemistry" /
    "Computational Biology" (HIR-966). A reworded headline ("Growth & Customer Impact" /
    "Growth Models") changes more than one word, and is left to the text."""
    return len(a) == len(b) >= 2 and len(a - b) == 1


def _names_a_job(piece: frozenset[str]) -> bool:
    """Does this title piece hold a job noun or a level word, so it is a title of its own
    rather than a specialism? "KI Ingenieur", "Software Entwicklerin", "Data Berater",
    "UX Designerin", "Werkstudent KI": yes; "ML Platform", "GenAI": no."""
    job_word = _job_word_re()
    return any(job_word.fullmatch(w) or w in _LEVEL_WORDS for w in piece)


def _levels_differ(title_a: str, title_b: str) -> bool:
    """Do two titles disagree on seniority or numbered level (HIR-776, HIR-991)?

    Used by both `titles_conflict` (same company) and `is_repost_elsewhere` (across company
    names): a non-senior title whose words are a subset of a Senior title must never fold
    into the Senior job, even when the two postings share 97% of their text.
    """
    wa, wb = _conflict_words(title_a), _conflict_words(title_b)
    if {w for w in wa if w in _LEVELS} != {w for w in wb if w in _LEVELS}:
        return True
    return _numbered_level(title_a) != _numbered_level(title_b)


def titles_conflict(title_a: str, title_b: str) -> bool:
    """Do two non-identical titles at one company name different roles (HIR-776)? True when
    - their level words differ ("Senior" vs "Staff", or "Senior" vs none);
    - each names a kind of role the other lacks ("Engineer" vs "Scientist"); or
    - their numbered levels differ ("AI Engineer II" vs "III", or "II" vs none; HIR-877;
      also mid-title after a role noun or written "L4", HIR-966);
    - one title's words are all in the other, and the other has a whole piece none of whose
      words the first has: "- Genomics", "(Pharma)", ", Inference", "/UI", "(Europe)", or
      has every piece of the first and a further piece ("…, ML Platform" after "Machine
      Learning Engineer", HIR-1177); or
    - both have the same number of pieces and the same first piece, and the pieces that
      differ either share no word ("…, Drive" vs "…, Ads") or sit beside at least two
      shared pieces ("…, Life Sciences - Computational Chemistry" vs "… - Computational
      Biology") (HIR-877), or differ by one word swapped for another ("…, Computational
      Chemistry" vs "…, Computational Biology", HIR-966). Sibling postings share their text,
      so only the title tells them apart.
    - both carry the same abbreviation piece ("(FDE)") and one only adds words to a piece
      of the other ("… (FDE) - Healthcare & Life Sciences" / "… (FDE) - Life Sciences",
      HIR-1090): the abbreviation had kept these apart before HIR-966 dropped it.
    Before comparing, level words are written one way ("Sr." is "Senior") and a one-word
    piece that only abbreviates the piece before it ("(FDE)") is dropped (HIR-966). A two-piece title whose second piece was reworded but keeps a word ("…,
      Growth & Customer Impact" / "…: Growth Models", a board's new headline) is left to
      the text.
    A pair where each title has words the other lacks ("Senior Software Engineer, Berlin" /
    "Senior Software Engineer (Remote, AI SaaS)") is left to the text, as before: a board
    or feed rewriting a title is common, and the text decides. So is a longer title whose
    extra words sit inside a shared piece ("AI Engineering & Automation Specialist")."""
    wa, wb = _conflict_words(title_a), _conflict_words(title_b)
    if wa == wb:
        return False
    if _levels_differ(title_a, title_b):
        return True
    ra, rb = wa & _ROLE_NOUNS, wb & _ROLE_NOUNS
    if ra - rb and rb - ra:
        return True
    for short, long_words, short_title, long_title in (
        (wa, wb, title_a, title_b),
        (wb, wa, title_b, title_a),
    ):
        if short and short < long_words:
            long_pieces = _title_pieces(long_title)
            if any(not (piece & short) for piece in long_pieces):
                return True
            # HIR-1177: every piece of the shorter title is in the longer one, and the
            # longer adds a piece that names a specialism, repeating the field around a new
            # word: "Machine Learning Engineer" / "…, ML Platform". An added piece with a
            # job noun ("Ingenieur", "Specialist", "Entwicklerin") or a level word is a
            # whole title of its own, the same job named in another language ("Werkstudent
            # KI / Working Student AI", "KI-Ingenieur / KI Engineer", HIR-117), not this.
            short_pieces = _title_pieces(short_title)
            added = [p for p in long_pieces if p not in short_pieces]
            if (
                added
                and all(p in long_pieces for p in short_pieces)
                and not any(_names_a_job(p) for p in added)
            ):
                return True
    pa, pb = _title_pieces(title_a), _title_pieces(title_b)
    if _abbreviation_pieces(title_a) and (
        _abbreviation_pieces(title_a) == _abbreviation_pieces(title_b)
    ):
        if _adds_a_specialism(pa, pb):
            return True
    if len(pa) != len(pb) or len(pa) < 2 or pa[0] != pb[0]:
        return False
    differ = [i for i in range(len(pa)) if pa[i] != pb[i]]
    if not differ:  # the same pieces once a work-mode tag is dropped: one posting
        return False
    shared = len(pa) - len(differ)
    return shared >= 2 or all(
        not (pa[i] & pb[i]) or _one_word_swapped(pa[i], pb[i]) for i in differ
    )


def is_same_posting(
    title_a: str,
    text_a: str,
    title_b: str,
    text_b: str,
    threshold: float = THRESHOLD,
    title_alone: bool = True,
    same_title_threshold: float | None = None,
    freelance_a: bool = False,
    freelance_b: bool = False,
) -> bool:
    """Do these two postings (already known to be at the same company) say the same thing?

    True on any of three paths. First, an exact `title_key` match (HIR-108): the same
    company posting the byte-identical normalized title twice is itself strong enough
    evidence, because the text that made it into our DB can diverge almost completely for
    reasons that have nothing to do with the posting — Arbeitsagentur, for one, sometimes
    stores its own short auto-generated summary instead of the scraped page, which shares
    almost no wording with the full text of the same job (measured Jaccard as low as 0.007
    against the real pair this guards). A title that is merely *similar but not identical*
    still gets no such pass — it remains a supporting signal only, never sufficient alone
    (see `test_identical_title_without_company_match_never_merges`, which pins that a title
    match without the same company still never merges). Second, plain shingle Jaccard at or
    above `threshold`. Third, the containment path — the shorter text almost wholly inside
    the longer, long enough to mean something, and with the shorter title's words all
    present in the longer title. And one extension of the first path (HIR-117): the same
    posting in German and in English, titles identical but for a bracketed work-mode tag
    (`is_translated_twin`). Before either text path, titles that name different roles
    (`titles_conflict`, HIR-776) refuse the pair, however alike the texts.

    `title_alone=False` turns off the two paths that rest on the title alone (the exact
    title and the translated twin), so only the text paths remain. `find_match` passes it
    for a name that posts for many employers (HIR-817, `employer.posts_for_many`): a
    recruiter's board lists different employers' jobs under one title.

    `same_title_threshold` (HIR-965): with the exact same title, a Jaccard at or above this
    lower bar is enough. `find_match` passes RECRUITER_SAME_TITLE for a recruiter's own board,
    where a job posted again comes back with its sentences reworded.

    `freelance_a` / `freelance_b` (HIR-1079): when one posting is freelance and the other is
    permanent, the title-only paths do not apply, because `clean_title` removes "Freelance"
    from the displayed title; two such postings at one employer merge only when their texts
    agree.
    """
    same_contract = freelance_a == freelance_b
    if title_alone and same_contract:
        if title_key(title_a) and title_key(title_a) == title_key(title_b):
            return True
        if is_translated_twin(title_a, text_a, title_b, text_b):
            return True
    if titles_conflict(title_a, title_b):
        return False
    sim = similarity(text_a, text_b)
    if sim >= threshold:
        return True
    if (
        same_title_threshold is not None
        and same_contract
        and sim >= same_title_threshold
        and _same_title(title_a, title_b)
    ):
        return True
    sa, sb = shingles(text_a), shingles(text_b)
    if min(len(sa), len(sb)) < MIN_CONTAINED:
        return False
    return containment(text_a, text_b) >= CONTAINED and (
        _title_containment(title_a, title_b) >= TITLE_CONTAINED
        or _spelled_title_containment(title_a, title_b) >= TITLE_CONTAINED
    )


def is_repost_elsewhere(title_a: str, text_a: str, title_b: str, text_b: str) -> bool:
    """Is this the same posting stored under two different company names (HIR-538)?

    The case: a job board or recruiter reposts an employer's posting under its own name, or
    the employer's name arrives in a spelling company_key cannot join. With no shared company
    to vouch for the pair, all four must hold: the titles agree (`titles_agree`), their
    seniority and numbered levels agree (`not _levels_differ`, HIR-991 — a non-senior title
    whose words are a subset of a Senior title is still a separate role), each text has at
    least MIN_CONTAINED shingles (too little text cannot establish identity), and the texts
    are near-identical (Jaccard >= ELSEWHERE) or one is almost wholly inside the other
    (containment >= CONTAINED). There is no exact-title pass here: two employers may well
    use one title for different jobs.
    """
    if not titles_agree(title_a, title_b) or _levels_differ(title_a, title_b):
        return False
    sa, sb = shingles(text_a), shingles(text_b)
    if min(len(sa), len(sb)) < MIN_CONTAINED:
        return False
    common = len(sa & sb)
    return common / len(sa | sb) >= ELSEWHERE or common / min(len(sa), len(sb)) >= CONTAINED


@dataclass(frozen=True)
class Candidate:
    job_id: int
    company: str | None
    title: str
    description_text: str
    retired: bool = False
    freelance: bool = False


@dataclass(frozen=True)
class Match:
    job_id: int
    similarity: float  # the plain Jaccard, reported as measured — so a match found on the
    # containment path, or on an exact title_key match, can carry a
    # value far below THRESHOLD (even near 0). Informational.
    retired: bool = False  # True when matched via a retired copy's text (HIR-1111).


def find_match(
    company: str | None,
    title: str,
    description_text: str,
    candidates: list[Candidate],
    threshold: float = THRESHOLD,
    freelance: bool = False,
) -> Match | None:
    """The best existing job this posting is a copy of, or None.

    At the same normalized company, `is_same_posting`; at a different non-blank one, the
    stricter `is_repost_elsewhere` (HIR-538). A blank company never matches. Among several
    matches the highest Jaccard wins, so an exact repost is preferred to a contained snippet.

    Under a name that posts for many employers (a recruiter's own board, a "via" mark,
    "Unnamed client"; `employer.posts_for_many`, HIR-817) the same title is not enough: the
    texts have to agree too. On a recruiter's own board (`employer.is_recruiter_board`) they
    agree enough at RECRUITER_SAME_TITLE when the title is exactly the same (HIR-965): a job
    posted there again comes back reworded.

    A retired copy (`Candidate.retired=True`, HIR-1178) also requires the texts to agree:
    its old title alone must never pull a later, unrelated posting into the kept job.
    """
    ck = company_key(company)
    if not ck:
        return None
    # employer imports this module, so it is imported here, when first needed.
    from app.employer import is_recruiter_board, posts_for_many

    many = posts_for_many(company)
    board = RECRUITER_SAME_TITLE if is_recruiter_board(company) else None
    best: Match | None = None
    for c in candidates:
        other = company_key(c.company)
        if not other:
            continue
        if other == ck:
            title_alone = not (many or posts_for_many(c.company) or c.retired)
            if not is_same_posting(
                title,
                description_text,
                c.title,
                c.description_text,
                threshold,
                title_alone,
                same_title_threshold=board,
                freelance_a=freelance,
                freelance_b=c.freelance,
            ):
                continue
        elif not is_repost_elsewhere(title, description_text, c.title, c.description_text):
            continue
        s = similarity(description_text, c.description_text)
        if best is None or (s, not c.retired) > (best.similarity, not best.retired):
            best = Match(c.job_id, s, retired=c.retired)
    return best
