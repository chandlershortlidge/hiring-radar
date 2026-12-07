"""Rules the rule-based pay reader keeps for any posting (HIR-689, AGENTS.md "Project rules":
a bug fixed in deterministic code adds a property test for the rule it broke).

The bug: pay written "64.000 - 104.000 €", "€43,000.00 to €60,500.00", "EUR 113,000 -
EUR 141,251" was not stored. The rules: an amount reads as itself however its thousands
and cents are written and wherever its sign sits; a posting whose money says two things
gives nothing; whatever is returned is quoted from the posting and is a sane salary.
"""

from hypothesis import given, strategies as st

from app.pay_text import read_pay

SIGNS = {"EUR": ("€", "EUR"), "USD": ("$", "USD"), "GBP": ("£", "GBP"), "CHF": ("CHF",)}


def fmt(n: int, style: str) -> str:
    if style == "plain":
        return str(n)
    if style == "comma":
        return f"{n:,}"
    if style == "comma_cents":
        return f"{n:,}.00"
    if style == "dot":
        return f"{n:,}".replace(",", ".")
    return f"{n:,}".replace(",", ".") + ",00"  # German with cents


@st.composite
def stated_range(draw):
    lo = draw(st.integers(20_000, 400_000))
    hi = draw(st.integers(lo, 500_000))
    cur = draw(st.sampled_from(sorted(SIGNS)))
    sign = draw(st.sampled_from(SIGNS[cur]))
    style = draw(st.sampled_from(("plain", "comma", "comma_cents", "dot", "dot_cents")))
    where = draw(st.sampled_from(("before", "after", "both_before", "both_after")))
    between = draw(st.sampled_from((" - ", "-", " – ", " to ", " bis ")))
    word = draw(st.sampled_from(("Salary", "Gehalt", "Salaris", "Base pay", "Compensation")))
    period = draw(st.sampled_from(("", " per year", " pro Jahr", " a year", " p.a.")))
    a, b = fmt(lo, style), fmt(hi, style)
    sep = "" if sign in "€$£" else " "
    if where == "before":
        rng = f"{sign}{sep}{a}{between}{b}"
    elif where == "after":
        rng = f"{a}{between}{b} {sign}"
    elif where == "both_before":
        rng = f"{sign}{sep}{a}{between}{sign}{sep}{b}"
    else:
        rng = f"{a} {sign}{between}{b} {sign}"
    return f"{word}: {rng}{period}", (lo, hi, cur, "year")


FILLER = st.sampled_from(
    (
        "We build search for lawyers.",
        "You have 5+ years of Python.",
        "Apply by 17.12.2026.",
        "Our office is at Marie-Curie-Straße 24-28.",
        "Team of 40+ people in 3 countries.",
        "",
    )
)


@given(stated_range(), FILLER, FILLER)
def test_an_amount_reads_as_itself_however_it_is_written(stated, before, after):
    line, want = stated
    text = "\n".join(x for x in (before, line, after) if x)
    pay = read_pay(text)
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == want, text
    assert pay.quote in text


@given(stated_range(), stated_range())
def test_two_different_salaries_give_nothing(one, two):
    if one[1] == two[1]:
        return
    assert read_pay(one[0] + "\n" + two[0]) is None


@given(
    st.lists(
        st.one_of(
            FILLER,
            stated_range().map(lambda s: s[0]),
            st.sampled_from(
                (
                    "Salary: $90K+ USD.",
                    "Salary: Up to £90,000 per year.",
                    "Pay: $28—$68 per hour.",
                    "Salaris: €4500 - €5500",
                    "A €1,000 learning budget.",
                    "United States: $239,033 USD",
                    "Salary: €12,000 - €15,000.",
                )
            ),
        ),
        max_size=5,
    )
)
def test_what_is_returned_is_quoted_and_sane(lines):
    text = "\n".join(lines)
    pay = read_pay(text)
    if pay is None:
        return
    assert pay.quote and pay.quote in text
    assert pay.max > 0
    assert pay.min is None or 0 < pay.min <= pay.max
    assert pay.currency in ("EUR", "USD", "GBP", "CHF")
    assert pay.period in ("year", "month", "hour")
