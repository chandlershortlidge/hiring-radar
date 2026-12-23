"""Rules the rule-based pay reader keeps for any posting (HIR-689, AGENTS.md "Project rules":
a bug fixed in deterministic code adds a property test for the rule it broke).

The bug: pay written "64.000 - 104.000 €", "€43,000.00 to €60,500.00", "EUR 113,000 -
EUR 141,251" was not stored. The rules: an amount reads as itself however its thousands
and cents are written and wherever its sign sits; a posting whose money says two things
gives nothing; whatever is returned is quoted from the posting and is a sane salary.
"""

from hypothesis import given, strategies as st

from app.pay_text import read_pay, states_total_pay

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


# HIR-689 round 1: pay tied to another place, pay that is more than base, and a range cut
# after its first figure are never stored, however the figures are written.
JOB_PLACES = st.sampled_from((["Berlin"], ["London"], ["Chicago"], ["Remote (EU)"], ["San Jose"]))
ELSEWHERE = st.sampled_from(("In Switzerland,", "Canada:", "Las Vegas, NV:", "India:", "Toronto:"))


@given(stated_range(), JOB_PLACES, ELSEWHERE)
def test_pay_named_for_another_place_gives_nothing(stated, places, where):
    assert read_pay(f"{where} {stated[0]}", places) is None


@given(
    stated_range(), st.sampled_from(("including variable pay", "plus incentive", "(total cash)"))
)
def test_pay_that_says_it_is_more_than_base_gives_nothing(stated, more):
    assert read_pay(f"{stated[0]} {more}", ["Berlin"]) is None


@given(stated_range())
def test_a_range_cut_after_its_first_figure_gives_nothing(stated):
    line = stated[0]
    for sep in (" - ", "-", " – ", " to ", " bis "):
        if sep in line:
            cut = line[: line.index(sep) + len(sep)]
            assert read_pay(cut, ["Berlin"]) is None, cut
            return


# HIR-689 round 2: a word with a capital inside ("DevOps") never cuts the qualifier off.
CAMEL = st.sampled_from(("DevOps", "PyTorch", "JavaScript", "TypeScript", "GitHub", "TensorFlow"))


@given(stated_range(), JOB_PLACES, ELSEWHERE, CAMEL)
def test_a_camel_case_word_never_separates_a_place_from_the_pay(stated, places, where, word):
    assert read_pay(f"{where} our {word} team {stated[0]}", places) is None


@given(stated_range(), CAMEL)
def test_a_camel_case_word_never_separates_a_qualifier_from_the_pay(stated, word):
    assert read_pay(f"Total compensation for our {word} team: {stated[0]}", ["Berlin"]) is None


# HIR-771 (job 3842): a figure labelled "total (cash) compensation" is a total, never base
# pay, wherever the label sits; a base figure the next sentence calls part of total
# compensation is still read as itself.
TOTAL_LABELS = st.sampled_from(
    ("Total Cash Compensation Range:", "Total compensation:", "total target cash compensation")
)


@given(stated_range(), TOTAL_LABELS, st.booleans())
def test_pay_labelled_total_compensation_gives_nothing(stated, label, label_first):
    # A line that calls its own figure base pay is the base figure, not the total: the
    # next property.
    quote = stated[0].replace("Base pay:", "Salary:")
    text = f"{label} {quote}" if label_first else f"{quote}\nThis is {label}"
    assert states_total_pay(text, quote), text
    assert read_pay(text) is None, text


@given(
    stated_range(),
    st.sampled_from(
        (
            "Base salary is one part of total compensation.",
            "Base pay is part of our total cash compensation.",
            "We offer a total compensation package with equity.",
        )
    ),
)
def test_a_base_figure_inside_total_compensation_reads_as_itself(stated, after):
    line, want = stated
    text = f"{line}\n{after}"
    assert not states_total_pay(text, line), text
    pay = read_pay(text)
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == want, text


# HIR-771 follow-up: a range for the job's own state beats a countrywide one; a benefits
# package beside the salary, and a next sentence about other roles' total compensation,
# leave the salary as it is.
@given(stated_range(), stated_range())
def test_the_range_for_the_jobs_state_beats_the_countrywide_one(country, state):
    def usd(stated):
        line = stated[0]
        for other, dollars in (("€", "$"), ("£", "$"), ("EUR", "USD"), ("GBP", "USD")):
            line = line.replace(other, dollars)
        return line

    general, local = usd(country), usd(state)
    if "CHF" in general or "CHF" in local:
        return
    text = f"US: {general}\nIn California: {local}"
    pay = read_pay(text, ["San Jose"])
    want = read_pay(local)
    assert pay is not None and want is not None, text
    assert (pay.min, pay.max, pay.period) == (want.min, want.max, want.period), text


