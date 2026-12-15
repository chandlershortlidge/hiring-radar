"""FROZEN: the first rule-based pay reader, exactly as it shipped with PR #468 (HIR-689,
live 2026-12-07 09:22 UTC until PR #473 replaced it on 2026-12-08). Kept only so the
clearing repair (HIR-706, app/job_facts.clear_loose_salaries) can recognise a stored salary
this version wrote: one it reads exactly as stored. Never used to read new pay; never edit
it, or it stops recognising what it wrote. The live reader is app/pay_text.py.

Its original docstring follows.

Read the pay a posting states, by fixed rules, when the facts reading leaves it empty (HIR-689).

Does: find every amount of money written in a posting ("64.000 - 104.000 €",
"Salaris: €4500 - €5500", "€43,000.00 to €60,500.00", "EUR 113,000 - EUR 141,251",
"€195,750 EUR", "$90K"), and return one salary {min, max, currency, period} with the
sentence that states it, but only when the posting's money says one thing.

Does NOT: choose. A posting with two different pay figures (one per level, one per
region, a range plus a higher "up to" figure, a salary plus a bonus) returns None: picking
one of them is the model's job (app/job_facts.py, which is told the job's location), and a
rule that picked would be guessing. Nor does it read pay with no currency sign or code.

Invariants (tests/test_pay_text_properties.py):
  - The returned quote is a piece of the posting text, character for character, so it
    passes the facts reading's own check that every fact is quoted from the posting.
  - min <= max, both positive; min is None only for "up to X" (HIR-570). A floor with no
    ceiling ("$90K+", "from €60,000", "starts at") is never stored: the facts table holds
    a top figure or both, never a bottom figure alone.
  - Every money amount in the posting is part of a sentence that names pay (salary,
    Gehalt, salaris, compensation, ...) and nothing else money-like (bonus, equity,
    budget, ...), and all such sentences read the same salary. Otherwise None.
  - Period: the sentence's own word ("pro Jahr", "per month", "/hour") when it has one.
    With none, by size, which leaves one reading in these currencies: a top figure of
    20,000 or more is a year, an amount of 1,000 to 9,999 is a month (no full-time job is
    paid that a year, nobody quotes that an hour). Anything else with no word is None.
"""

import re
from dataclasses import dataclass

CURRENCY = {"€": "EUR", "EUR": "EUR", "$": "USD", "USD": "USD", "US$": "USD", "£": "GBP",
            "GBP": "GBP", "CHF": "CHF"}  # fmt: skip
# Codes for money we do not store. They still count as money: a posting listing CAD and
# EUR pay has two figures, not one.
FOREIGN = ("CAD", "AUD", "NZD", "SGD", "INR", "JPY", "SEK", "NOK", "DKK", "PLN", "CZK")

_CODE = r"(?:EUR|USD|GBP|CHF|" + "|".join(FOREIGN) + r")"
# One amount: an optional currency before, the number, an optional k, an optional "+",
# an optional currency after. "CA$" / "A$" is a foreign dollar.
_AMOUNT = re.compile(
    r"(?P<pre>(?:[A-Z]{1,2}\$|US\$|\$|€|£)|\b" + _CODE + r"\b)?\s?"
    r"(?P<num>\d(?:[\d.,]*\d)?)"
    r"(?P<k>\s?[kK](?![A-Za-z]))?"
    r"(?P<plus>\s?\+)?"
    r"(?:\s?(?P<post>€|£|\$|\b" + _CODE + r"\b))?"
)
# What may stand between the two ends of a range.
_BETWEEN = re.compile(r"\s*(?:-|‐|‑|‒|–|—|―|−|to|bis|tot|and|und|en)\s*", re.I)
_UP_TO = re.compile(r"(?:up\s+to|bis\s+zu|tot\s+maximaal|maximal|max\.?)\s*$", re.I)
_FLOOR = re.compile(
    r"(?:from|starting\s+at|starts\s+at|at\s+least|minimum(?:\s+of)?|min\.?|ab|vanaf|mindestens)\s*$",
    re.I,
)

PAY_WORDS = re.compile(
    r"salar|gehalt|vergütung|verguetung|entgelt|salaris|loon|\bcompensation|\bpay\b|\bpaid\b"
    r"|\bwage|\blohn|total cash|base\b",
    re.I,
)
NOT_PAY = re.compile(
    r"bonus|budget|stipend|allowance|equity|stock|\brsu|\bote\b|on-target|commission|signing"
    r"|sign-on|relocation|revenue|funding|raised|valuation|million|billion|\bmio\b|zuschuss"
    r"|prämie|praemie|reimburs|discount|zuschlag|voucher|per employee",
    re.I,
)
PERIOD_WORDS = (
    ("hour", re.compile(r"per\s+hour|an\s+hour|/\s?h(?:ou)?r\b|hourly|pro\s+stunde|stündlich|per\s+uur", re.I)),
    ("month", re.compile(r"per\s+month|a\s+month|/\s?mo(?:nth)?\b|monthly|pro\s+monat|monatlich|im\s+monat|per\s+maand|maandelijks|p\.?\s?m\.?\b", re.I)),
    ("year", re.compile(r"per\s+year|a\s+year|/\s?y(?:ea)?r\b|per\s+annum|p\.?\s?a\.?\b|annual|yearly|pro\s+jahr|jährlich|im\s+jahr|jahresgehalt|per\s+jaar|jaarlijks|bruto\s+jaar", re.I)),
)  # fmt: skip

YEAR_FROM = 20_000
MONTH_RANGE = (1_000, 9_999)