@given(
    stated_range(),
    st.sampled_from(
        (
            ", along with a comprehensive benefits package",
            " and a benefits package",
        )
    ),
)
def test_a_benefits_package_beside_the_salary_reads_as_itself(stated, tail):
    line, want = stated
    pay = read_pay(line + tail)
    assert pay is not None, line + tail
    assert (pay.min, pay.max, pay.currency, pay.period) == want


@given(stated_range())
def test_other_roles_total_compensation_in_the_next_sentence_keeps_the_salary(stated):
    line, want = stated
    after = "For sales roles, starting salaries are expressed as total target compensation."
    text = f"{line}\n{after}"
    assert not states_total_pay(text, line), text
    pay = read_pay(text)
    assert pay is not None and (pay.min, pay.max, pay.currency, pay.period) == want, text


# HIR-781: a salary written on the line under its label reads as the same salary written on
# one line, and a "$" or a number inside a web address is never money.
LINE_BREAKS = st.sampled_from(("\n", "\n\n", "\r\n", "\r\n\r\n"))


@given(stated_range(), LINE_BREAKS, FILLER)
def test_a_salary_on_the_line_under_its_label_reads_as_itself(stated, brk, other):
    line, want = stated
    label, figures = line.split(": ", 1)
    text = "\n".join(x for x in (other, f"{label}:{brk}{figures}") if x)
    pay = read_pay(text)
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == want, text
    assert pay.quote in text


@given(stated_range(), st.integers(1, 10**6), st.sampled_from(("$", "€", "£", "EUR ")))
def test_a_sign_inside_a_web_address_is_not_money(stated, n, sign):
    line, want = stated
    text = f"{line}\nApply here (https://example.com/task/2998{sign}{n}.htmld) today."
    pay = read_pay(text)
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == want, text


# HIR-822: company money and a perk budget, before or after the salary, leave it as it is; and
# a yearly figure too small to be a year's pay is never returned.
OTHER_MONEY = st.one_of(
    st.builds(
        lambda sign, n, scale, what: f"We have {sign}{n}{scale} in {what}.",
        st.sampled_from(("$", "€", "£")),
        st.integers(1, 999),
        st.sampled_from((" million", " billion", "M", "B", "bn")),
        st.sampled_from(("funding", "capital", "customer savings")),
    ),
    st.builds(
        lambda what, sign, n: f"A {what} budget of up to {sign}{n:,}.",
        st.sampled_from(("home office", "learning", "mobile phone", "wellbeing")),
        st.sampled_from(("$", "€", "£")),
        st.integers(10, 9_999),
    ),
)


@given(stated_range(), OTHER_MONEY, st.booleans())
def test_other_money_neither_blocks_nor_gives_a_salary(stated, other, first):
    line, want = stated
    assert read_pay(other) is None, other
    text = f"{other}\n{line}" if first else f"{line}\n{other}"
    pay = read_pay(text)
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == want, text


@given(st.integers(1, 9_999), st.sampled_from(("USD ", "$", "€", "£")))
def test_a_yearly_figure_too_small_for_a_year_gives_nothing(n, sign):
    assert read_pay(f"Base salary: {sign}{n}, per year") is None


# HIR-822 follow-up: extras with no figure after ", with" leave the base range as it is; the
# same tail with commission, or said to be included, gives nothing.
@given(
    stated_range(),
    st.lists(
        st.sampled_from(("annual bonus", "performance-based incentives", "equity", "benefits")),
        min_size=1,
        max_size=3,
    ),
    st.sampled_from(("", " and commission", " included")),
)
def test_extras_after_with_leave_the_salary_unless_it_holds_them(stated, extras, more):
    line, want = stated
    if more:
        # "benefits" alone names no money on top, so "with benefits included" is still base
        extras = ["annual bonus", *extras]
    pay = read_pay(f"{line}, with {' and '.join(extras)}{more}.")
    if more:
        assert pay is None
    else:
        assert pay is not None
        assert (pay.min, pay.max, pay.currency, pay.period) == want


# HIR-940: "<place>: <range> + N% bonus target" is the base range, however it is written and
# whatever the percentage; the same line with the bonus inside the figure gives nothing.
@given(
    stated_range(),
    st.integers(1, 100),
    st.sampled_from(("", " + equity", " + equity + benefits")),
    st.sampled_from(
        (" including a {}% bonus", " OTE + {}% bonus target", " TC + {}% bonus target")
    ),
)
def test_a_percentage_bonus_on_top_leaves_the_base_range(stated, percent, extras, inside):
    line, want = stated
    figures = line.split(": ", 1)[1]
    place, city = {
        "EUR": ("Germany", "Munich"),
        "USD": ("US", "Austin"),
        "GBP": ("UK", "London"),
        "CHF": ("Switzerland", "Zurich"),
    }[want[2]]
    text = f"{place}: {figures} + {percent}% bonus target{extras}"
    pay = read_pay(text, [city])
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == want, text
    assert pay.quote == text
    assert read_pay(f"{place}: {figures}{inside.format(percent)}", [city]) is None


# HIR-1002: a yearly range with no currency that calls itself base pay or salary is US
# dollars, however it is written, only when every place of the job is in the US; the same
# range counting something else gives nothing anywhere.
US_PLACES = st.sampled_from(("San Francisco", "New York", "Austin", "Boston", "Chicago"))
OTHER_PLACES = st.sampled_from(("Berlin", "London", "Amsterdam", "Remote (EU)"))


@given(
    st.integers(20, 400),
    st.integers(0, 100),
    st.sampled_from(("{0}K–{1}K", "{0}k - {1}k", "{0}-{1}K", "{0},000 to {1},000")),
    st.sampled_from(("{} base", "{} base salary", "Salary: {}", "Base pay range: {} per year")),
    st.sampled_from(("users", "customers", "requests a day", "GitHub stars")),
    st.lists(US_PLACES, min_size=1, max_size=3),
    OTHER_PLACES,
)
def test_an_unsigned_base_range_is_dollars_only_on_a_us_job(
    lo, more, figures, label, counted, us, abroad
):
    hi = lo + more
    rng = figures.format(lo, hi)
    text = f"We build search for lawyers.\n{label.format(rng)}"
    pay = read_pay(text, us)
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == (lo * 1000, hi * 1000, "USD", "year")
    assert pay.quote in text
    assert read_pay(text, [*us, abroad]) is None
    assert read_pay(f"We have {rng} {counted}.", us) is None
    assert read_pay(f"Salary: {rng} {counted}.", us) is None


# HIR-924: extra pay (on-call, overtime, shift, 13th/14th month, holiday/Christmas money,
# referral awards) is never stored as the salary; a holiday-money mention before a non-yearly
# figure stays as its label even when an earlier pay word stands in the sentence, while one
# after every figure leaves the salary intact.
@given(
    st.sampled_from(
        (
            "Competitive salary",
            "Attraktives Gehalt",
            "Salary negotiable,",
            "Compensation:",
            "Pay:",
        )
    ),
    st.sampled_from(("and", "plus", "+", "zzgl.", "sowie")),
    st.sampled_from(
        (
            "Christmas bonus",
            "holiday bonus",
            "holiday allowance",
            "holiday pay",
            "Christmas pay",
            "Urlaubsgeld",
            "Weihnachtsgeld",
            "Urlaubs- und Weihnachtsgeld",
        )
    ),
    st.sampled_from(
        (
            "up to €{n:,}",
            "worth up to €{n:,}",
            "(€{n:,})",
            "(up to €{n:,})",
            "(je €{n:,})",
            "is €{n:,}",
            "at €{n:,} per hour",
        )
    ),
    st.integers(1_000, 40_000),
)
def test_additive_holiday_money_before_the_figure_gives_nothing_924(
    lead, conn, holiday, tail, amount
):
    n = amount if "per hour" not in tail else (amount % 195) + 5
    line = f"{lead} {conn} {holiday} {tail.format(n=n)}"
    assert read_pay(line, ["Berlin"]) is None, line


@given(
    st.integers(20_000, 120_000),
    st.sampled_from(
        (
            "(including base salary and Christmas bonus)",
            "including base and holiday allowance",
            ", inclusive of base pay and holiday bonus",
            ", base and Christmas bonus included",
            "(inkl. Grundgehalt und Weihnachtsgeld)",
            "inklusive Grundgehalt und Urlaubsgeld",
            "including base and holiday pay",
        )
    ),
)
def test_total_pay_including_holiday_money_gives_nothing_924(amount, tail):
    line = f"Salary: €{amount:,} per year {tail}"
    assert read_pay(line, ["Berlin"]) is None, line