@dataclass(frozen=True)
class Pay:
    min: int | None
    max: int
    currency: str
    period: str
    quote: str


def _number(raw: str, k: bool) -> int | None:
    """'64.000' 64000, '43,000.00' 43000, '4.500,00' 4500, '4500' 4500, '90' + k 90000."""
    s = raw
    m = re.fullmatch(r"(\d{1,3})((?:([.,])\d{3})(?:\3\d{3})*)(?:([.,])(\d{1,2}))?", s)
    if m and not (m.group(4) and m.group(4) == m.group(3)):
        whole = int(m.group(1) + re.sub(r"[.,]", "", m.group(2)))
        frac = m.group(5)
        if k:
            return None  # "64.000k" is not a way pay is written
        return whole + (1 if frac and int(frac.ljust(2, "0")) >= 50 else 0)
    m = re.fullmatch(r"(\d+)(?:[.,](\d{1,2}))?", s)
    if not m:
        return None
    if k:
        value = float(m.group(1) + "." + (m.group(2) or "0")) * 1000
        return int(round(value))
    frac = m.group(2)
    return int(m.group(1)) + (1 if frac and int(frac.ljust(2, "0")) >= 50 else 0)


def _currency(pre: str | None, post: str | None) -> str | None | bool:
    """The stored code, None for no sign at all, False for money we do not store (or two
    different signs on one amount)."""
    codes = set()
    for c in (pre, post):
        if not c:
            continue
        if c in CURRENCY:
            codes.add(CURRENCY[c])
        else:
            return False  # CA$, A$, CAD, ...
    if len(codes) > 1:
        return False
    return codes.pop() if codes else None


@dataclass
class _Amount:
    start: int
    end: int
    value: int | None
    currency: str | None | bool
    plus: bool
    k: bool


def _amounts(sentence: str) -> list[_Amount]:
    out = []
    for m in _AMOUNT.finditer(sentence):
        k = bool(m.group("k"))
        out.append(
            _Amount(
                m.start(),
                m.end(),
                _number(m.group("num"), k),
                _currency(m.group("pre"), m.group("post")),
                bool(m.group("plus")),
                k,
            )
        )
    return out


_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+(?=[A-ZÀ-Þ*(\[\"'])|\n+|\s+•\s+")


def _sentences(text: str):
    """(start, end) of each sentence or line of the text."""
    start = 0
    for m in _SENTENCE_END.finditer(text):
        yield start, m.start()
        start = m.end()
    yield start, len(text)


def _period(sentence: str, lo: int | None, hi: int) -> str | None:
    for name, words in PERIOD_WORDS:
        if words.search(sentence):
            return name
    if hi >= YEAR_FROM:
        return "year"
    if MONTH_RANGE[0] <= (lo if lo is not None else hi) and hi <= MONTH_RANGE[1]:
        return "month"
    return None


_UNREADABLE = object()


def _read_sentence(sentence: str):
    """The salary one sentence states, None when it states no money, _UNREADABLE when it
    states money this module will not turn into a salary."""
    found = _amounts(sentence)
    money = [a for a in found if a.currency is not None]
    if not money:
        return None
    # Pair each amount with the one after it when only a range word stands between: the
    # sign may sit on either end ("64.000 - 104.000 €", "€4500 - €5500").
    statements, i = [], 0
    while i < len(found):
        a = found[i]
        b = found[i + 1] if i + 1 < len(found) else None
        joined = b is not None and _BETWEEN.fullmatch(sentence[a.end : b.start]) is not None
        if joined and (a.currency is not None or b.currency is not None):
            statements.append((a, b))
            i += 2
        elif a.currency is not None:
            statements.append((a, None))
            i += 1
        else:
            i += 1  # a bare number: a year, a count, a street number
    if not PAY_WORDS.search(sentence) or NOT_PAY.search(sentence):
        return _UNREADABLE
    readings = set()
    for a, b in statements:
        cur = {x.currency for x in (a, b) if x is not None and x.currency is not None}
        if len(cur) != 1 or False in cur:
            return _UNREADABLE
        currency = cur.pop()
        if b is None:
            lo = hi = a.value
            if a.plus or _FLOOR.search(sentence[: a.start]):
                return _UNREADABLE  # a floor with no ceiling
            if _UP_TO.search(sentence[: a.start]):
                lo = None
        else:
            if a.plus or b.plus:
                return _UNREADABLE
            lo, hi = a.value, b.value
            if b.k and not a.k and lo is not None and lo < 1000:
                lo *= 1000  # "$150-200K"
        if hi is None or (lo is None and b is not None):
            return _UNREADABLE
        if hi <= 0 or (lo is not None and not 0 < lo <= hi):
            return _UNREADABLE
        period = _period(sentence, lo, hi)
        if period is None:
            return _UNREADABLE
        readings.add((lo, hi, currency, period))
    if len(readings) != 1:
        return _UNREADABLE
    return readings.pop()


def read_pay(text: str) -> Pay | None:
    """The one salary the posting states, or None (see the module docstring)."""
    if not isinstance(text, str) or not text:
        return None
    found, quote = set(), None
    for start, end in _sentences(text):
        sentence = text[start:end].strip()
        if not sentence:
            continue
        r = _read_sentence(sentence)
        if r is None:
            continue
        if r is _UNREADABLE:
            return None
        found.add(r)
        quote = quote or sentence
        if len(found) > 1:
            return None
    if not found:
        return None
    lo, hi, currency, period = found.pop()
    return Pay(lo, hi, currency, period, quote)