@given(
    st.integers(1_000, 9_999),
    st.sampled_from(
        (
            "excluding 8% holiday pay",
            "zzgl. Urlaubsgeld",
            "zzgl. Urlaubs- und Weihnachtsgeld",
            "plus holiday pay",
        )
    ),
)
def test_holiday_money_after_the_salary_keeps_the_salary_924(amount, after):
    line = f"Salary: €{amount:,} per month, {after}"
    pay = read_pay(line, ["Berlin"])
    assert pay is not None, line
    assert (pay.min, pay.max, pay.currency, pay.period) == (amount, amount, "EUR", "month")


@given(
    st.integers(1, 999),
    st.integers(1, 4),
    st.sampled_from(
        (
            "On-call pay",
            "Overtime pay",
            "Shift differential pay",
            "13th month salary",
            "Thirteenth-month salary",
            "Fourteenth month pay",
            "Referral award",
        )
    ),
    st.integers(1_000, 9_999),
)
def test_small_figures_and_extra_pay_labels_give_nothing_924(small_month, small_hour, label, extra):
    assert read_pay(f"Salary: €{small_month} per month", ["Berlin"]) is None
    assert read_pay(f"Pay: €{small_hour} per hour", ["Berlin"]) is None
    assert read_pay(f"{label}: €{extra:,} per month", ["Berlin"]) is None


# HIR-925: pay stated for another city (known or unknown) never fits Berlin or London, and
# for Remote (EU) a "rest of Europe" / remote line beats an office city's line.
@given(
    st.sampled_from(("Lisbon", "Warsaw", "Coimbra", "Timbuktu", "Bielefeld")),
    st.sampled_from(
        (
            "Salary for our {city} hub: €{lo:,} – €{hi:,}.",
            "Salary ({city} office): €{lo:,} – €{hi:,}.",
            "Salary in {city}: €{lo:,} – €{hi:,}.",
            "For candidates based in {city}, salary is €{lo:,} – €{hi:,}.",
            "Salary ({city}): €{lo:,} – €{hi:,}.",
        )
    ),
    st.integers(30_000, 80_000),
    st.integers(5_000, 30_000),
)
def test_another_city_known_or_unknown_never_fits_berlin_925(city, template, lo, spread):
    line = template.format(city=city, lo=lo, hi=lo + spread)
    assert read_pay(line, ["Berlin"]) is None, line


@given(
    st.sampled_from(("Berlin", "Munich", "Hamburg", "Amsterdam", "Paris", "Lisbon")),
    st.sampled_from(("rest of Europe", "Europe", "Remote", "Remote EU")),
    st.integers(60_000, 90_000),
    st.integers(35_000, 55_000),
)
def test_remote_eu_picks_remote_or_europe_over_office_city_925(
    office, remote_label, hi_base, lo_base
):
    text = (
        f"Salary ({office}): €{hi_base:,} – €{hi_base + 15_000:,}.\n"
        f"Salary ({remote_label}): €{lo_base:,} – €{lo_base + 10_000:,}."
    )
    pay = read_pay(text, ["Remote (EU)"])
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == (
        lo_base,
        lo_base + 10_000,
        "EUR",
        "year",
    )


# HIR-926: when a posting gives a general band and a narrower band, a multi-city job only
# stores the narrower band when it covers every city; a one-city job in the narrower place
# still gets its narrower band (even when the narrower line also names its enclosing state
# or country).
@given(
    st.sampled_from(
        (
            ("Germany", "Munich", "€", "EUR", ["Munich"], ["Berlin", "Munich"]),
            ("Germany", "Munich, Germany", "€", "EUR", ["Munich"], ["Berlin", "Munich"]),
            ("Europe", "Munich, Germany", "€", "EUR", ["Munich"], ["Berlin", "Munich"]),
            ("U.S.", "California", "$", "USD", ["San Jose"], ["San Jose", "New York"]),
            ("U.S.", "San Jose, CA", "$", "USD", ["San Jose"], ["San Jose", "San Francisco"]),
        )
    ),
    st.integers(60_000, 120_000),
    st.integers(5_000, 40_000),
    st.integers(5_000, 40_000),
)
def test_narrower_band_fits_one_city_but_not_uncovered_multi_city_926(scenario, base, spread, bump):
    general, narrow, sign, cur, one_place, multi_places = scenario
    text = (
        f"Base salary in {general}: {sign}{base:,} – {sign}{base + spread:,}.\n"
        f"Base salary in {narrow}: {sign}{base + bump:,} – {sign}{base + bump + spread:,}."
    )
    assert read_pay(text, multi_places) is None, (multi_places, text)
    pay = read_pay(text, one_place)
    assert pay is not None, (one_place, text)
    assert (pay.min, pay.max, pay.currency, pay.period) == (
        base + bump,
        base + bump + spread,
        cur,
        "year",
    )


# HIR-1080: unsigned US-dollar ranges stay empty when another level's single figure or an
# untracked non-US city is present, read when a pay label sits on the line above, and any
# "TC" wording next to a figure counts as total pay.
@given(
    st.integers(100, 250),
    st.integers(10, 100),
    st.integers(260, 500),
    st.sampled_from(
        (
            "{extra}K base at Staff level.",
            "Staff level: up to {extra}K base.",
            "Base salary: {extra},000.",
        )
    ),
)
def test_unsigned_range_with_second_level_single_figure_gives_nothing_1080(
    lo_k, spread_k, extra_k, second_line
):
    text = f"{lo_k}K–{lo_k + spread_k}K base at Senior level.\n{second_line.format(extra=extra_k)}"
    assert read_pay(text, ["San Francisco"]) is None, text


@given(
    st.integers(100, 250),
    st.integers(10, 100),
    st.sampled_from(("Toronto, Canada", "Tel Aviv", "Singapore", "Paris", "Vancouver")),
)
def test_unsigned_range_with_untracked_non_us_city_gives_nothing_1080(lo_k, spread_k, foreign):
    body = f"Base salary range:\n{lo_k},000 - {lo_k + spread_k},000"
    pay = read_pay(body, ["San Francisco"], location_raw="San Francisco, CA")
    assert pay is not None
    assert (pay.min, pay.max, pay.currency, pay.period) == (
        lo_k * 1000,
        (lo_k + spread_k) * 1000,
        "USD",
        "year",
    )
    assert pay.quote in body
    assert read_pay(body, ["San Francisco"], location_raw=f"San Francisco, CA; {foreign}") is None
    assert read_pay(f"Location: San Francisco, CA; {foreign}\n\n{body}", ["San Francisco"]) is None


@given(
    st.integers(100, 500),
    st.sampled_from(("£", "$", "€")),
    st.sampled_from(
        (
            "TC: {s}{n}k",
            "TC up to {s}{n}k",
            "{s}{n}k (TC)",
            "Up to {s}{n}k in TC",
            "{s}{n}k/year TC",
            "{s}{n},000 per year TC",
        )
    ),
)
def test_tc_wordings_always_state_total_pay_1080(n_k, sign, template):
    text = template.format(s=sign, n=n_k)
    assert states_total_pay(text, text), text
    assert read_pay(text, ["London"]) is None, text


# HIR-896: a salary in a bullet, after a sub-label ("Range:"), or in a sentence directly
# under a pay heading reads as itself after HTML cleaning, while a Total compensation heading
# still gives nothing.
@given(
    stated_range(),
    st.sampled_from(
        (
            "<h3>{label}:</h3><ul><li>{figures}</li></ul>",
            "{label}:\n• {figures}",
            "<h3>{label}</h3><p>Range:</p><p>{figures}</p>",
            "{label}\nRange:\n{figures}",
            "<h3>{label}</h3><p>The range is {figures}</p>",
            "{label}\nThe range is {figures}",
        )
    ),
)
def test_pay_under_heading_layouts_reads_as_itself_896(stated, template):
    from app.html_text import clean_posting_text

    line, want = stated
    label, figures = line.split(": ", 1)
    cleaned = clean_posting_text(template.format(label=label, figures=figures))
    pay = read_pay(cleaned)
    assert pay is not None, cleaned
    assert (pay.min, pay.max, pay.currency, pay.period) == want, cleaned
    assert pay.quote in cleaned
    total = clean_posting_text(template.format(label="Total compensation", figures=figures))
    assert read_pay(total) is None, total


# HIR-827 (job 2043): a pay range labelled for an unnamed pay zone ("Zone 1 Pay Range",
# "Zone A:", "US Zone 1") always gives nothing and is flagged by states_unnamed_zone.
@given(
    stated_range(),
    st.sampled_from(("Zone 1", "Zone 2", "Zone A", "Zone B", "Zone II", "US Zone 1")),
    st.sampled_from(
        ("{zone} Pay Range\n{figures}", "{zone} Pay Range: {figures}", "{zone} {line}")
    ),
    JOB_PLACES,
)
def test_single_unnamed_pay_zone_always_gives_nothing_827(stated, zone, template, places):
    from app.pay_text import states_unnamed_zone

    line, _ = stated
    _, figures = line.split(": ", 1)
    text = template.format(zone=zone, figures=figures, line=line)
    assert read_pay(text, places) is None, (text, places)
    assert states_unnamed_zone(text, text, places), (text, places)
