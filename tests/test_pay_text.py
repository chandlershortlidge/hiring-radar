"""The rule-based pay reader (HIR-689): one test per way the audit found pay written, and
the shapes it must leave alone. The texts are cut from the live postings named on the
ticket (job ids in each test's name)."""

import pytest

from app.pay_text import (
    Pay,
    read_pay,
    states_floor,
    states_total_pay,
    too_big_for_period,
    too_small_for_a_salary,
    too_small_for_a_year,
)

BAFIN = (
    "AI Engineer (w/m/d) – Künstliche Intelligenz\n"
    "Bundesanstalt für Finanzdienstleistungsaufsicht (Bafin) sucht Database Spezialisten! "
    "Gehaltsspanne 64.000 - 104.000 € pro Jahr\n\n"
    "- Erfüllung der Voraussetzungen des § 7 Abs. 1 Bundesbeamtengesetz\n"
    "Kategorie: Database\nAdresse: Marie-Curie-Straße 24-28, Frankfurt, Germany\n\n"
    "Gehalt: 64.000 - 104.000 € pro Jahr\n\n"
    "mobiles Arbeiten bei grundsätzlich mindestens 40 Prozent Präsenz im Büro. "
    "Die Vergütung erfolgt nach Entgeltgruppe 13 TVöD. Bewerbungsschluss ist der 17.12.2026.\n"
)
ZYPP = (
    "Een moderne werkplek in het hart van Rotterdam.\nVacature-informatie\n"
    "• Dienstverband: Fulltime\n• Ervaringsniveau: Medior\n• Salaris: €4500 - €5500\n"
)
EXPEDIA = (
    "The total cash range for this position in Madrid is €43,000.00 to €60,500.00. "
    "Employees in this role have the potential to increase their pay up to €69,000.00, "
    "which is the top of the range, based on ongoing, demonstrated, and sustained performance."
)
CONSTRUCTOR = (
    "📈 Stock options - offered in addition to the base salary\n\nCompensation\n\n"
    "The base salary for this role starts at $90K+ USD for Mid-level and $100K USD for "
    "Senior. Your starting salary will depend on your experience."
)
GRAFANA = (
    "We are a 100% remote company with team members across 40+ countries.\n\n"
    "In Germany, the Base compensation range for this role is EUR 113,000 - EUR 141,251. "
    "Actual compensation may vary based on level, experience, and skillset as assessed "
    "throughout the interview process. All of our roles include Restricted Stock Units "
    "(RSUs), giving every team member ownership in Grafana Labs' success.\n"
)
DUCKDUCKGO = (
    "Compensation\n\n-\nUnited States: $239,033 USD\n\n-\nUnited Kingdom: £167,433 GBP\n\n-\n"
    "Canada: CA$315,333 CAD\n\n-\nAll other regions*: €195,750 EUR\n\n"
    "*Team members outside the US, UK and Canada are currently paid $222,033 USD.\n"
)


def test_german_thousands_with_dots_3448_2634():
    pay = read_pay(BAFIN)
    assert (pay.min, pay.max, pay.currency, pay.period) == (64000, 104000, "EUR", "year")
    assert pay.quote == "Gehaltsspanne 64.000 - 104.000 € pro Jahr"
    assert pay.quote in BAFIN


def test_dutch_monthly_range_with_no_period_word_3472():
    pay = read_pay(ZYPP)
    assert (pay.min, pay.max, pay.currency, pay.period) == (4500, 5500, "EUR", "month")
    assert pay.quote in ZYPP


def test_cents_and_to():
    # 3459's figures; its own line says "total cash" (base plus incentive) and is not stored.
    pay = read_pay("The base salary range is €43,000.00 to €60,500.00.")
    assert (pay.min, pay.max, pay.currency, pay.period) == (43000, 60500, "EUR", "year")


def test_a_range_plus_a_higher_up_to_figure_is_left_to_the_model_3459():
    # Two different figures: the range and a top "up to €69,000.00". Picking is a choice.
    assert read_pay(EXPEDIA) is None


def test_k_with_plus_is_a_floor_and_is_not_stored_3435():
    # "$90K+ for Mid-level and $100K for Senior" is a floor per level, with no top.
    assert read_pay(CONSTRUCTOR) is None
    assert read_pay("Salary: from $90K a year.") is None
    assert read_pay("Salary: $90K+ a year.") is None


def test_k_range():
    pay = read_pay("Salary: $150-200K a year.")
    assert (pay.min, pay.max, pay.currency, pay.period) == (150000, 200000, "USD", "year")
    pay = read_pay("Base pay: $90K - $110K USD.")
    assert (pay.min, pay.max, pay.currency, pay.period) == (90000, 110000, "USD", "year")


def test_currency_code_on_both_ends_3036():
    pay = read_pay(GRAFANA, ["Remote (EU)"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (113000, 141251, "EUR", "year")
    assert pay.quote == (
        "In Germany, the Base compensation range for this role is EUR 113,000 - EUR 141,251."
    )


def test_one_figure_with_sign_and_code_3318():
    pay = read_pay("Compensation: €195,750 EUR\n")
    assert (pay.min, pay.max, pay.currency, pay.period) == (195750, 195750, "EUR", "year")


def test_one_figure_per_region_is_left_to_the_model_3318():
    assert read_pay(DUCKDUCKGO) is None


def test_up_to_keeps_a_top_figure_only():
    pay = read_pay("Salary: Up to £90,000 per year.")
    assert (pay.min, pay.max, pay.currency, pay.period) == (None, 90000, "GBP", "year")


def test_hourly_needs_its_word():
    pay = read_pay("Pay: $28—$68 per hour.")
    assert (pay.min, pay.max, pay.currency, pay.period) == (28, 68, "USD", "hour")
    assert read_pay("Pay: $28 - $68.") is None  # an hour? a day? not said


def test_german_with_cents():
    pay = read_pay("Gehalt: 4.500,00 € - 5.200,00 € brutto pro Monat")
    assert (pay.min, pay.max, pay.currency, pay.period) == (4500, 5200, "EUR", "month")


@pytest.mark.parametrize(
    "text",
    [
        "Salary: €70,000 - €80,000 plus a €10,000 bonus.",
        "Salary: €12,000 - €15,000.",  # a month? a year? not said, and not clear by size
        "Salary: CA$120,000 - CA$140,000 a year.",
        "Salary is competitive.",
        "",
    ],
)
def test_money_that_is_not_one_clear_salary_gives_nothing(text):
    assert read_pay(text) is None


def test_money_outside_a_pay_sentence_blocks_the_reading():
    # A sentence with money and no pay word might be pay ("United States: $239,033"),
    # so the posting no longer says one thing.
    assert read_pay("United States: $239,033 USD\nSalary: €80,000 a year.") is None


def test_the_same_salary_twice_is_one_salary():
    assert read_pay("Salary: €80,000 a year.\nGehalt: 80.000 € pro Jahr") == Pay(
        80000, 80000, "EUR", "year", "Salary: €80,000 a year."
    )


# --- HIR-689 round 1: rows the first repair dry run got wrong --------------------------


def test_pay_including_variable_compensation_is_not_base_1260_1270():
    text = (
        "Compensation for all engineers at Tenstorrent ranges from $100k - $500k including "
        "base and variable compensation targets. Experience, skills, education, background "
        "and location all impact the actual offer made."
    )
    assert read_pay(text, ["Austin"]) is None


def test_total_cash_with_an_incentive_share_is_not_base_2238():
    text = (
        "**Our Benefits & Rewards**The total cash compensation range for this position is "
        "€85,100 to €215,700 with 30% of this being comprised of an annual incentive target."
    )
    assert read_pay(text, ["Munich"]) is None
    assert read_pay("Total compensation: €90,000 - €110,000 a year.", ["Berlin"]) is None


def test_pay_for_another_country_is_not_this_jobs_1811():
    text = (
        "The typical base pay range for this role across Switzerland is CHF 183,800.00 - "
        "CHF 309,700.00 per year."
    )
    assert read_pay(text, ["London"]) is None


def test_pay_for_another_state_is_not_this_jobs_1558():
    text = (
        "https://kpmg.com/us/en/how-we-work/pay-transparency.html/?id=7462BPG_9_27 "
        "California Salary Range: $127200 - $201300"
    )
    assert read_pay(text, ["Chicago"]) is None
    pay = read_pay(text, ["San Francisco"])  # the same line fits a California job
    assert (pay.min, pay.max) == (127200, 201300)


def test_pay_for_another_city_is_not_this_jobs_1745():
    text = (
        "GlobalLogic estimates the starting pay range for this role to be performed in Las "
        "Vegas NV is $150,000 to $200,000 and reflects base salary only."
    )
    assert read_pay(text, ["San Jose"]) is None


def test_a_place_that_holds_the_job_fits():
    us = "The national base pay range for this job in the United States is $280,500-$346,500 per year."
    assert read_pay(us, ["Chicago"]).max == 346500
    assert (
        read_pay("Boston, MA: the salary range is $130,500 - $200,100.", ["Boston"]).min == 130500
    )
    assert read_pay(GRAFANA, ["London"]) is None  # Germany is not the UK
    assert read_pay(us, ["Remote (EU)"]) is None


@pytest.mark.parametrize(
    "text",
    [
        "The base salary for this role if filled within New York, NY is $193,461.00 to $",
        "The base salary for this role is $193,461.00 to $1",
        "The base salary for this role is $193,461.00 - see the pay site for the rest.",
        "Salary between €60,000",
    ],
)
def test_a_range_cut_after_its_first_figure_is_not_stored_as_one_figure_2571(text):
    assert read_pay(text, ["New York"]) is None


def test_the_quote_is_the_words_the_figures_were_read_from_3124():
    glued = (
        "This means work will be conducted on location at a BAE Systems facility 100% of the "
        "timeRequired Education, Experience, & Skills: a degree and 5 years of experience in "
        "a related field, with clearance. " + "Lots of words about the job. " * 12 + "Pay "
        "Information Full-Time Salary Range: $107,359 - $182,510 annually."
    )
    pay = read_pay(glued, ["Boston"])
    assert (pay.min, pay.max) == (107359, 182510)
    assert "$107,359 - $182,510" in pay.quote and pay.quote in glued
    assert "BAE Systems facility" not in pay.quote
    assert len(pay.quote) <= 240


# --- HIR-689 round 2: the reviewer's sentences -----------------------------------------


@pytest.mark.parametrize(
    "text, places",
    [
        ("For California only: DevOps Engineer salary $150,000 - $200,000 per year.", ["Chicago"]),
        (
            "Across Switzerland our PyTorch team salary band is CHF 183,800 - CHF 309,700 per year.",
            ["London"],
        ),
        (
            "Total compensation (OTE) for our JavaScript team: salary $150,000 - $200,000 per year.",
            ["New York"],
        ),
        ("Our GitHub team in Canada: salary $150,000 - $200,000 per year.", ["Seattle"]),
    ],
)
def test_a_word_with_a_capital_inside_never_cuts_a_qualifier_off_the_figures(text, places):
    assert read_pay(text, places) is None


def test_a_word_with_a_capital_inside_is_not_glue_in_the_quote():
    pay = read_pay("Our DevOps Engineer salary is $150,000 - $200,000 per year.", ["Chicago"])
    assert pay.quote == "Our DevOps Engineer salary is $150,000 - $200,000 per year."


def test_a_glued_posting_is_checked_whole_and_quoted_from_the_glue():
    glued = (
        "Work is on location at our facility 100% of the timeRequired Skills: Python and "
        "PyTorch, salary $107,359 - $182,510 annually."
    )
    pay = read_pay(glued, ["Boston"])
    assert pay.quote == "Required Skills: Python and PyTorch, salary $107,359 - $182,510 annually."
    # The same glued run with a place in its first half is pay for that place.
    assert (
        read_pay(
            "Based in Toronto all the timeRequired: salary $107,359 - $182,510 annually.",
            ["Boston"],
        )
        is None
    )


@pytest.mark.parametrize(
    "text",
    [
        "Zielgehalt: 90.000 € - 110.000 € pro Jahr",
        "Jahreszielgehalt: 90.000 € - 110.000 € pro Jahr",
        "Gehalt inkl. Provision: 90.000 € - 110.000 € pro Jahr",
        "Salary: €90,000 - €110,000 a year, total package.",
        "Salary: €90,000 - €110,000 a year all-in.",
        "Salary (OTE): €90,000 - €110,000 a year.",
    ],
)
def test_target_pay_commission_and_packages_are_not_base(text):
    assert read_pay(text, ["Berlin"]) is None


def test_washington_dc_is_not_seattle():
    line = "For Washington, D.C.: salary $150,000 - $200,000 per year."
    assert read_pay(line, ["Seattle"]) is None
    assert (
        read_pay("For Washington state: salary $150,000 - $200,000 per year.", ["Seattle"]).max
        == 200000
    )


# --- HIR-689 round 3: an abbreviation's full stop ends no sentence ----------------------


@pytest.mark.parametrize(
    "text, places",
    [
        ("Gehalt: 80.000 € - 100.000 € brutto/Jahr (inkl. Bonus)", ["Berlin"]),
        ("Jahresgehalt 80.000 – 100.000 € inkl. Boni und Provision.", ["Berlin"]),
        ("Salary: $150,000 - $200,000 incl. Bonus.", ["New York"]),
        ("Salary: $150,000 - $200,000 p.a. California only.", ["Chicago"]),
        ("Gehalt: 80.000 € - 100.000 € brutto/Jahr (inkl. 8% Bonus)", ["Berlin"]),
        ("Gehalt: 80.000 € - 100.000 € pro Jahr zzgl. Bonus", ["Berlin"]),
        ("Salary: $150,000 - $200,000 excl. Bonus.", ["New York"]),
        ("Salary: $150,000 - $200,000 p. a. California only.", ["Chicago"]),
        ("Gehalt: 80.000 € - 100.000 € pro Jahr, ggf. Bonus", ["Berlin"]),
    ],
)
def test_an_abbreviations_full_stop_never_cuts_a_qualifier_off_the_figures(text, places):
    assert read_pay(text, places) is None


def test_an_abbreviation_inside_a_plain_pay_sentence_still_reads_and_is_quoted_whole():
    line = "Gehalt: ca. 80.000 € - 100.000 € p.a. Vollzeit in Berlin."
    pay = read_pay(line, ["Berlin"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (80000, 100000, "EUR", "year")
    assert pay.quote == line


def test_a_real_sentence_end_still_ends_the_sentence():
    text = "Salary: $150,000 - $200,000 per year. California is where our founders met."
    pay = read_pay(text, ["Chicago"])
    assert pay.max == 200000
    assert pay.quote == "Salary: $150,000 - $200,000 per year."


def test_a_line_break_after_an_abbreviation_still_ends_the_line():
    text = "Salary: €80,000 - €100,000 p.a.\nBonus scheme and 30 days of holiday."
    assert read_pay(text, ["Berlin"]).max == 100000


@pytest.mark.parametrize(
    "text",
    [
        "Gesamtvergütung: 90.000 € - 110.000 € pro Jahr",
        "Zielvergütung: 90.000 € - 110.000 € pro Jahr",
        "Salary, on target earnings: €90,000 - €110,000 a year.",
        "Salary package: €90,000 - €110,000 a year.",
        "Salary: €90,000 - €110,000 a year, all-inclusive.",
        "Salaris: €4.500 - €5.500 per maand inclusief vakantiegeld",
    ],
)
def test_total_pay_target_pay_and_packages_are_not_base_round_3(text):
    assert read_pay(text, ["Berlin"]) is None


# --- HIR-689 follow-up: pay in money none of the job's places uses ----------------------

HRT_1593 = (
    "The estimated base salary range for this position is 250,000 to 300,000 USD per year "
    "(or local equivalent)."
)


def test_a_dollar_band_on_a_london_job_is_not_londons_pay_1593():
    assert read_pay(HRT_1593, ["London"]) is None
    # The same line on a New York job, or on one listed in both, is that job's pay.
    assert read_pay(HRT_1593, ["New York"]).max == 300000
    assert read_pay(HRT_1593, ["London", "New York"]).max == 300000


@pytest.mark.parametrize(
    "text, places",
    [
        ("Salary: $150,000 - $200,000 per year.", ["Berlin"]),
        ("Salary: $150,000 - $200,000 per year.", ["Amsterdam"]),
        ("Salary: $150,000 - $200,000 per year.", ["Remote (EU)"]),
        ("Salary: €90,000 - €110,000 per year.", ["London"]),
        ("Salary: €90,000 - €110,000 per year.", ["Chicago"]),
        ("Salary: £90,000 - £110,000 per year.", ["Berlin", "Remote (EU)"]),
        ("Salary: CHF 90,000 - CHF 110,000 per year.", ["Munich"]),
    ],
)
def test_pay_in_money_none_of_the_jobs_places_uses_is_not_stored(text, places):
    assert read_pay(text, places) is None


def test_euro_pay_for_germany_on_a_remote_eu_job_still_stores_3036():
    line = "In Germany, the Base compensation range for this role is EUR 113,000 - EUR 141,251."
    pay = read_pay(line, ["Remote (EU)"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (113000, 141251, "EUR", "year")


def test_us_dollar_pay_on_a_san_francisco_and_new_york_job_still_stores_645():
    line = "US: the pay range for this role is $211,000 to $290,500 per year."
    pay = read_pay(line, ["San Francisco", "New York"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (211000, 290500, "USD", "year")


def test_a_job_with_no_place_keeps_its_stated_pay_3472():
    assert read_pay("Salaris: €4500 - €5500", []).max == 5500
    assert read_pay("Salaris: €4500 - €5500").max == 5500


# --- HIR-722: commission-inclusive totals, and "euro" written out --------------------------
ASSEMBLYAI = (
    "The range provided applies to candidates located in the United Kingdom. For candidates "
    "outside of the U.K., compensation ranges may differ; any adjustments will be "
    "communicated throughout the interview process.\n\n"
    "Salary range: £80,000 - 125,000 OTE\n\n"
    "The expected total compensation for this role is listed above (including base salary "
    "and commission). Our total compensation package includes competitive equity grants, "
    "100% employer-paid benefits, and working alongside the team in our London office.\n"
)
CONDUCTOR = (
    "• Moving experimental ML systems into reliable production services.\n"
    "Compensation: Conductor maintains competitive, performance-based compensation programs. "
    "The Berlin base salary range for this role is currently 120,000 - 130,000 euro.\n"
    "Conductor LLC is an equal opportunity employer.\n"
)
ABN_AMRO_TITLE = "Medior Ai Engineer - €63.000 - €90.000 A Year"
ABN_AMRO = (
    "Builds and deploys Generative AI applications end-to-end for a large bank, focusing on "
    "LLMs, RAG pipelines, and agentic workflows. Requires production experience with AI "
    "applications and Python."
)


def test_an_ote_total_including_commission_is_not_base_pay_3680():
    assert read_pay(ASSEMBLYAI, ["London"]) is None


def test_including_commission_in_the_next_sentence_is_a_total_too_3680():
    # Without the word OTE, the sentence after the figures still says they hold commission.
    assert read_pay(ASSEMBLYAI.replace(" OTE", ""), ["London"]) is None


@pytest.mark.parametrize(
    "line",
    [
        "Salary: €70,000 - €90,000 on-target earnings.",
        "Salary: €70,000 - €90,000 per year, including base and commission.",
        "Salary: €70,000 - €90,000 per year.\nThis figure is inclusive of commission.",
    ],
)
def test_on_target_and_including_commission_give_nothing(line):
    assert read_pay(line, ["Berlin"]) is None


def test_a_bonus_on_top_of_base_in_the_next_sentence_keeps_the_base_pay():
    text = "Base salary: €70,000 - €90,000 per year.\nYou are also eligible for an annual bonus."
    assert read_pay(text, ["Berlin"]) == Pay(
        70000, 90000, "EUR", "year", "Base salary: €70,000 - €90,000 per year."
    )


def test_a_range_followed_by_the_word_euro_is_euros_a_year_1824():
    assert read_pay(CONDUCTOR, ["Berlin"]) == Pay(
        120000,
        130000,
        "EUR",
        "year",
        "The Berlin base salary range for this role is currently 120,000 - 130,000 euro.",
    )


@pytest.mark.parametrize("word", ["euro", "Euro", "euros", "EUR"])
def test_euro_written_out_after_a_figure_is_eur(word):
    pay = read_pay(f"Salary: 60.000 - 70.000 {word} per year", ["Berlin"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (60000, 70000, "EUR", "year")


def test_pay_only_in_the_title_is_not_stated_pay_2973():
    # The posting text never states pay; the title's figures carry no pay word.
    from app.extract import extraction_input

    assert read_pay(extraction_input(ABN_AMRO_TITLE, ABN_AMRO), []) is None


# HIR-746: pay shapes the audit of 2026-12-10 found, and the ones it settled as not pay.
FEW_AND_FAR = (
    "AI Product Engineer\n\n🚀 Join an early-stage AI startup in Berlin\n"
    "💰€80k - €120k base + meaningful equity\n🏠 Hybrid, 2 days a week in the office\n"
)


def test_base_pay_with_equity_on_top_is_read_3791():
    assert read_pay(FEW_AND_FAR, ["Berlin"]) == Pay(
        80000, 120000, "EUR", "year", "💰€80k - €120k base + meaningful equity"
    )


@pytest.mark.parametrize(
    "line",
    [
        "Salary: €70,000 - €90,000 plus equity",
        "Base salary €70k–€90k + stock options and bonus.",
        "Compensation: €70,000 - €90,000 per year + generous benefits",
    ],
)
def test_extras_listed_after_base_pay_keep_the_base_pay(line):
    pay = read_pay(line, ["Berlin"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (70000, 90000, "EUR", "year")


@pytest.mark.parametrize(
    "line",
    [
        "Salary: €70,000 - €90,000 + €10,000 bonus",  # the extra has its own figure
        "Salary: €70,000 - €90,000 + commission",  # commission makes it a different pay
        "Salary: €70,000 - €90,000 plus variable pay",
        "Salary: €70,000 - €90,000 + equity, total compensation",
        "Equity: €70,000 - €90,000 + bonus",  # the money itself is not base pay
        "Total compensation €70,000 - €90,000 + equity",
        "Salary: €70,000 - €90,000 including equity",  # no "+": the old rule still applies
    ],
)
def test_extras_that_are_not_only_on_top_still_give_nothing(line):
    assert read_pay(line, ["Berlin"]) is None


def test_a_monthly_k_range_is_read_3716():
    line = "Compensation is $5k–$8k/month based on qualifications."
    assert read_pay(line, ["New York"]) == Pay(5000, 8000, "USD", "month", line)


def test_a_posting_stating_two_monthly_ranges_gives_nothing_3716():
    # 3716's posting states $5k–$8k at the top and $5k–$5.5k in its pay section: picking
    # one is the model's job, so the stored 5,000–5,500 is left as the model read it.
    text = (
        "This is not a full-time job. Compensation is $5k–$8k/month based on "
        "qualifications. Compensation This is a 1099 contractor role, not a full-time "
        "position. Compensation is $5k–$5.5k/month based on qualifications."
    )
    assert read_pay(text, ["New York"]) is None


def test_pay_by_zone_that_never_names_the_zones_gives_nothing_3726():
    text = (
        "Base Salary Range: We determine the base salary range for this role based on your "
        "primary work location:\nZone A:$210,300 - $273,400\n\nZone B:$187,200 - $243,300\n"
    )
    assert read_pay(text, ["San Francisco"]) is None


def test_a_contractor_bill_rate_is_not_pay_3731():
    text = (
        "This 12-month position focuses on developing, training, and deploying machine "
        "learning models, with an advertised bill rate of $88 per hour."
    )
    assert read_pay(text, ["San Francisco"]) is None


def test_an_hourly_rate_only_in_the_title_is_not_stated_pay_3806():
    from app.extract import extraction_input

    title = "Remote Backend Engineer For Ai Systems & Impact - $50 - $100 An Hour - Remote"
    text = "Remote Backend Engineer for AI systems, designing coding problems."
    assert read_pay(extraction_input(title, text), ["Remote (EU)"]) is None
    assert read_pay(extraction_input(title, text), ["San Francisco"]) is None


# HIR-746 follow-up: a pay "package" is total pay (base plus bonus), not base pay.
HUNTER_BOND = (
    "Job title: HPC/GPU Engineer – AI/ML\n\nClient: Trading Firm\n\n"
    "Salary: package of up to $1,000,000\n\nLocation: New York\n\n"
    "Skills: HPC, GPU, AI, ML, Slurm, Ray, Python, Linux\n"
)


def test_a_package_is_not_base_pay_2863():
    assert read_pay(HUNTER_BOND, ["New York"]) is None


@pytest.mark.parametrize(
    "line",
    [
        "Salary: package of up to $1,000,000",
        "Compensation package: $150,000 - $200,000 per year",
        "Total package €90,000 - €110,000",
        "Salary: €70,000 - €90,000 + equity (full package)",
    ],
)
def test_pay_called_a_package_gives_nothing_2863(line):
    assert read_pay(line, ["New York", "Berlin"]) is None


@pytest.mark.parametrize(
    "line, places, want",
    [
        ("Base salary is €85,000 to €160,000 annually, plus equity.", ["Berlin"],
         (85000, 160000, "EUR", "year")),  # 81
        ("Base salary is $130,000 to $170,000 annually, plus founding-hire equity.",
         ["San Francisco"], (130000, 170000, "USD", "year")),  # 723
        ("The United States base range for this position is $164,448–$234,926 USD, plus "
         "equity.", ["New York"], (164448, 234926, "USD", "year")),  # 757
        ("The US base salary range for this full-time position is 134,400.00 USD - "
         "168,000.00 USD, plus bonus, equity, and benefits as applicable.", ["Boston"],
         (134400, 168000, "USD", "year")),  # 1645
    ],
)  # fmt: skip
def test_base_pay_plus_extras_still_reads_after_the_package_rule(line, places, want):
    pay = read_pay(line, places)
    assert (pay.min, pay.max, pay.currency, pay.period) == want


# --- HIR-771: "total cash compensation" is a total, not base pay (job 3842) ------------------
RED_VENTURES = (
    "• You've shipped SDKs, templates, reference apps or other building blocks used by "
    "multiple teams to build agents faster.\n\nCompensation:\n\n"
    "Total Cash Compensation Range: $185,000 – $235,000 per year\n\n"
    "Actual compensation varies based on location, experience, and qualifications.\n\n"
    "Additionally, the following benefits are provided by Red Ventures, subject to "
    "eligibility requirements.\n"
)
RED_VENTURES_QUOTE = "Total Cash Compensation Range: $185,000 – $235,000 per year"
# A separate base figure, with "total compensation" in the sentence after: kept.
BASE_IN_TOTAL = (
    "The base salary range for this role is $150,000 - $200,000 per year. Base salary is "
    "one part of total compensation, which also includes an annual bonus and equity.\n"
)
BASE_IN_TOTAL_QUOTE = "The base salary range for this role is $150,000 - $200,000 per year."


def test_a_total_cash_compensation_range_is_not_base_pay_3842():
    assert states_total_pay(RED_VENTURES, RED_VENTURES_QUOTE)
    assert read_pay(RED_VENTURES, ["New York"]) is None


@pytest.mark.parametrize(
    "text",
    [
        "Total compensation: $150,000 - $200,000 per year.",
        "Salary: $150,000 - $200,000 per year.\nThis range is total cash compensation.",
        "Salary: $150,000 - $200,000 per year in total target cash compensation.",
    ],
)
def test_total_compensation_wording_marks_the_figure_a_total(text):
    quote = text.split("\n")[0]
    assert states_total_pay(text, quote)
    assert read_pay(text, ["New York"]) is None


SALARY_LINE = "Salary: $150,000 - $200,000 per year."


@pytest.mark.parametrize(
    "text, quote",
    [
        (BASE_IN_TOTAL, BASE_IN_TOTAL_QUOTE),
        # the base figure, then the total it is part of, in other words
        (
            "Base pay: $150,000 - $200,000 per year.\nBase pay is part of our total compensation.",
            "Base pay: $150,000 - $200,000 per year.",
        ),
        (SALARY_LINE + "\nBase salary is part of the total compensation.", SALARY_LINE),
        # the whole offer described around the base figure (Workday, job 3093; Intel, 3846)
        (SALARY_LINE + "\nWe offer a total compensation package with stock.", SALARY_LINE),
    ],
)
def test_a_separate_base_figure_inside_total_compensation_is_kept(text, quote):
    assert not states_total_pay(text, quote)
    pay = read_pay(text, ["New York"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (150000, 200000, "USD", "year")


# --- HIR-771 follow-up: the cleanup's dry run would have emptied right pay --------------------
# Adobe (1575, 2605, 2786): a U.S. range and a California range; the California one is this
# San Jose / San Francisco job's pay, and the next sentence's "total target compensation"
# is about sales roles, not this range.
ADOBE = (
    "Expected Pay Range:\nOur compensation reflects the cost of labor across several  U.S. "
    "geographic markets, and we pay differently based on those defined markets. The U.S. pay "
    "range for this position is $139,000 - $257,550 annually. Pay within this range varies "
    "by work location and may also depend on job-related knowledge, skills, and experience. "
    "Your recruiter can share more about the specific salary range for the job location "
    "during the hiring process.\n\n"
    "In California, the pay range for this position is $177,900 - $257,550\n\n"
    "At Adobe, for sales roles starting salaries are expressed as total target compensation "
    "(TTC = base + commission), and short-term incentives are in the form of sales "
    "commission plans. Non-sales roles starting salaries are expressed as base salary and "
    "short-term incentives are in the form of the Annual Incentive Plan (AIP).\n"
)
ADOBE_QUOTE = "In California, the pay range for this position is $177,900 - $257,550"
# Blue Cross Boston (3012): a "benefits package" beside the salary is not a pay package.
BLUE_CROSS = (
    "The position offers a competitive salary ranging from $151,200 to $184,800 per year, "
    "along with a comprehensive benefits package, including paid time off and medical "
    "insurance.\n\nOur organisation is growing.\n"
)
# Nominal (2832): pounds on a San Francisco job; Newtyn (3483): a total compensation figure.
NOMINAL = "Compensation\n\nThe base pay range for this role is £180,000 – £220,000 per year.\n"
NEWTYN = (
    "Newtyn Management | Senior AI Engineer (Full Time) | NYC preferred / Hybrid 2-3 days | "
    "185k - 215k USD Total Compensation + Generous Bonus Package\n\nWe're a NYC hedge fund.\n"
)
NEWTYN_QUOTE = "185k - 215k USD Total Compensation + Generous Bonus Package"


@pytest.mark.parametrize("places", [["San Jose"], ["San Francisco", "San Jose"], ["Los Angeles"]])
def test_the_range_for_the_jobs_own_state_beats_the_countrywide_one_1575_2605_2786(places):
    assert read_pay(ADOBE, places) == Pay(177900, 257550, "USD", "year", ADOBE_QUOTE)
    assert not states_total_pay(ADOBE, ADOBE_QUOTE)


def test_a_state_range_for_another_state_still_gives_nothing():
    # Chicago is not in California: the California line is another place's pay.
    assert read_pay(ADOBE, ["Chicago"]) is None


@pytest.mark.parametrize(
    "text",
    [
        "Salary in Berlin: €70,000 - €90,000 per year.\nSalary in Munich: €80,000 - €95,000.",
        "Salary: €70,000 - €90,000 per year.\nSalary: €80,000 - €95,000 per year.",
    ],
)
def test_two_ranges_with_no_narrower_place_still_give_nothing(text):
    assert read_pay(text, ["Berlin", "Munich"]) is None


def test_a_benefits_package_beside_the_salary_keeps_the_salary_3012():
    pay = read_pay(BLUE_CROSS, ["Boston"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (151200, 184800, "USD", "year")


def test_a_salary_package_is_still_not_base_pay():
    assert read_pay("Salary: package of up to $250,000 per year.", ["New York"]) is None


def test_the_right_lines_of_the_dry_run_still_give_nothing_2832_3483():
    assert read_pay(NOMINAL, ["San Francisco"]) is None  # pounds on a San Francisco job
    assert states_total_pay(NEWTYN, NEWTYN_QUOTE)
    assert read_pay(NEWTYN, ["New York"]) is None


# HIR-689 (job 3735): a single figure given as where pay starts is a floor; one end of a
# range, or a figure with extras on top, is not.
@pytest.mark.parametrize(
    "quote, value, floor",
    [
        ("$110,000 + depending on qualifications", 110000, True),
        ("starts at $90K+ USD for Mid-level", 90000, True),
        ("Gehalt ab 60.000 € brutto im Jahr", 60000, True),
        ("from €60,000 a year", 60000, True),
        ("Salary: $110,000 per year", 110000, False),
        ("from $90,000 to $110,000 per year", 90000, False),
        ("from $90,000 to $110,000 per year", 110000, False),
        ("€90k + equity", 90000, False),
        ("$110,000 + depending on qualifications", 90000, False),
        (None, 110000, False),
    ],
)
def test_a_floor_is_told_from_a_salary(quote, value, floor):
    assert states_floor(quote, value) is floor


# HIR-923: a minimum written any of these ways states where pay starts, not a fixed salary.
# Each was stored as a salary of exactly that figure; none is now.
MINIMUM_WORDINGS = [
    # after the figure
    "Salary: €60,000 or more a year.",
    "Salary: $90K or higher a year.",
    "Salary: £60,000 upwards per year.",
    "Salary: €60,000 minimum per year.",
    "Gehalt: 60.000 € oder mehr pro Jahr.",
    "Salary: €60,000 a year or more.",
    # before it
    "Salary: over €60,000 a year.",
    "Salary: above €60,000 a year.",
    "Salary: upwards of $90,000 a year.",
    "Salary: in excess of £60,000 a year.",
    "Salary: no less than €60,000 a year.",
    "Salary: ≥ €60,000 a year.",
    "Salary: > €60,000 a year.",
    # as a label
    "Minimum salary: $120,000 per year.",
    "Minimum base salary: $120,000 per year.",
    "Salary floor: $120,000 per year.",
    "Mindestgehalt: 60.000 € pro Jahr.",
    "About the role\nMinimum Pay Range\n$140,000.00\nBenefits include health insurance.",
]


@pytest.mark.parametrize("text", MINIMUM_WORDINGS)
def test_a_minimum_in_any_wording_is_not_stored(text):
    assert read_pay(text) is None


@pytest.mark.parametrize(
    "quote, value",
    [
        ("€60,000 or more", 60000),
        ("$90K or higher", 90000),
        ("£60,000 upwards", 60000),
        ("€60,000 minimum", 60000),
        ("60.000 € oder mehr", 60000),
        ("over €60,000", 60000),
        ("above €60,000", 60000),
        ("upwards of $90,000", 90000),
        ("in excess of £60,000", 60000),
        ("no less than €60,000", 60000),
        ("≥ €60,000", 60000),
        ("> €60,000", 60000),
        ("Minimum salary: $120,000", 120000),
        ("Minimum base salary: $120,000", 120000),
        ("Salary floor: $120,000", 120000),
        ("Mindestgehalt: 60.000 €", 60000),
        ("Minimum Pay Range\n$140,000.00", 140000),
    ],
)
def test_a_minimum_in_any_wording_is_a_floor(quote, value):
    assert states_floor(quote, value) is True


@pytest.mark.parametrize(
    "text, read",
    [
        ("Salary: €60,000 a year.", (60000, 60000, "EUR", "year")),
        ("Salary: €60,000 - €80,000 a year.", (60000, 80000, "EUR", "year")),
        ("Salary: €60,000 – €80,000 a year, more than most.", (60000, 80000, "EUR", "year")),
        (
            "Minimum Pay Range\n$140,000.00\nMaximum Pay Range\n$150,000.00\n",
            (140000, 150000, "USD", "year"),
        ),
        ("Salary: $110,000 per year, paid over 12 months.", (110000, 110000, "USD", "year")),
    ],
)
def test_a_range_and_a_fixed_salary_still_store_next_to_the_minimum_words(text, read):
    pay = read_pay(text)
    assert (pay.min, pay.max, pay.currency, pay.period) == read


@pytest.mark.parametrize(
    "quote, value",
    [
        ("Salary: €60,000 a year", 60000),
        ("€60,000 – €80,000 or more", 60000),
        ("Minimum 3 years of experience. Salary: €60,000", 60000),
        ("Gehalt: 60.000 € pro Jahr, über Tarif", 60000),
    ],
)
def test_a_fixed_salary_or_a_range_is_not_a_floor(quote, value):
    assert states_floor(quote, value) is False


# HIR-781: pay on a line of its own under its label, cents, a range in brackets under the
# job title, and "up to" with no bottom figure. Cut from the live postings.
CITI = (
    "Primary Location:\r\nNew York New York United States\r\n"
    "------------------------------------------------------ \r\n\r\n"
    "Primary Location Full Time Salary Range:\r\n$95,770.00 - $133,630.00\r\n\r\n"
    "In addition to salary, Citi's offerings may also include, for eligible employees, "
    "discretionary and formulaic incentive and retention awards.\r\n"
)
RYDER = (
    "The position may also be eligible to receive an annual bonus, commission, and/or "
    "long-term incentive plan based on the level and/or type. Compensation ranges for the "
    "position are below:\n\nPay Type\n\nSalaried\n\nMinimum Pay Range\n\n$140,000.00\n\n"
    "Maximum Pay Range\n\n$150,000.00\n\nBenefits Information\n\n"
    "If you are a current employee at Ryder, please click here "
    "(https://wd5.myworkday.com/ryder/d/task/2998$46522.htmld) to log in to Workday.\n"
)
ALMEDIA = (
    "We are offering a new way to acquire users for the biggest companies in the world.\n\n"
    "AI FULL STACK ENGINEER\n\n(€60K – €130K)\n\n\nABOUT THE ROLE\n\n"
    "You will build and iterate on internal tools and products.\n"
)
SARAGOSSA = (
    "You're still going to be writing code as a lead, so that matters.\n\n"
    "Starting salary will be up to $200,000, plus equity. It's a hybrid setup.\n"
)


def test_cents_on_the_line_under_the_salary_label_4010():
    pay = read_pay(CITI, ["New York"])
    assert pay == Pay(
        95770,
        133630,
        "USD",
        "year",
        "Primary Location Full Time Salary Range:\r\n$95,770.00 - $133,630.00",
    )
    assert pay.quote in CITI


def test_minimum_and_maximum_on_separate_labelled_lines_4074():
    pay = read_pay(RYDER, ["Chicago"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (140000, 150000, "USD", "year")
    assert pay.quote == "Minimum Pay Range\n\n$140,000.00\n\nMaximum Pay Range\n\n$150,000.00"
    assert pay.quote in RYDER


def test_a_range_in_brackets_under_the_job_title_71():
    pay = read_pay(ALMEDIA, ["Berlin"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (60000, 130000, "EUR", "year")
    assert pay.quote == "AI FULL STACK ENGINEER\n\n(€60K – €130K)"


def test_up_to_with_no_bottom_figure_is_the_top_of_the_range_4045():
    pay = read_pay(SARAGOSSA, ["Austin"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (None, 200000, "USD", "year")


@pytest.mark.parametrize(
    "text",
    [
        "Signing bonus\n\n$10,000.00\n",  # a label that is not base pay
        "Our numbers\n\n$95,770.00 - $133,630.00\n",  # a label that names no pay
        "AI FULL STACK ENGINEER\n\n€60K – €130K\n",  # not in brackets: no sign it is pay
        "We raised money.\n\n(€60K – €130K)\n",  # under a sentence, not a heading
        "Minimum Pay Range\n\n$140,000.00\n\nMaximum Bonus Range\n\n$150,000.00\n",
        "Minimum Pay Range\n\n$140,000.00\n\nMaximum Pay Range\n\n€150,000.00\n",
    ],
)
def test_figures_under_a_label_that_does_not_make_them_base_pay_give_nothing(text):
    assert read_pay(text, ["Berlin", "New York"]) is None


def test_a_bottom_figure_that_lost_its_thousands_gives_nothing_300():
    # "$200—$350,000 USD": $200,000 was meant, but storing $200 or guessing is wrong.
    assert read_pay("Base Compensation Range\n\n$200—$350,000 USD\n", ["New York"]) is None
    assert read_pay("Salary: $200 - $350,000 per year.", ["New York"]) is None


# HIR-808: Berlin and Remote (EU) postings that state their pay plainly. The lines are the
# postings' own, with the lines that used to make the reader give up.
CLERA = (  # job 1688
    "Comfort learning unfamiliar domains, taking initiative.\n"
    "Compensation & Benefits\n"
    "€85,000 to €160,000 annually, plus equity. Visa sponsorship is available.\n"
    "Location\nOn-site in Berlin, Germany. Relocation support is available.\n"
)
CASPAR = (  # job 293
    "🏡 100% Remote oder Berlin | 💶 78.000€ – 88.000€ / Jahr | 🌍 Wohnsitz in Deutschland 🇩🇪 |"
    "\n\nCaspar Health is hiring a Remote Senior Backend & AI Engineer.\n"
    "• Monthly homeoffice allowance and meal subsidy\n"
)
ALMETRA = (  # job 279
    "Employee Share Options Program for all permanent employees*\n\n"
    "*Only full-time, permanent roles are eligible for stock options.\n\n"
    "Compensation: €45K – €58K • Offers Equity\n\n"
    "- • €45K – €58K • Offers Equity\n\n"
    "Find more English Speaking Jobs in Germany on Arbeitnow\n"
)
DATAPAO = (  # job 4149
    "-\n\nTop-notch working equipment - You will get a MacBook Pro and a sign-up bonus of 500 "
    "GBP gross (paid with your first payroll) to set up your home office or whatever else you "
    "need to give your best.\n\n"
    "The standard gross salary for this position ranges from 80.000 to 100.000 GBP/year, "
    "depending on your assessed seniority level during the selection process. We also have an "
    "annual bonus scheme in place, ranging from 5.5% to 11% in the UK. \n\n"
    "For particularly strong candidates, we'd be open to considering a slightly higher "
    "compensation range or a more meaningful sign-on bonus.\n"
)
PADDY = (  # job 297
    "Benefits\n\n"
    "- 70.000 bis 100.000 € Bruttojahresgehalt, abhängig von deiner Erfahrung, plus Equity "
    "(VSOP).\n\n"
    "- 100 % Remote-Arbeit.\n\n"
    "- 30 Urlaubstage und 50 € monatlichen steuerfreien Sachbezug.\n"
)


def test_a_range_a_year_with_equity_on_top_under_its_label_1688():
    pay = read_pay(CLERA, ["Berlin"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (85000, 160000, "EUR", "year")
    assert pay.quote == "Compensation & Benefits\n€85,000 to €160,000 annually, plus equity."
    assert pay.quote in CLERA


def test_a_money_emoji_labels_the_pay_and_slash_jahr_is_a_year_293():
    pay = read_pay(CASPAR, ["Remote (EU)"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (78000, 88000, "EUR", "year")
    assert pay.quote in CASPAR


def test_a_bare_repeat_of_the_salary_is_the_same_salary_279():
    pay = read_pay(ALMETRA, ["Berlin"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (45000, 58000, "EUR", "year")
    assert pay.quote == "Compensation: €45K – €58K"


def test_a_sign_up_bonus_does_not_block_the_salary_4149():
    pay = read_pay(DATAPAO, ["London"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (80000, 100000, "GBP", "year")
    assert pay.quote.startswith("The standard gross salary")
    # filed under Remote (EU), pay in pounds is not that place's pay (HIR-689 follow-up)
    assert read_pay(DATAPAO, ["Remote (EU)"]) is None


def test_gross_annual_salary_with_equity_and_a_perk_in_kind_297():
    pay = read_pay(PADDY, ["Berlin", "Remote (EU)"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (70000, 100000, "EUR", "year")
    assert pay.quote.startswith("- 70.000 bis 100.000 € Bruttojahresgehalt")


@pytest.mark.parametrize(
    "text",
    [
        # a figure with no pay word that is not the salary: money of some other kind
        "Compensation: €45K – €58K\n\n- • €50K – €70K • Offers Equity\n",
        "- • €50K – €70K\n\nCompensation: €45K – €58K\n",
        # a signing bonus in the salary's own sentence, or one that names the salary
        "Salary: €70,000 - €80,000 plus a €10,000 signing bonus.",
        "Salary: €70,000 - €80,000.\nOn top of your salary, a €10,000 sign-on bonus.",
        "Gehalt: 70.000 - 80.000 € pro Jahr.\n50 € Sachbezug zusätzlich zum Gehalt.",
        # a money emoji does not make a budget pay
        "Salary: €70,000 - €80,000.\n💶 €2,000 learning budget",
        # extras in brackets that are more than a short code
        "Salary: €70,000 - €90,000 + equity (full package)",
    ],
)
def test_what_hir_808_still_does_not_read(text):
    assert read_pay(text, ["Berlin"]) is None


# HIR-812: a training company's marketing of what its past placements were paid, in the
# posting's own words (job 3881, SynergisticIT, no place).
SYNERGISTIC = (
    "Since 2010, we've helped thousands of candidates land full-time jobs at tech leaders like "
    "Google, Apple, PayPal, Visa, Western Union, Wells Fargo, Client, Paypal, Banking, Wayfair, "
    "Client, Client and hundreds more with Job offers of $95k to $154k. Synergisticit focuses "
    "on closing the gap between your tech skills and what employers want now.\n"
    "Get Hired for Work, Not Another Class\n"
    "Target roles include ML engineer, AI engineer, data scientist, and hybrid seats. Program "
    "marketing cites salaries often $95k–$154k after successful completion and employers such "
    "as Apple, Google, Client, PayPal, and Banking.\n"
)


@pytest.mark.parametrize("places", [[], ["San Jose"], None])
def test_past_placements_pay_is_not_the_jobs_salary_3881(places):
    assert read_pay(SYNERGISTIC, places) is None


@pytest.mark.parametrize(
    "text",
    [
        "Our graduates earn $95,000 - $154,000 per year.",
        "Alumni typically earn salaries of $90k to $120k.",
        "Candidates received job offers of $95k to $154k.",
        "Salaries of $95k–$154k after programme completion.",
    ],
)
def test_marketing_of_past_placements_pay_gives_nothing(text):
    assert read_pay(text, ["San Francisco"]) is None


def test_a_salary_beside_hiring_wording_still_reads():
    pay = read_pay(
        "Salary: $95,000 - $154,000 per year. We make job offers within a week.", ["San Francisco"]
    )
    assert (pay.min, pay.max, pay.currency, pay.period) == (95000, 154000, "USD", "year")


def test_a_one_off_bonus_alone_is_no_salary():
    assert (
        read_pay("A sign-up bonus of 500 GBP gross to set up your home office.", ["London"]) is None
    )


# HIR-822: other money in the posting (company funding, customers' savings, perk budgets)
# neither gives a salary nor blocks the one stated. Each is the live posting's own wording.
VINTED_PERKS = (
    "- Home office support: we provide IT workstation equipment and a personal budget of up to "
    "€540 for home workplace furniture\n"
    "Each year, you’ll be given a learning budget (starting at €3,000), and a total of up to 10 "
    "working days over a 2-year period to support your personal and professional development.\n"
)
HIR_822 = {
    1587: (VINTED_PERKS + "The annual gross salary range for this position is:\n\n€74.000—€100.100 EUR",
           ["Berlin", "Amsterdam"], (74000, 100100, "EUR")),
    1157: (VINTED_PERKS + "The annual gross salary range for this position excluding 8% holiday pay "
           "is:\n\n€53.900—€72.900 EUR", ["Amsterdam"], (53900, 72900, "EUR")),
    3187: ("Global leaders trust Forward, realizing an average of $14.2 million in annual benefits, "
           "according to IDC.\nThe base pay range for this role is between $180,000 and $230,000.",
           ["San Jose"], (180000, 230000, "USD")),
    2587: ("With nearly $500 million in funding to date, Armada is backed by leading investors.\n"
           "Compensation: $183,632 USD - $229,540 USD", ["Seattle"], (183632, 229540, "USD")),
    1296: ("Flagship has deployed over $3 billion in capital toward the development of "
           "transformative life science businesses.\nThe salary range for this role is $136,000 - "
           "$211,750.", ["Boston"], (136000, 211750, "USD")),
    1219: ("Remote work reimbursement: Up to $85/month for mobile and internet.\nBase Compensation "
           "Range\n\n$195,200—$262,200 USD", ["San Jose"], (195200, 262200, "USD")),
    3314: ("We're growing quickly and recently raised our $3B Series G, led by Sands Capital.\n"
           "Compensation: £155,250 – £222,250\n£155,250 – £222,250", ["London"],
           (155250, 222250, "GBP")),
    4200: ("The firm’s expected hiring range for this position is $129,808 - $206,399 depending on "
           "the candidate’s geographic market location.", ["Boston"], (129808, 206399, "USD")),
    2090: ("Expected Hiring Range:\n$76,335.00 - $107,823.75", ["Boston"], (76335, 107824, "USD")),
    4259: ("The position offers a hybrid work schedule, wellbeing budget, and various perks, along "
           "with competitive salary ranges from €50,000 to €110,000 based on experience.",
           ["Amsterdam"], (50000, 110000, "EUR")),
    2126: ("Compensation: £99,000–£165,000 + Bonus + Equity", ["London"], (99000, 165000, "GBP")),
}  # fmt: skip


@pytest.mark.parametrize("job_id", sorted(HIR_822))
def test_the_one_stated_salary_is_read_beside_other_money_hir_822(job_id):
    text, places, want = HIR_822[job_id]
    pay = read_pay(text, places)
    assert pay is not None
    assert (pay.min, pay.max, pay.currency, pay.period) == (*want, "year")
    assert pay.quote in text


@pytest.mark.parametrize(
    "text",
    [
        # a cut-off yearly figure (job 4209)
        "Base salary range: USD 121, per year (Seattle, WA onsite).",
        # other money alone is never a salary
        "With nearly $500 million in funding to date, we are growing.",
        "Remote work reimbursement: Up to $85/month for mobile and internet.",
        "Home office budget of €1,500.",
        # a budget that may be the pay, a perk with a bonus in it, a perk too large to be one
        "Salary: €70,000 - €80,000.\nBudget: €90,000 - €100,000",
        "Salary: €70,000 - €80,000.\nA €5,000 bonus and a learning budget.",
        "Salary: €70,000 - €80,000.\nTraining budget and €90,000 a year.",
        # a full-time figure before "M/W/D" is not in millions
        "Salary: €70,000 - €80,000.\nAI Engineer, €60.000 M/W/D",
        # the perk's own figure in the salary's sentence
        "We offer a competitive salary and a €1,500 learning budget.",
        "A learning budget of €1,500, and a competitive salary.",
        # pay in a package is still a total
        "Compensation package of up to $1 million.\nSalary: $200,000 - $250,000",
    ],
)
def test_what_hir_822_still_does_not_read(text):
    assert read_pay(text) is None


def test_a_small_monthly_figure_is_not_too_small_2206():
    assert too_small_for_a_year(121, 121, "year")
    assert too_small_for_a_year(None, 9_999, "year")
    assert not too_small_for_a_year(350, 350, "month")
    assert not too_small_for_a_year(25, 30, "hour")
    assert not too_small_for_a_year(10_000, 12_000, "year")


# These two gave nothing until HIR-822 ("Company funding ... and perk budgets ... neither give a
# salary nor block one").
@pytest.mark.parametrize(
    "text",
    [
        "Salary: €70,000 - €80,000. We also give a €1,000 learning budget.",
        "We raised $20M. Salary: €70,000 - €80,000.",
    ],
)
def test_funding_or_a_perk_budget_in_its_own_sentence_does_not_block_the_salary(text):
    pay = read_pay(text)
    assert (pay.min, pay.max, pay.currency, pay.period) == (70000, 80000, "EUR", "year")


# HIR-822 follow-up: extras with no figure after ", with" come on top of the stated base range.
WITH_EXTRAS = {
    4091: ("The annual salary range is $250,800–$286,200, with performance-based incentives.",
           ["San Jose"], (250800, 286200)),
    3532: ("Southern California base pay is $234,834–$375,734, with performance and profitability "
           "bonuses and a retirement plan funded by Capital.", ["Los Angeles"], (234834, 375734)),
    3522: ("Seattle base salary is $234,834–$375,734, with performance and profitability bonuses "
           "and a retirement plan.", ["Seattle"], (234834, 375734)),
    3973: ("For Illinois, the target salary range is $98,300–$135,250, with bonus eligibility and "
           "comprehensive benefits.", ["Chicago"], (98300, 135250)),
}  # fmt: skip


@pytest.mark.parametrize("job_id", sorted(WITH_EXTRAS))
def test_extras_after_with_leave_the_base_range_hir_822(job_id):
    text, places, want = WITH_EXTRAS[job_id]
    pay = read_pay(text, places)
    assert pay is not None
    assert (pay.min, pay.max, pay.currency, pay.period) == (*want, "USD", "year")


@pytest.mark.parametrize(
    "text",
    [
        "Salary: $100,000 - $150,000, with commission.",
        "Salary: $100,000 - $150,000, with bonus and commission.",
        "Salary: $100,000 - $150,000, with bonus included.",
        "Salary: $100,000 - $150,000, with incentives making up a third.",
        "Salary: $100,000 - $150,000, with a bonus of $10,000.",
        "Salary: $100,000 - $150,000 OTE, with equity.",
        "Salary: $100,000 - $150,000 including incentives, with equity.",
        "Total compensation: $100,000 - $150,000, with equity.",
        # job 2573 (Visa): the range itself may hold the incentive
        "The estimated salary range for this position is $123,400.00 to $ 191,100.00 USD per "
        "year, which may include potential sales incentive payments (if applicable).",
    ],
)
def test_a_tail_that_says_more_than_extras_still_gives_nothing(text):
    assert read_pay(text, ["Austin"]) is None


def test_extras_after_a_range_whose_top_has_no_sign_of_its_own():
    for tail in (", with annual bonus", " + equity"):
        pay = read_pay(f"Salary: CHF 80,000 - 95,000{tail}")
        assert (pay.min, pay.max, pay.currency, pay.period) == (80000, 95000, "CHF", "year")


# HIR-940: Google writes base pay first and the bonus after it, as a percentage on top. Each
# text is the pay part of the live posting with that id.
GOOGLE_LEAD = (
    "Individual pay is determined by factors including job-related skills, experience, and "
    "relevant education or training.\n\n"
)
GOOGLE = {
    869: ("Germany: €100000 - €103000 (EUR) + 15%", "Munich", (100000, 103000, "EUR")),
    1490: ("US: $147000 - $210000 (USD) + 15%", "New York", (147000, 210000, "USD")),
    2900: ("US: $147000 - $210000 (USD) + 15%", "Seattle", (147000, 210000, "USD")),
    2911: ("US: $174000 - $252000 (USD) + 15%", "Los Angeles", (174000, 252000, "USD")),
    3031: ("US: $207000 - $300000 (USD) + 20%", "San Jose", (207000, 300000, "USD")),
    3865: ("US: $262000 - $364000 (USD) + 25%", "Seattle", (262000, 364000, "USD")),
    4298: ("US: $183000 - $265000 (USD) + 20%", "Austin", (183000, 265000, "USD")),
}


def google_posting(job_id):
    line = f"{GOOGLE[job_id][0]} bonus target + equity + benefits"
    return f"{GOOGLE_LEAD}{line}\n\nLearn more about benefits at Google.", line


@pytest.mark.parametrize("job_id", sorted(GOOGLE))
def test_base_pay_with_a_percentage_bonus_on_top_hir_940(job_id):
    text, line = google_posting(job_id)
    _, city, want = GOOGLE[job_id]
    assert read_pay(text, [city]) == Pay(*want, "year", line)


@pytest.mark.parametrize(
    "text",
    [
        # the range holds the bonus
        "US: $183000 - $265000 (USD) including a 20% bonus",
        "US: $183000 - $265000 (USD) including a 20% bonus target + equity",
        "US: $183000 - $265000 (USD) + 20% bonus target included",
        "US: $183000 - $265000 OTE",
        "US: $183000 - $265000 OTE + 20% bonus target",
        "US OTE: $183000 - $265000 (USD) + 20% bonus target",
        "US: $183000 - $265000 TC + 20% bonus target",
        "Total compensation: $183000 - $265000 (USD) + 20% bonus target",
        "US: $183000 - $265000 (USD) + 20% bonus target\nThis range is total compensation.",
        # other money on top, or no percentage
        "US: $183000 - $265000 (USD) + $20000 bonus target",
        "US: $183000 - $265000 (USD) + 20% bonus target + commission",
        "US: $183000 - $265000 (USD) + bonus target",
        # no range, or a floor
        "US: $183000 (USD) + 20% bonus target",
        "US: $183000+ (USD) + 20% bonus target",
        "US: $183000 - $265000+ + 20% bonus target",
        "US: $183000 - $265000+ 20% bonus target",
        # another place, an unknown one, none, or another currency
        "Germany: €100000 - €103000 (EUR) + 15% bonus target",
        "Canada: $183000 - $265000 (USD) + 20% bonus target",
        "Springfield: $183000 - $265000 (USD) + 20% bonus target",
        "$183000 - $265000 (USD) + 20% bonus target",
        "US: $183000 - $265000 (CAD) + 20% bonus target",
        "US: $183000 - $265000 (EUR) + 20% bonus target",
        # two different ranges
        "US: $183000 - $265000 (USD) + 20% bonus target\n"
        "US: $207000 - $300000 (USD) + 20% bonus target",
    ],
)
def test_what_hir_940_still_does_not_read(text):
    assert read_pay(text, ["Austin"]) is None


def test_the_country_before_the_range_must_fit_every_place_of_the_job():
    text, _ = google_posting(869)
    assert read_pay(text, ["Munich", "Berlin"]) is not None
    assert read_pay(text, ["Munich", "New York"]) is None
    assert read_pay(text, []) is None


# Job 2979, the top of the live posting: total compensation, and a ceiling with no top.
DURLSTON = (
    "AI - ML, Software Engineering\n\n£750k+ TC\n\nAmsterdam\n\n"
    "ML Researcher (HFT) – Boutique Prop Trading firm – Amsterdam/London – Up to £750k+\n\n"
    "A Machine Learning Researcher role for a Prop Trading Firm."
)


@pytest.mark.parametrize("places", [["Amsterdam"], ["London"], ["Amsterdam", "London"]])
def test_tc_is_total_pay_2979(places):
    assert read_pay(DURLSTON, places) is None
    for quote in ("£750k+ TC", "Up to £750k+", "Amsterdam/London – Up to £750k+"):
        assert states_total_pay(DURLSTON, quote)


def test_tc_in_a_pay_sentence_gives_nothing_and_a_base_beside_it_is_not_a_total():
    assert read_pay("Salary: £100,000 - £150,000 TC", ["London"]) is None
    text = "Pay: £150k base, £250k TC"
    assert read_pay(text, ["London"]) is None
    assert not states_total_pay(text, "£150k base")
    assert not states_total_pay(text, text)
    # only those two capitals, right after the figure
    assert not states_total_pay("Salary: £150,000. TC39 member.", "Salary: £150,000.")


# HIR-1002: job 4374 (San Francisco), cut from the live posting. The range has no currency,
# calls itself base pay, and the only money with a sign is the company's revenue.
HARTLEYCO = (
    "I'm working directly with the founding team of a YC-backed AI startup that's surpassed "
    "$100M in annualised revenue run rate.\n\n"
    "• 2+ years of hands-on backend engineering experience.\n\nWhat's on offer:\n\n"
    "• 200K–300K base at Senior level.\n• Meaningful equity.\n"
    "• Comprehensive medical, dental and vision coverage.\n• Relocation support."
)


def test_a_base_range_with_no_currency_on_a_us_job_is_dollars_4374():
    pay = read_pay(HARTLEYCO, ["San Francisco"])
    assert (pay.min, pay.max, pay.currency, pay.period) == (200000, 300000, "USD", "year")
    assert "200K–300K base" in pay.quote and pay.quote in HARTLEYCO
    assert read_pay(HARTLEYCO, ["San Francisco", "New York"]) == pay


@pytest.mark.parametrize(
    "text",
    [
        "Salary range: 170-190 K annually.",  # job 1751, read by the model before
        "Base salary: 170,000 - 190,000 per year",
        "170K - 190K base + equity",
        "170k to 190k base salary, depending on experience",
    ],
)
def test_the_unsigned_wordings_that_are_read(text):
    pay = read_pay(text, ["San Jose"])
    assert pay is not None
    assert (pay.min, pay.max, pay.currency, pay.period) == (170000, 190000, "USD", "year")


@pytest.mark.parametrize(
    "places",
    [["London"], ["Berlin"], ["Remote (EU)"], ["San Francisco", "London"], [], None],
)
def test_an_unsigned_range_is_not_dollars_unless_every_place_is_in_the_us(places):
    assert read_pay(HARTLEYCO, places) is None


@pytest.mark.parametrize(
    "text",
    [
        # no pay word, or a pay word that is not about the range
        "Our product has 200K–300K users.",
        "200K–300K",
        "A customer base of 200K–300K.",
        "200K–300K base users",
        "Salary: competitive. We serve 200K–300K users.",
        "Salary range: 200K–300K records a day",
        # a floor, more than base pay, another period, or too small for a year
        "200K–300K+ base",
        "200K–300K base including bonus",
        "200K–300K base, 400K OTE",
        "200K–300K base. This range is total cash compensation.",
        "Salary: 20-30",
        "Salary: 20,000 - 30,000 per month",
        # another currency, another place, or a second range
        "200K–300K base (INR)",
        "200K–300K base. Paid in Canadian dollars.",
        "200K–300K base in our Toronto office, salary.",
        "Toronto: 200K–300K base",
        "150K–200K base at Mid level.\n200K–300K base at Senior level.",
        "200K–300K base at Senior level.\n300K–400K at Staff level.",
        # money with a sign that may be pay
        "200K–300K base\nSalary: $100,000+",
        "200K–300K base\nWe are a small team.\n$150,000 - $180,000",
    ],
)
def test_what_hir_1002_still_does_not_read(text):
    assert read_pay(text, ["San Francisco"]) is None


# HIR-922: the period comes from the words next to the figures, not from a time word about
# something else in the same sentence; a year's salary is never stored as monthly or hourly.
@pytest.mark.parametrize(
    "line, place, want",
    [
        ("Salary: €70,000 – €90,000, plus a monthly team event", "Berlin", (70000, 90000, "EUR")),
        ("Salary: €70,000 – €90,000, and our office is an hour from Berlin", "Berlin",
         (70000, 90000, "EUR")),
        ("Salary: £60,000 – £70,000, hybrid with 2 office days a month", "London",
         (60000, 70000, "GBP")),
        ("Salary: €65,000 annual, paid monthly", "Berlin", (65000, 65000, "EUR")),
        ("Jahresgehalt: 65.000 € brutto, monatlich ausgezahlt", "Berlin", (65000, 65000, "EUR")),
        ("Salary: €70,000 – €90,000 (we use npm and pnpm)", "Berlin", (70000, 90000, "EUR")),
    ],
)  # fmt: skip
def test_a_time_word_about_something_else_leaves_a_salary_yearly(line, place, want):
    pay = read_pay(line, [place])
    assert pay is not None and (pay.min, pay.max, pay.currency, pay.period) == (*want, "year")


@pytest.mark.parametrize(
    "line, want",
    [
        ("Salary: €4,500 per month", (4500, 4500, "EUR", "month")),
        ("Pay: $60/hour", (60, 60, "USD", "hour")),
        ("Gehalt: 4.500 € brutto pro Monat, 30 Tage Urlaub im Jahr", (4500, 4500, "EUR", "month")),
        ("Monthly salary: €4,500 – €5,500, reviewed once a year", (4500, 5500, "EUR", "month")),
        ("Salary: €60,000 - €70,000 p.a., paid monthly", (60000, 70000, "EUR", "year")),
    ],
)
def test_monthly_and_hourly_pay_still_reads(line, want):
    pay = read_pay(line, ["Berlin"] if "€" in line else ["New York"])
    assert pay is not None and (pay.min, pay.max, pay.currency, pay.period) == want


@pytest.mark.parametrize(
    "line",
    ["Salary: €70,000 – €90,000 per month", "Pay: $25,000 an hour", "Gehalt: 65.000 € pro Monat"],
)
def test_a_year_sized_figure_said_to_be_monthly_or_hourly_gives_nothing(line):
    assert read_pay(line, ["Berlin"] if "€" in line else ["New York"]) is None
    assert too_big_for_period(70000, 90000, "month") and too_big_for_period(None, 25000, "hour")
    assert not too_big_for_period(4500, 19999, "month") and not too_big_for_period(
        70000, 90000, "year"
    )


# HIR-895: three wordings stored a salary the posting does not clearly state.
@pytest.mark.parametrize(
    "text, place",
    [
        # a "+" touching the figure is a minimum, whatever follows it
        ("Salary: $150K+ Bonus", "New York"),
        ("Salary: $150K+ bonus", "New York"),
        # a range, then a second, higher figure for another level
        ("Salary: $120,000 - $150,000 and 200,000 for senior staff, plus equity", "New York"),
        # an intern's stipend is their pay, not a perk: two pays, so none is stored
        (
            "Interns receive a stipend of $8,000 per month plus a travel allowance.\n"
            "Salary: $120,000 - $150,000 per year.",
            "New York",
        ),
        (
            "Trainees receive an allowance of €1,500 per month for travel.\n"
            "Salary: €60,000 - €70,000 per year.",
            "Berlin",
        ),
    ],
)
def test_unclear_pay_wordings_give_no_salary(text, place):
    assert read_pay(text, [place]) is None


def test_a_touching_plus_before_a_bonus_is_a_floor():
    assert states_floor("$150K+ Bonus", 150000)
    assert states_floor("$150K+ bonus", 150000)
    assert not states_floor("€90k + equity", 90000)


@pytest.mark.parametrize(
    "text, place, want",
    [
        ("Compensation: £99,000–£165,000 + Bonus + Equity", "London", (99000, 165000, "GBP")),
        ("Salary: €90k + equity", "Berlin", (90000, 90000, "EUR")),
        ("Salary: CHF 80,000 - 95,000, with bonus", "Zurich", (80000, 95000, "CHF")),
        (
            "Salary: €70,000 - €80,000 per year.\n"
            "Home office budget of €500.\nLearning budget of €1,000 a year.\n"
            "Lunch allowance of €10 per day.",
            "Berlin",
            (70000, 80000, "EUR"),
        ),
    ],
)
def test_extras_on_top_and_perk_budgets_still_leave_the_salary(text, place, want):
    pay = read_pay(text, [place])
    assert pay is not None and (pay.min, pay.max, pay.currency) == want


# HIR-895 review: the intern and hourly words make only a stipend or allowance count as
# pay. Company money and an interns' perk budget still block no salary.
@pytest.mark.parametrize(
    "text, place, want",
    [
        (
            "Our platform processes $2 billion in payments per hour.\n"
            "Salary: €70,000 - €90,000 per year.",
            "Berlin",
            (70000, 90000, "EUR", "year"),
        ),
        (
            "Our $50 million Series B funds a new internship programme.\n"
            "Salary: €70,000 - €90,000 per year.",
            "Berlin",
            (70000, 90000, "EUR", "year"),
        ),
        (
            "Interns receive a $500 home office budget.\nCompensation: $8,000 per month.",
            "New York",
            (8000, 8000, "USD", "month"),
        ),
    ],
)
def test_company_money_and_an_interns_perk_budget_still_leave_the_salary(text, place, want):
    pay = read_pay(text, [place])
    assert pay is not None and (pay.min, pay.max, pay.currency, pay.period) == want


# HIR-924: extra pay that is not a salary was stored as the job's salary when it was the only
# money in the posting (found on d12270f7: "On-call pay: €500 per month" stored as €500 a month).
@pytest.mark.parametrize(
    "line, place",
    [
        ("On-call pay: €500 per month", "Berlin"),
        ("Overtime pay: $60 per hour", "New York"),
        ("Shift differential pay of $3 per hour", "New York"),
        ("13th month salary: €5,000", "Berlin"),
        ("Holiday pay: €2,000 paid in May", "Amsterdam"),
        ("Urlaubs- und Weihnachtsgeld: je 1.500 €", "Berlin"),
        ("Weihnachts- und Urlaubsgeld: je 1.500 € Vergütung", "Berlin"),
        ("Vergütung: Weihnachts- und Urlaubsgeld je 1.500 €", "Berlin"),
        ("Weekend and holiday pay: $60 per hour", "New York"),
        # the holiday phrase is the figures' only label, whatever word follows it (review 2)
        ("Weekend and holiday pay is $60 per hour", "New York"),
        ("Vacation and holiday pay are $60 per hour", "New York"),
        ("Weekend and holiday pay rates: $60 per hour", "New York"),
        ("Holiday and Christmas pay is €1,500", "Berlin"),
        ("Our holiday and Christmas pay amounts to €1,500", "Berlin"),
        ("13th salary: €5,000", "Berlin"),
        (
            "Attraktive Vergütung: 13. Gehalt, Weihnachts- und Urlaubsgeld in Höhe von 1.500 €",
            "Berlin",
        ),
        ("Urlaubsgeld und Weihnachtsgeld: je 1.500 € Vergütung", "Berlin"),
        ("Referral award: $5,000 paid after 90 days", "New York"),
        # review 3: Christmas/holiday bonus or allowance before the sentence's only figure
        ("We offer a competitive salary and Christmas bonus up to €2,000", "Berlin"),
        ("Competitive salary plus a holiday bonus (up to $2,000)", "New York"),
        ("Competitive salary + Christmas bonus (€1,000)", "Berlin"),
        ("Salary negotiable, plus Christmas bonus (€1,500)", "Berlin"),
        ("Competitive salary plus holiday bonus worth up to $2,000", "New York"),
        ("Competitive salary and holiday allowance up to €2,000", "Amsterdam"),
        # review 3: holiday-money label before a non-yearly figure with an earlier pay word
        ("Competitive salary, plus weekend and holiday pay at $60 per hour", "New York"),
        ("Attraktives Gehalt zzgl. Urlaubs- und Weihnachtsgeld (je 1.500 €)", "Berlin"),
        ("Attraktives Gehalt sowie Urlaubs- und Weihnachtsgeld (jeweils 1.500 €)", "Berlin"),
        ("Compensation: Weekend and holiday pay is $60 per hour", "New York"),
        ("Pay: holiday and Christmas pay is €1,500", "Berlin"),
        # holiday pay alone is still refused even at a yearly-sized figure
        ("Weekend and holiday pay is €25,000", "Berlin"),
        # review 3: spelled-out 13th/14th month pay
        ("Thirteenth month pay: €5,000", "Berlin"),
        ("Thirteenth-month salary: €5,000", "Berlin"),
        ("Fourteenth month salary: €5,000", "Berlin"),
        ("Dreizehntes Monatsgehalt: 5.000 €", "Berlin"),
        # review 4: total pay including Christmas/holiday bonus, allowance or holiday pay
        ("Salary: €60,000 per year (including base salary and Christmas bonus)", "Berlin"),
        ("Salary: €60,000 including base and holiday allowance", "Amsterdam"),
        ("Salary: $80,000 per year, inclusive of base pay and holiday bonus", "New York"),
        ("Salary: €60,000 per year, base and Christmas bonus included", "Berlin"),
        ("Gehalt: 60.000 € pro Jahr (inkl. Grundgehalt und Weihnachtsgeld)", "Berlin"),
        ("Gehalt: 60.000 € pro Jahr inklusive Grundgehalt und Urlaubsgeld", "Berlin"),
        ("Salary: €60,000 including base and holiday pay", "Amsterdam"),
        # review 4: additive Christmas/holiday bonus before a yearly-sized figure
        ("Annual salary plus Christmas bonus up to €15,000", "Berlin"),
        ("Annual salary and holiday bonus up to $10,000", "New York"),
        ("We offer a competitive annual salary and Christmas bonus up to $12,000", "New York"),
        ("Competitive salary plus Christmas bonus up to $20,000", "New York"),
        ("Competitive salary and Christmas bonus (€20,000)", "Berlin"),
    ],
)
def test_extra_pay_is_not_the_salary_924(line, place):
    text = f"Machine Learning Engineer\nWe build AI for logistics.\n{line}\nApply now."
    assert read_pay(text, [place]) is None


@pytest.mark.parametrize(
    "text, place, want",
    [
        ("Salary: €4,500 per month", "Berlin", (4500, 4500, "EUR", "month")),
        # extra pay named after the figures with no figure of its own comes on top of base
        ("Pay: $25 per hour plus overtime pay", "New York", (25, 25, "USD", "hour")),
        # holiday money named beside the salary as not included, or on top, is not the pay
        ("Gehalt: 4.500 € pro Monat zzgl. Urlaubsgeld", "Berlin", (4500, 4500, "EUR", "month")),
        (
            "Gehalt: 4.500 € pro Monat zzgl. Urlaubs- und Weihnachtsgeld",
            "Berlin",
            (4500, 4500, "EUR", "month"),
        ),
        (
            "Salary: €4,500 per month, excluding 8% holiday pay",
            "Amsterdam",
            (4500, 4500, "EUR", "month"),
        ),
        (
            "The salary range excluding 8% holiday pay is: €53.900—€72.900",
            "Amsterdam",
            (53900, 72900, "EUR", "year"),
        ),
        (
            "The annual salary excluding 8% holiday pay is €15,000",
            "Berlin",
            (15000, 15000, "EUR", "year"),
        ),
        # holiday pay named after the figures comes on top, like overtime
        ("£25 per hour plus holiday pay", "London", (25, 25, "GBP", "hour")),
        # an intern's small monthly pay is real (job 2206)
        ("Internship. Compensation: €800 per month", "Berlin", (800, 800, "EUR", "month")),
        # a 13-month contract is not a 13th month salary
        ("Salary: €5,000 per month on a 13 month contract", "Berlin", (5000, 5000, "EUR", "month")),
    ],
)
def test_a_salary_by_the_month_or_hour_still_reads_924(text, place, want):
    pay = read_pay(text, [place])
    assert pay is not None and (pay.min, pay.max, pay.currency, pay.period) == want


@pytest.mark.parametrize(
    "text, place",
    [
        ("Salary: €500 per month", "Berlin"),
        ("Pay: $3 per hour", "New York"),
        ("Salary: €800 - €1,200 per month", "Berlin"),
    ],
)
def test_monthly_or_hourly_pay_too_small_for_a_salary_gives_nothing_924(text, place):
    assert read_pay(text, [place]) is None


def test_too_small_for_a_salary_924():
    assert too_small_for_a_salary(500, 500, "month")
    assert too_small_for_a_salary(3, 3, "hour")
    assert not too_small_for_a_salary(1000, 1000, "month")
    assert not too_small_for_a_salary(5, 5, "hour")
    assert not too_small_for_a_salary(350, 350, "month", "Een stagevergoeding van € 350 per maand")
    assert not too_small_for_a_salary(3, 3, "year")  # judged by too_small_for_a_year


# HIR-1175: a clearly stated salary went missing when the same sentence mentioned holidays,
# a bonus, arrows/HTML tags, or interns/trainees in a perks sentence.
@pytest.mark.parametrize(
    "text, place, want",
    [
        # 1. explicit period label before figures beats a time word in a trailing extra/perk
        ("Hourly pay: $50 - $70 plus annual bonus", "New York", (50, 70, "USD", "hour")),
        ("Hourly pay: $50 - $70 + annual bonus", "New York", (50, 70, "USD", "hour")),
        ("Hourly pay: $50 - $70 + Annual Bonus", "New York", (50, 70, "USD", "hour")),
        ("Hourly pay: $50 - $70 + Performance Bonus", "New York", (50, 70, "USD", "hour")),
        ("Hourly pay: $50 - $70 + Discretionary Bonus", "New York", (50, 70, "USD", "hour")),
        (
            "Monthly gross salary: €4,500 - €5,500 and 30 vacation days per year",
            "Berlin",
            (4500, 5500, "EUR", "month"),
        ),
        (
            "Monthly salary: €12,000 – €15,000 with an annual review",
            "Berlin",
            (12000, 15000, "EUR", "month"),
        ),
        # HIR-922 non-regression: yearly salary with trailing monthly/hourly perk (with or without comma)
        (
            "Salary: €70,000 – €90,000 plus a monthly team event",
            "Berlin",
            (70000, 90000, "EUR", "year"),
        ),
        (
            "Salary: €70,000 – €90,000, plus a monthly team event",
            "Berlin",
            (70000, 90000, "EUR", "year"),
        ),
        # 2. _FLOOR_AFTER must not fire on holiday/vacation day counts after the salary
        (
            "Salary: €60,000 per year, minimum 30 days holiday.",
            "Berlin",
            (60000, 60000, "EUR", "year"),
        ),
        (
            "Salary: €60,000 per year, min. 30 days holiday.",
            "Berlin",
            (60000, 60000, "EUR", "year"),
        ),
        (
            "Salary: €60,000 per year, min. of 30 days holiday.",
            "Berlin",
            (60000, 60000, "EUR", "year"),
        ),
        (
            "Salary: €60,000 per year, min. 25 vacation days.",
            "Berlin",
            (60000, 60000, "EUR", "year"),
        ),
        (
            "Salary: €60,000 a year and up to 30 days holiday.",
            "Berlin",
            (60000, 60000, "EUR", "year"),
        ),
        (
            "Salary: €60,000 per year and over 20 days holiday.",
            "Berlin",
            (60000, 60000, "EUR", "year"),
        ),
        (
            "Gehalt: €60,000 pro Jahr und mehr Urlaub.",
            "Berlin",
            (60000, 60000, "EUR", "year"),
        ),
        (
            "Salary: up to €80,000 per year and up to 30 days off.",
            "Berlin",
            (None, 80000, "EUR", "year"),
        ),
        # 3. arrows and HTML tags before a figure are not >= floors
        ("Compensation -> $120,000 per year", "New York", (120000, 120000, "USD", "year")),
        ("Salary => $120,000 per year", "New York", (120000, 120000, "USD", "year")),
        ("Base salary: <b>$120,000 per year", "New York", (120000, 120000, "USD", "year")),
        (
            "Base salary: <strong>$120,000 per year</strong>",
            "New York",
            (120000, 120000, "USD", "year"),
        ),
        # 4. perk stipends/allowances mentioning interns/trainees do not erase the next sentence's salary
        (
            "All employees, including interns, receive a $100 monthly wellness stipend. "
            "Salary: $120,000 - $150,000 per year.",
            "New York",
            (120000, 150000, "USD", "year"),
        ),
        (
            "Interns and full-time staff get a $500 home office stipend. "
            "Salary: $120,000 - $150,000 per year.",
            "New York",
            (120000, 150000, "USD", "year"),
        ),
        (
            "Trainees and staff get a lunch allowance of €10 per day. "
            "Salary: €80,000 - €95,000 per year.",
            "Berlin",
            (80000, 95000, "EUR", "year"),
        ),
    ],
)
def test_salary_beside_bonus_holiday_arrows_or_intern_perks_hir_1175(text, place, want):
    pay = read_pay(text, [place])
    assert pay is not None
    assert (pay.min, pay.max, pay.currency, pay.period) == want
    assert pay.quote in text


@pytest.mark.parametrize(
    "text, place",
    [
        # real minimum salaries stay empty (HIR-923)
        ("Salary: €60,000 minimum", "Berlin"),
        ("Salary: €60,000 per year minimum.", "Berlin"),
        ("Salary: €60,000 and up", "Berlin"),
        ("Salary: €60,000 per year and up.", "Berlin"),
        ("Gehalt: ab €60,000 pro Jahr", "Berlin"),
        # real floors followed by trailing prose must stay empty (HIR-1175 review)
        ("Base salary of $120,000 or more commensurate with experience.", "New York"),
        ("Salary: $120,000 or more to start.", "New York"),
        ("A salary of €60,000 or more is offered.", "Berlin"),
        ("Salary: €60,000 or higher before tax.", "Berlin"),
        ("Salary: $120,000 or higher subject to experience.", "New York"),
        ("Salary: €60,000 upwards commensurate with experience.", "Berlin"),
        ("Gehalt: 60.000 € oder mehr möglich.", "Berlin"),
        ("GEHALT: 60.000 € PRO JAHR UND MEHR MÖGLICH.", "Berlin"),
        ("Gehalt: 60.000 € pro Jahr und mehr Brutto.", "Berlin"),
        ("Salary: €60,000 a year and up commensurate with experience.", "Berlin"),
        # real > / >= floors stay empty
        ("Salary: > $120,000 per year", "New York"),
        ("Salary: >= $120,000 per year", "New York"),
        ("Compensation: >$120,000 per year", "New York"),
        # real intern/trainee-only pay stays empty (HIR-895)
        (
            "Interns receive a stipend of $8,000 per month plus a travel allowance. "
            "Salary: $120,000 - $150,000 per year.",
            "New York",
        ),
        (
            "Trainees receive an allowance of €1,500 per month for travel. "
            "Salary: €60,000 - €70,000 per year.",
            "Berlin",
        ),
        (
            "Interns receive a monthly stipend of €800. Salary: €60,000 - €70,000 per year.",
            "Berlin",
        ),
        (
            "Interns receive a $30/hour travel stipend. Salary: $120,000 - $150,000 per year.",
            "New York",
        ),
    ],
)
def test_real_floors_and_trainee_pay_stay_empty_hir_1175(text, place):
    assert read_pay(text, [place]) is None


@pytest.mark.parametrize(
    "quote, value, floor",
    [
        ("Salary: €60,000 per year, minimum 30 days holiday.", 60000, False),
        ("Salary: €60,000 per year, min. 30 days holiday.", 60000, False),
        ("Salary: €60,000 per year, min. of 30 days holiday.", 60000, False),
        ("Salary: €60,000 per year, min. 25 vacation days.", 60000, False),
        ("€60,000 a year and up to 30 days holiday", 60000, False),
        ("€60,000 per year and over 20 days holiday", 60000, False),
        ("€60,000 pro Jahr und mehr Urlaub", 60000, False),
        ("up to €80,000 per year and up to 30 days off", 80000, False),
        ("Compensation -> $120,000 per year", 120000, False),
        ("Salary => $120,000 per year", 120000, False),
        ("Base salary: <b>$120,000 per year", 120000, False),
        ("€60,000 minimum", 60000, True),
        ("€60,000 and up", 60000, True),
        ("ab €60,000", 60000, True),
        ("> $120,000", 120000, True),
        (">= $120,000", 120000, True),
        ("Base salary of $120,000 or more commensurate with experience.", 120000, True),
        ("Salary: $120,000 or more to start.", 120000, True),
        ("A salary of €60,000 or more is offered.", 60000, True),
        ("Salary: €60,000 or higher before tax.", 60000, True),
        ("Salary: $120,000 or higher subject to experience.", 120000, True),
        ("Salary: €60,000 upwards commensurate with experience.", 60000, True),
        ("Gehalt: 60.000 € oder mehr möglich.", 60000, True),
        ("GEHALT: 60.000 € PRO JAHR UND MEHR MÖGLICH.", 60000, True),
        ("Gehalt: 60.000 € pro Jahr und mehr Brutto.", 60000, True),
        ("Salary: €60,000 a year and up commensurate with experience.", 60000, True),
    ],
)
def test_states_floor_matches_hir_1175(quote, value, floor):
    assert states_floor(quote, value) is floor


# HIR-1176: minimum salaries shown as exact and five other misread pay lines.
@pytest.mark.parametrize(
    "text, place, want",
    [
        # 735-2: explicit "Annual" label before figures beats "paid monthly" after them
        ("Annual salary: £18,000 paid monthly", "London", (18000, 18000, "GBP", "year")),
        ("Annual salary: £60,000 paid monthly", "London", (60000, 60000, "GBP", "year")),
        ("Salary: €65,000 annual paid monthly", "Berlin", (65000, 65000, "EUR", "year")),
        # 735-2 non-regression (PR #1033 review): without a period label before, "paid annually" /
        # "paid per year" after the figure beats a trailing monthly perk
        (
            "Base salary: £18,000 paid annually, with monthly wellness perks",
            "London",
            (18000, 18000, "GBP", "year"),
        ),
        (
            "Salary: €18,000 paid per year, plus a monthly team event",
            "Berlin",
            (18000, 18000, "EUR", "year"),
        ),
        # Swiss-pay decision log preserved: without an annual label, 10k-19.9k paid monthly stays monthly
        ("Salary: £18,000, paid monthly", "London", (18000, 18000, "GBP", "month")),
        ("Salary: CHF 15,000, paid monthly", "Zurich", (15000, 15000, "CHF", "month")),
        # 855-3 non-regression (HIR-1175): general-staff perk mentioning working students keeps salary
        (
            "All employees, including working students, receive a €100 monthly wellness stipend. "
            "Salary: €60,000 - €70,000 per year.",
            "Berlin",
            (60000, 70000, "EUR", "year"),
        ),
        # 855-4 non-regression (HIR-1175 / PR #1033 review): spaced '+' before perks/extras stays a salary
        ("Salary: 90.000 € + Bonus", "Berlin", (90000, 90000, "EUR", "year")),
        ("Salary: €60,000 + bonus", "Berlin", (60000, 60000, "EUR", "year")),
        ("Hourly pay: $50 - $70 + Annual Bonus", "New York", (50, 70, "USD", "hour")),
        ("Salary: 60.000 € + Urlaubsgeld", "Berlin", (60000, 60000, "EUR", "year")),
        ("Salary: 60.000 - 80.000 € + Urlaubsgeld", "Berlin", (60000, 80000, "EUR", "year")),
        ("Salary: 60.000 - 80.000 € + holiday pay", "Berlin", (60000, 80000, "EUR", "year")),
        ("Salary: 60.000 - 80.000 € + 30 days holiday", "Berlin", (60000, 80000, "EUR", "year")),
        # 855-5 non-regression: legitimate bare numbers (year, holiday days, street, headcount, zip)
        (
            "Salary: $120,000 - $150,000 (effective 2026)",
            "New York",
            (120000, 150000, "USD", "year"),
        ),
        (
            "Salary: $120,000 - $150,000 per year, 30 days holiday",
            "New York",
            (120000, 150000, "USD", "year"),
        ),
        (
            "Salary: $120,000 - $150,000 at our 1234 Main Street office",
            "New York",
            (120000, 150000, "USD", "year"),
        ),
        (
            "Salary: $120,000 - $150,000 for a company of 50,000 employees",
            "New York",
            (120000, 150000, "USD", "year"),
        ),
        (
            "Salary: $120,000 - $150,000 serving 50,000 active users",
            "New York",
            (120000, 150000, "USD", "year"),
        ),
        (
            "Salary: $120,000 - $150,000 at a company with 25,000+ global employees",
            "New York",
            (120000, 150000, "USD", "year"),
        ),
        (
            "Salary: $120,000 - $150,000 for 50k+ monthly active users",
            "New York",
            (120000, 150000, "USD", "year"),
        ),
        (
            "Salary: €60,000 - €80,000 in a team of 20,000+ worldwide employees",
            "Berlin",
            (60000, 80000, "EUR", "year"),
        ),
        ("Salary: €60,000 - €80,000 (10115 Berlin)", "Berlin", (60000, 80000, "EUR", "year")),
    ],
)
def test_hir_1176_valid_pay_lines_and_non_regressions(text, place, want):
    pay = read_pay(text, [place])
    assert pay is not None
    assert (pay.min, pay.max, pay.currency, pay.period) == want
    assert pay.quote in text


@pytest.mark.parametrize(
    "text, place",
    [
        # 735-2 non-regression (PR #1033 review): small monthly pay must not be hijacked by "an hour"
        ("Pay: £500 paid monthly, with an hour for lunch", "London"),
        # 810-2: common minimum wordings before and after the figure
        ("Minimum salary of €60,000 per year", "Berlin"),
        ("The minimum salary for this role is €60,000", "Berlin"),
        ("Das Mindestgehalt beträgt 60.000 €", "Berlin"),
        ("Das Mindestgehalt für diese Position beträgt 60.000 €", "Berlin"),
        ("Salary: €60,000 gross per year or more", "Berlin"),
        ("Salaris: €60.000 per jaar of meer", "Amsterdam"),
        ("Salary: €60,000 (minimum) per year", "Berlin"),
        ("Salary: €60,000 per year (minimum)", "Berlin"),
        # 855-3: English "working student(s)" allowance
        (
            "Working students receive an allowance of €1,500 per month for travel. "
            "Salary: €60,000 - €70,000 per year.",
            "Berlin",
        ),
        (
            "Working student receives a stipend of €1,200 per month. "
            "Salary: €60,000 - €70,000 per year.",
            "Berlin",
        ),
        # 855-4: trailing '+' after trailing currency symbol or code
        ("Salary: 90.000€+ Bonus", "Berlin"),
        ("Salary: 90k€+ Bonus", "Berlin"),
        ("Salary: 90.000€+", "Berlin"),
        ("Salary: 90.000 EUR+ bonus", "Berlin"),
        ("Salary: 150,000 USD+", "New York"),
        # 855-5: unsigned second pay figure in the same salary sentence
        ("Salary: $120,000 - $150,000 and 200,000 for senior staff", "New York"),
        ("Salary: $120,000 - $150,000 and 200,000 for senior engineers", "New York"),
        ("Salary: $120,000 - $150,000 and 200k for senior staff", "New York"),
        ("Gehalt: 60.000 - 80.000 € und 100.000 für Senior", "Berlin"),
        ("Salary: $120,000 - $150,000 for mid-level, 180,000 - 200,000 for senior", "New York"),
    ],
)
def test_hir_1176_floors_working_students_and_second_pay_stay_empty(text, place):
    assert read_pay(text, [place]) is None


@pytest.mark.parametrize(
    "quote, value, text, floor",
    [
        # 810-2
        ("Minimum salary of €60,000 per year", 60000, None, True),
        ("The minimum salary for this role is €60,000", 60000, None, True),
        ("Das Mindestgehalt beträgt 60.000 €", 60000, None, True),
        ("€60,000 gross per year or more", 60000, None, True),
        ("€60.000 per jaar of meer", 60000, None, True),
        ("€60,000 (minimum) per year", 60000, None, True),
        # 855-4
        ("90.000€+ Bonus", 90000, None, True),
        ("90k€+ Bonus", 90000, None, True),
        ("90.000€+", 90000, None, True),
        ("90.000 EUR+ bonus", 90000, None, True),
        ("150,000 USD+", 150000, None, True),
        ("90.000 € + Bonus", 90000, None, False),
        ("€60,000 + bonus", 60000, None, False),
        # 810-3: over-short quote checked against surrounding posting text
        ("€60,000", 60000, "Salary: from €60,000 a year.", True),
        ("€60,000", 60000, "Minimum Pay Range\n€60,000", True),
        ("€60,000", 60000, "Salary: €60,000 or more", True),
        ("€60,000", 60000, "Salary: €60,000 a year.", False),
        ("€60,000", 60000, "Salary: from €60,000 to €80,000 a year.", False),
        (
            "$140,000.00",
            140000,
            "Minimum Pay Range\n$140,000.00\nMaximum Pay Range\n$150,000.00",
            False,
        ),
    ],
)
def test_states_floor_matches_hir_1176(quote, value, text, floor):
    assert states_floor(quote, value, text) is floor


# --- HIR-1061: job 428 ("base and equity" band) and job 597 (multi-level bands) ---------------
CLERA_428 = (
    "COMPENSATION & BENEFITS\n\n"
    "- Salary: $180,000 – $400,000 USD annually (reflecting a wide band across base and equity "
    "depending on experience).\n\n"
    "- Early-stage equity in a venture-backed startup.\n"
)
CLERA_428_QUOTE = "$180,000 – $400,000 USD annually"

DOORDASH_597 = (
    "The national base pay ranges for this position within the United States, "
    "including Illinois and Colorado.\n\n"
    "I4\n\n$124,100—$182,500 USD\n\n"
    "I5\n\n$152,000—$223,500 USD\n\n"
    "I6\n\n$184,300—$271,000 USD\n"
)


def test_job_428_band_across_base_and_equity_is_total_pay():
    assert states_total_pay(CLERA_428, CLERA_428_QUOTE)
    assert read_pay(CLERA_428, ["San Francisco"]) is None


@pytest.mark.parametrize(
    "text, quote",
    [
        ("Pay: $180k–$400k base and equity.", "$180k–$400k base and equity"),
        ("Salary: $180,000 - $400,000 (base salary and equity).", "$180,000 - $400,000"),
        ("Salary: $180,000 - $400,000 (base, bonus, and equity).", "$180,000 - $400,000"),
        ("Salary: $180,000 - $400,000 (base and shares).", "$180,000 - $400,000"),
        ("Salary: $180,000 - $400,000 (base and RSUs).", "$180,000 - $400,000"),
        ("Salary: $180,000 - $400,000 including equity.", "$180,000 - $400,000"),
        ("Salary: $180,000 - $400,000 (inclusive of stock options).", "$180,000 - $400,000"),
        (
            "Salary: $180,000 - $400,000 per year.\nThis range covers base and equity.",
            "Salary: $180,000 - $400,000 per year.",
        ),
        (
            "Salary: $180,000 - $400,000 per year.\nThis range includes equity.",
            "Salary: $180,000 - $400,000 per year.",
        ),
        (
            "The salary range is $180,000 - $400,000 per year. This range includes base + equity.",
            "The salary range is $180,000 - $400,000 per year.",
        ),
        (
            "The salary range is $180,000 - $400,000 per year. "
            "This range includes base + bonus and equity.",
            "The salary range is $180,000 - $400,000 per year.",
        ),
        (
            "The salary range is $180,000 - $400,000 per year. "
            "This range includes base salary plus equity.",
            "The salary range is $180,000 - $400,000 per year.",
        ),
        (
            "The compensation band is $180,000 - $400,000 per year (including base + equity).",
            "The compensation band is $180,000 - $400,000 per year (including base + equity).",
        ),
    ],
)
def test_base_and_equity_band_is_total_pay_hir_1061(text, quote):
    assert states_total_pay(text, quote)
    assert read_pay(text, ["San Francisco"]) is None


@pytest.mark.parametrize(
    "text, quote",
    [
        (
            "Base salary: $180,000 - $220,000 + equity.",
            "Base salary: $180,000 - $220,000 + equity.",
        ),
        (
            "Base salary: $180,000 - $220,000 plus equity.",
            "Base salary: $180,000 - $220,000 plus equity.",
        ),
        (
            "Base salary: $180,000 - $220,000, with equity and benefits.",
            "Base salary: $180,000 - $220,000, with equity and benefits.",
        ),
        (
            "Base salary: $180,000 - $220,000 per year.\n"
            "In addition to base salary, the compensation for this role includes "
            "opportunities for equity grants.",
            "Base salary: $180,000 - $220,000 per year.",
        ),
        (
            "Base salary: $180,000 - $220,000 per year.\n"
            "Our compensation package includes base salary and equity.",
            "Base salary: $180,000 - $220,000 per year.",
        ),
    ],
)
def test_equity_on_top_of_base_is_kept_hir_1061(text, quote):
    assert not states_total_pay(text, quote)
    pay = read_pay(text, ["San Francisco"])
    assert pay is not None
    assert (pay.min, pay.max, pay.currency, pay.period) == (180000, 220000, "USD", "year")


def test_job_597_multi_level_bands_stay_empty_by_rule():
    # Per HIR-689, a posting with separate bands per level (I4/I5/I6) intentionally leaves
    # salary empty rather than guessing a level or combining bands.
    assert read_pay(DOORDASH_597, ["San Francisco"]) is None


@pytest.mark.parametrize(
    "text, quote, expect_read_pay",
    [
        # Negated "not including" / "not inclusive of"
        (
            "Base salary: $180,000 - $220,000 (not including equity).",
            "Base salary: $180,000 - $220,000 (not including equity).",
            False,
        ),
        (
            "Base salary: $180,000 - $220,000 per year. "
            "This range is base salary only, not including equity.",
            "Base salary: $180,000 - $220,000 per year.",
            True,
        ),
        (
            "Salary: $180,000 - $220,000 per year. The above salary is not inclusive of equity.",
            "Salary: $180,000 - $220,000 per year.",
            True,
        ),
        # Following sentence explaining exclusions, add-ons, or total-comp package structure
        (
            "The base salary range for this position is $180,000 - $220,000 per year. "
            "The salary range does not include other components of total compensation, "
            "including equity and bonus.",
            "The base salary range for this position is $180,000 - $220,000 per year.",
            True,
        ),
        (
            "The base salary range for this role is $180,000 - $220,000 per year. "
            "In addition to this salary, employees are eligible for benefits including equity "
            "and 401(k).",
            "The base salary range for this role is $180,000 - $220,000 per year.",
            True,
        ),
        (
            "The base salary range for this role is $180,000 - $220,000 per year. "
            "This salary is one part of our total compensation package, which includes base "
            "salary and equity.",
            "The base salary range for this role is $180,000 - $220,000 per year.",
            True,
        ),
        # Same-sentence add-on or separate total-comp clause after an explicit base salary
        (
            "Base salary: $180,000 - $220,000 + benefits including equity.",
            "Base salary: $180,000 - $220,000 + benefits including equity.",
            False,
        ),
        (
            "The base salary range for this role is $180,000 - $220,000 per year, as part of "
            "a total compensation package that includes base salary and equity.",
            "The base salary range for this role is $180,000 - $220,000 per year",
            False,
        ),
        # Multi-line quotes must keep exclusion/add-on guards active per line
        (
            "Base salary: $180,000 - $220,000 (not including equity).\nRemote in the US.",
            "Base salary: $180,000 - $220,000 (not including equity).\nRemote in the US.",
            False,
        ),
        (
            "Base salary: $180,000 - $220,000 + benefits including equity.\n"
            "Full-time, San Francisco.",
            "Base salary: $180,000 - $220,000 + benefits including equity.\n"
            "Full-time, San Francisco.",
            False,
        ),
        (
            "The base salary range is $180,000 - $220,000.\n"
            "The salary range does not include other components, including equity.\n"
            "Benefits include health and dental.",
            "The base salary range is $180,000 - $220,000.\n"
            "The salary range does not include other components, including equity.\n"
            "Benefits include health and dental.",
            True,
        ),
        # Typographical apostrophe in "doesn’t include"
        (
            "The base salary range is $180,000 - $220,000 per year. "
            "This range doesn’t include other components of total compensation, including equity.",
            "The base salary range is $180,000 - $220,000 per year.",
            True,
        ),
        # "plus" and "along with" add-on wordings
        (
            "Base salary: $180,000 - $220,000 plus benefits including equity.",
            "Base salary: $180,000 - $220,000 plus benefits including equity.",
            False,
        ),
        (
            "Base salary: $180,000 - $220,000, along with a comprehensive benefits package "
            "including equity.",
            "Base salary: $180,000 - $220,000, along with a comprehensive benefits package "
            "including equity.",
            False,
        ),
        # Negated inclusion with "+" add-on and bare "$X - $Y + equity" stay non-total
        (
            "The salary range is $180,000 - $220,000 per year. "
            "This range does not include base + equity.",
            "The salary range is $180,000 - $220,000 per year.",
            True,
        ),
        (
            "$180,000 - $220,000 + equity",
            "$180,000 - $220,000 + equity",
            False,
        ),
        (
            "The base salary (including shift differential) is $180,000 - $220,000 "
            "+ benefits including equity.",
            "The base salary (including shift differential) is $180,000 - $220,000 "
            "+ benefits including equity.",
            False,
        ),
        # Unrelated earlier "including <location>" or "reflects base salary only" before add-on
        (
            "For US roles, including San Francisco, the base salary is $180,000 - $220,000 "
            "per year + benefits including equity.",
            "For US roles, including San Francisco, the base salary is $180,000 - $220,000 "
            "per year + benefits including equity.",
            False,
        ),
        (
            "The base salary range for California, including San Francisco, is "
            "$180,000 - $220,000 per year, along with a comprehensive benefits package "
            "including equity.",
            "The base salary range for California, including San Francisco, is "
            "$180,000 - $220,000 per year, along with a comprehensive benefits package "
            "including equity.",
            False,
        ),
        (
            "The posted range of $180,000 - $220,000 per year reflects base salary only, "
            "plus benefits including equity.",
            "The posted range of $180,000 - $220,000 per year reflects base salary only, "
            "plus benefits including equity.",
            False,
        ),
        # Finite-verb "excludes" spans across commas to the end of the sentence
        (
            "The base salary range for this position is $180,000 - $220,000 per year. "
            "This range excludes other components of total compensation, including equity "
            "and bonus.",
            "The base salary range for this position is $180,000 - $220,000 per year.",
            True,
        ),
        (
            "Base salary: $180,000 - $220,000 per year. "
            "This salary excludes other forms of compensation, including equity and benefits.",
            "Base salary: $180,000 - $220,000 per year.",
            True,
        ),
    ],
)
def test_exclusions_addons_and_total_comp_wrappers_are_not_equity_total_hir_1061(
    text, quote, expect_read_pay
):
    assert not states_total_pay(text, quote)
    if expect_read_pay:
        pay = read_pay(text, ["San Francisco"])
        assert pay is not None
        assert (pay.min, pay.max, pay.currency, pay.period) == (180000, 220000, "USD", "year")


@pytest.mark.parametrize(
    "text, quote",
    [
        (
            "$180,000 - $400,000 (excluding bonus, including equity).",
            "$180,000 - $400,000 (excluding bonus, including equity).",
        ),
        (
            "Excluding relocation, the compensation band is $180,000 - $400,000 covering base "
            "and equity.",
            "$180,000 - $400,000",
        ),
    ],
)
def test_excluding_another_item_does_not_mask_equity_total_hir_1061(text, quote):
    assert states_total_pay(text, quote)
    assert read_pay(text, ["San Francisco"]) is None


# --- HIR-925: other cities (known or not) and Remote (EU) vs office-city pay --------------


@pytest.mark.parametrize(
    "text, places",
    [
        # Ticket examples (known European / UK cities)
        ("Salary for our Lisbon hub: €40,000 – €55,000.", ["Berlin"]),
        ("Salary (Manchester office): £50,000 – £60,000.", ["London"]),
        ("Salary in Edinburgh is £50,000 – £60,000 per year.", ["London"]),
        ("For candidates based in Warsaw or Lisbon, salary is €40,000 – €55,000.", ["Berlin"]),
        # Unknown cities not in _PARENT, across syntactic frames
        ("Salary for our Coimbra hub: €40,000 – €55,000.", ["Berlin"]),
        ("Salary (Exeter office): £45,000 – £55,000.", ["London"]),
        ("Salary in Timbuktu: €40,000 – €55,000.", ["Berlin"]),
        ("For candidates based in Coimbra or Braga, salary is €40,000 – €55,000.", ["Berlin"]),
        ("Salary (Coimbra): €40,000 – €55,000.", ["Berlin"]),
        ("Salary: €40,000 – €55,000 (Coimbra).", ["Berlin"]),
        ("Gehalt am Standort Bielefeld: 55.000 - 70.000 €.", ["Berlin"]),
        ("Salary in Milton Keynes is £50,000 – £60,000.", ["London"]),
        # Remote (EU) with two office-city lines gives nothing (does not pick Berlin)
        (
            "Salary (Berlin): €80,000 – €100,000.\nSalary (Lisbon): €40,000 – €55,000.",
            ["Remote (EU)"],
        ),
        (
            "Salary for our Berlin hub: €80,000 – €100,000.\n"
            "Salary for our Coimbra hub: €40,000 – €55,000.",
            ["Remote (EU)"],
        ),
        # Hybrid Berlin + Remote (EU) with conflicting Berlin vs rest-of-Europe lines gives nothing
        (
            "Salary (Berlin): €80,000 – €100,000.\nSalary (rest of Europe): €65,000 – €80,000.",
            ["Berlin", "Remote (EU)"],
        ),
    ],
)
def test_pay_for_another_city_known_or_unknown_is_refused_hir_925(text, places):
    assert read_pay(text, places) is None


@pytest.mark.parametrize(
    "text, expected_range",
    [
        (
            "Salary (Berlin): €80,000 – €100,000.\nSalary (rest of Europe): €65,000 – €80,000.",
            (65000, 80000),
        ),
        (
            "Salary (Berlin office): €80,000 – €100,000.\nSalary (Remote): €65,000 – €80,000.",
            (65000, 80000),
        ),
        (
            "Salary (Berlin): €80,000 – €100,000.\n"
            "Salary (Lisbon): €40,000 – €55,000.\n"
            "Salary (rest of Europe): €65,000 – €80,000.",
            (65000, 80000),
        ),
        (
            "Salary (Berlin): €80,000 – €100,000.\nSalary (Remote, Europe): €65,000 – €80,000.",
            (65000, 80000),
        ),
    ],
)
def test_remote_eu_prefers_rest_of_europe_or_remote_line_over_office_city_hir_925(
    text, expected_range
):
    pay = read_pay(text, ["Remote (EU)"])
    assert pay is not None
    assert (pay.min, pay.max, pay.currency, pay.period) == (*expected_range, "EUR", "year")


@pytest.mark.parametrize(
    "text, places, expected",
    [
        ("Salary for our Berlin hub: €80,000 – €100,000.", ["Berlin"], (80000, 100000, "EUR")),
        ("Salary (Berlin): €80,000 – €100,000.", ["Berlin"], (80000, 100000, "EUR")),
        (
            "Salary (Berlin): €80,000 – €100,000.\nSalary (rest of Europe): €65,000 – €80,000.",
            ["Berlin"],
            (80000, 100000, "EUR"),
        ),
        (
            "In Berlin, Acme offers a base salary of €80,000 – €100,000.",
            ["Berlin"],
            (80000, 100000, "EUR"),
        ),
        (
            "Salary in Central London is £80,000 – £100,000.",
            ["London"],
            (80000, 100000, "GBP"),
        ),
        (
            "Strong engineer in Machine Learning with a salary of €80,000 – €100,000.",
            ["Berlin"],
            (80000, 100000, "EUR"),
        ),
        (
            "Gehalt: 70.000 – 90.000 € in Vollzeit.",
            ["Berlin"],
            (70000, 90000, "EUR"),
        ),
        (
            "Salary for our Engineering hub: €80,000 – €100,000.",
            ["Berlin"],
            (80000, 100000, "EUR"),
        ),
    ],
)
def test_own_city_and_non_place_capitalised_words_still_store_hir_925(text, places, expected):
    pay = read_pay(text, places)
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == (*expected, "year")


@pytest.mark.parametrize(
    "text",
    [
        "Salary in Łódź: €40,000 – €55,000.",
        "Salary for our Łódź hub: €40,000 – €55,000.",
        "Salary in Košice: €40,000 – €55,000.",
        "Salary in České Budějovice: €40,000 – €55,000.",
        "Salary in Šiauliai: €40,000 – €55,000.",
        "Salary (Žilina office): €40,000 – €55,000.",
        "Salary in Iași: €40,000 – €55,000.",
    ],
)
def test_non_latin1_european_cities_are_refused_on_berlin_hir_925(text):
    assert read_pay(text, ["Berlin"]) is None, text


@pytest.mark.parametrize(
    "text, places, expected",
    [
        (
            "Gehalt: 80.000 € - 100.000 € in Europa.",
            ["Remote (EU)"],
            (80000, 100000, "EUR"),
        ),
        (
            "Gehalt (Berlin): 80.000 € – 100.000 €.\nGehalt (Europa): 65.000 € – 80.000 €.",
            ["Remote (EU)"],
            (65000, 80000, "EUR"),
        ),
        (
            "Gehalt in der Europäischen Union: 70.000 € – 90.000 €.",
            ["Remote (EU)"],
            (70000, 90000, "EUR"),
        ),
        ("Salary: €80,000 – €100,000 (Annually).", ["Berlin"], (80000, 100000, "EUR")),
        ("Salary: €80,000 – €100,000 (Pro Rata).", ["Berlin"], (80000, 100000, "EUR")),
        ("Salary: €80,000 – €100,000 (Annualized).", ["Berlin"], (80000, 100000, "EUR")),
        ("Salary: €80,000 – €100,000 (Mid-Level).", ["Berlin"], (80000, 100000, "EUR")),
        ("Gehalt: 80.000 – 100.000 € (Jahresbrutto).", ["Berlin"], (80000, 100000, "EUR")),
        ("Gehalt: 80.000 – 100.000 € (Bruttojahresgehalt).", ["Berlin"], (80000, 100000, "EUR")),
        ("Gehalt: 80.000 – 100.000 € (Verhandlungsbasis).", ["Berlin"], (80000, 100000, "EUR")),
        (
            "Gehalt: 70.000 – 90.000 € in Abhängigkeit von deiner Erfahrung.",
            ["Berlin"],
            (70000, 90000, "EUR"),
        ),
        (
            "Join our team in Payments — salary €90,000 - €110,000.",
            ["Berlin"],
            (90000, 110000, "EUR"),
        ),
        (
            "Role working across Payments and Logistics, salary €90,000 - €110,000.",
            ["Berlin"],
            (90000, 110000, "EUR"),
        ),
        (
            "Join our team in Fulfilment — salary €90,000 - €110,000.",
            ["Berlin"],
            (90000, 110000, "EUR"),
        ),
    ],
)
def test_europa_and_pay_qualifiers_and_domain_phrases_store_hir_925(text, places, expected):
    pay = read_pay(text, places)
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == (*expected, "year")


@pytest.mark.parametrize(
    "text, places, expected",
    [
        ("Salary: £80,000 – £100,000 (Per Annum).", ["London"], (80000, 100000, "GBP", "year")),
        ("Salary: £80,000 – £100,000 (Per Year).", ["London"], (80000, 100000, "GBP", "year")),
        ("Salary: €5,000 – €6,500 (Per Month).", ["Berlin"], (5000, 6500, "EUR", "month")),
        ("Pay: $60 – $80 (Per Hour).", ["San Francisco"], (60, 80, "USD", "hour")),
        ("Salaris: €5.000 – €6.500 (Bruto).", ["Amsterdam"], (5000, 6500, "EUR", "month")),
        ("Salaris: €5.000 – €6.500 (Fulltime).", ["Amsterdam"], (5000, 6500, "EUR", "month")),
        (
            "Salary: $150,000 – $180,000 (Exempt).",
            ["San Francisco"],
            (150000, 180000, "USD", "year"),
        ),
        (
            "Salary: $150,000 – $180,000 (Non-Exempt).",
            ["San Francisco"],
            (150000, 180000, "USD", "year"),
        ),
        (
            "Salary: $150,000 – $180,000 (Salaried).",
            ["San Francisco"],
            (150000, 180000, "USD", "year"),
        ),
        ("Salary: £80,000 – £100,000 (Indicative).", ["London"], (80000, 100000, "GBP", "year")),
        (
            "Gehalt: 80.000 – 100.000 € (Verhandlungssache).",
            ["Berlin"],
            (80000, 100000, "EUR", "year"),
        ),
        (
            "Gehalt: 80.000 – 100.000 € in Abstimmung mit dir.",
            ["Berlin"],
            (80000, 100000, "EUR", "year"),
        ),
        (
            "Gehalt: 80.000 – 100.000 € in Absprache mit dem Team.",
            ["Berlin"],
            (80000, 100000, "EUR", "year"),
        ),
        (
            "Gehalt: 80.000 – 100.000 € in Vereinbarung.",
            ["Berlin"],
            (80000, 100000, "EUR", "year"),
        ),
        (
            "Salary for our New office: €80,000 – €100,000.",
            ["Berlin"],
            (80000, 100000, "EUR", "year"),
        ),
        (
            "Salary: €80,000 – €100,000 (New Role).",
            ["Berlin"],
            (80000, 100000, "EUR", "year"),
        ),
    ],
)
def test_round2_pay_qualifiers_and_new_non_places_store_hir_925(text, places, expected):
    pay = read_pay(text, places)
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Salary in New Orleans: $110,000 - $130,000.",
        "Salary (New Haven office): $110,000 - $130,000.",
        "Salary for our New Delhi hub: $40,000 - $55,000.",
    ],
)
def test_new_prefixed_other_cities_are_refused_hir_925(text):
    assert read_pay(text, ["San Francisco"]) is None, text


# --- HIR-926: multi-city jobs only keep a narrower band when it applies to all places ------


@pytest.mark.parametrize(
    "text, places",
    [
        # Ticket example 1: Germany + Munich on Berlin + Munich
        (
            "Base salary in Germany: €70,000 – €90,000. Base salary in Munich: €80,000 – €100,000.",
            ["Berlin", "Munich"],
        ),
        # Ticket example 2 (short and full Adobe wording): U.S. + California on San Jose + New York
        (
            "The U.S. base pay range is $139,000 – $257,550. In California, $177,900 – $257,550.",
            ["San Jose", "New York"],
        ),
        (ADOBE, ["San Jose", "New York"]),
        # Europe + Munich on Munich + Amsterdam (testbench case) or Munich + Remote (EU)
        (
            "Base salary in Europe: €70,000 – €90,000. Base salary in Munich: €80,000 – €100,000.",
            ["Munich", "Amsterdam"],
        ),
        (
            "Base salary in Europe: €70,000 – €90,000. Base salary in Munich: €80,000 – €100,000.",
            ["Munich", "Remote (EU)"],
        ),
        # Qualified city names ("Munich, Germany", "San Jose, CA") must not be treated as
        # covering every other city in the enclosing country or state
        (
            "Base salary: €70,000 – €90,000. Base salary in Munich, Germany: €80,000 – €100,000.",
            ["Berlin", "Munich"],
        ),
        (
            "Base salary in Europe: €70,000 – €90,000. "
            "Base salary in Munich, Germany: €80,000 – €100,000.",
            ["Berlin", "Munich"],
        ),
        (
            "Base salary in Germany: €70,000 – €90,000. "
            "Base salary in Munich, Germany: €80,000 – €100,000.",
            ["Berlin", "Munich"],
        ),
        (
            "The U.S. base pay range is $139,000 – $257,550. "
            "In San Jose, CA, the base pay range is $177,900 – $257,550.",
            ["San Jose", "San Francisco"],
        ),
        # Europe + Germany on Berlin + Amsterdam: Germany does not cover Amsterdam
        (
            "Base salary in Europe: €70,000 – €90,000. Base salary in Germany: €75,000 – €95,000.",
            ["Berlin", "Amsterdam"],
        ),
        # 3-tier hierarchy: a broader+narrower reading must not beat an intermediate region
        # that governs the job's other city
        (
            "Base salary in Europe: €70,000 - €90,000. "
            "Base salary in Munich: €70,000 - €90,000. "
            "Base salary in Germany: €80,000 - €100,000.",
            ["Berlin", "Munich"],
        ),
        (
            "Base salary in U.S.: $140,000 - $180,000. "
            "Base salary in San Jose: $140,000 - $180,000. "
            "Base salary in California: $160,000 - $200,000.",
            ["San Francisco", "San Jose"],
        ),
    ],
)
def test_multi_city_job_refuses_narrower_band_that_misses_another_city_hir_926(text, places):
    assert read_pay(text, places) is None, (places, text)


@pytest.mark.parametrize(
    "text, places, expected",
    [
        # One-city jobs still get their narrower band
        (
            "Base salary in Germany: €70,000 – €90,000. Base salary in Munich: €80,000 – €100,000.",
            ["Munich"],
            (80000, 100000, "EUR"),
        ),
        (
            "Base salary in Germany: €70,000 – €90,000. "
            "Base salary in Munich, Germany: €80,000 – €100,000.",
            ["Munich"],
            (80000, 100000, "EUR"),
        ),
        (
            "The U.S. base pay range is $139,000 – $257,550. "
            "In San Jose, CA, the base pay range is $177,900 – $257,550.",
            ["San Jose"],
            (177900, 257550, "USD"),
        ),
        # Multi-city jobs keep the narrower band when it covers every city
        (
            "Base salary in Europe: €70,000 – €90,000. Base salary in Germany: €75,000 – €95,000.",
            ["Berlin", "Munich"],
            (75000, 95000, "EUR"),
        ),
        (
            "Base salary in Germany: €70,000 – €90,000. "
            "Base salary in Berlin: €80,000 – €100,000. "
            "Base salary in Munich: €80,000 – €100,000.",
            ["Berlin", "Munich"],
            (80000, 100000, "EUR"),
        ),
    ],
)
def test_narrower_band_applies_when_it_covers_all_job_places_hir_926(text, places, expected):
    pay = read_pay(text, places)
    assert pay is not None, (places, text)
    assert (pay.min, pay.max, pay.currency, pay.period) == (*expected, "year")


# HIR-1080: four salary-reading fixes from the 2026-12-17 second look.
@pytest.mark.parametrize(
    "text",
    [
        "200K–300K base at Senior level.\n350K base at Staff level.",
        "200K–300K base at Senior level.\nStaff level: up to 400K base.",
        "200K–300K base at Senior level, or 350K base at Staff level.",
        "200K–300K base at Senior level.\nBase salary: 350,000.",
        "200K–300K base at Senior level.\nBase salary:\n350,000",
    ],
)
def test_unsigned_range_with_another_levels_single_figure_gives_nothing_hir_1080(text):
    assert read_pay(text, ["San Francisco"]) is None, text


def test_unsigned_range_ignores_unrelated_non_pay_single_figure_hir_1080():
    text = "200K–300K base at Senior level.\nWe serve 500K users."
    pay = read_pay(text, ["San Francisco"])
    assert pay is not None
    assert (pay.min, pay.max, pay.currency, pay.period) == (200000, 300000, "USD", "year")


@pytest.mark.parametrize(
    "location_raw",
    [
        "San Francisco, CA; Toronto, Canada",
        "San Francisco, CA; Toronto, ON",
        "San Francisco, CA; Tel Aviv",
        "San Francisco, CA; Singapore",
        "San Francisco, CA; Paris",
        "San Francisco, CA; Vancouver",
        "San Francisco, CA; Remote (Global)",
        "San Francisco or Remote (Global)",
        "New York / London",
        "US / Canada",
        "Toronto or Austin, TX",
        "Toronto and Seattle, WA",
        "Paris or Boston, MA",
        "Singapore or Denver, CO",
        "Global or Austin, TX",
        "Canada or Seattle, WA",
        "Toronto\nAustin, TX",
        "San Francisco, CA; Toronto, CA",
        "San Francisco, CA; Vancouver, CA",
        "San Francisco, CA; Montreal, CA",
        "San Francisco, CA; Tel Aviv, IL",
        "San Francisco, CA; Bangalore, IN",
        "San Francisco, CA; Mumbai, IN",
        "San Francisco, CA; Berlin, DE",
        "San Francisco, CA; Buenos Aires, AR",
        "San Francisco, CA; Bogota, CO",
        "San Francisco, CA; Jakarta, ID",
    ],
)
def test_unsigned_range_refuses_untracked_non_us_city_in_location_raw_hir_1080(location_raw):
    assert read_pay(HARTLEYCO, ["San Francisco"], location_raw=location_raw) is None


@pytest.mark.parametrize(
    "loc_header",
    [
        "Location: San Francisco, CA; Toronto, Canada",
        "Locations: San Francisco, CA | Tel Aviv",
        "Office locations: San Francisco, Singapore",
        "Location: San Francisco, CA / Paris",
        "Location:\nSan Francisco, CA; Vancouver",
    ],
)
def test_unsigned_range_refuses_untracked_non_us_city_in_location_line_hir_1080(loc_header):
    text = f"{loc_header}\n\n{HARTLEYCO}"
    assert read_pay(text, ["San Francisco"]) is None


@pytest.mark.parametrize(
    "location_raw",
    [
        "San Francisco, CA",
        "San Francisco, CA (Hybrid)",
        "San Francisco, CA (In-Person)",
        "San Francisco, CA; New York, NY",
        "Cambridge, MA",
        "Boston / Cambridge, MA",
        "Cambridge, Massachusetts",
        "San Francisco, CA; Dublin, CA",
        "San Francisco, CA; Dublin, Ohio",
        "San Francisco, CA; Paris, TX",
        "San Francisco, CA; Albuquerque, New Mexico",
        "Boston, MA (New England)",
        "Portland, OR",
        "Salt Lake City, UT",
        "San Francisco, CA; Geneva, IL",
        "San Francisco, CA; Chicago, IL",
        "San Francisco, CA; Denver, CO",
        "San Francisco, CA; Boise, ID",
        "San Francisco, CA; Wilmington, DE",
        "San Francisco, CA; Indianapolis, IN",
        "San Francisco, CA; Little Rock, AR",
    ],
)
def test_unsigned_range_still_reads_us_only_location_raw_hir_1080(location_raw):
    pay = read_pay(HARTLEYCO, ["San Francisco"], location_raw=location_raw)
    assert pay is not None, location_raw
    assert (pay.min, pay.max, pay.currency, pay.period) == (200000, 300000, "USD", "year")
    with_header = f"Location: {location_raw}\n\n{HARTLEYCO}"
    pay2 = read_pay(with_header, ["San Francisco"], location_raw=location_raw)
    assert pay2 is not None, location_raw
    assert (pay2.min, pay2.max, pay2.currency, pay2.period) == (200000, 300000, "USD", "year")


@pytest.mark.parametrize(
    "text",
    [
        "Base salary range:\n200,000 - 300,000",
        "Base salary range:\n\n200,000 - 300,000",
        "Base salary:\n200K–300K annually",
    ],
)
def test_unsigned_two_line_pay_label_is_read_hir_1080(text):
    pay = read_pay(text, ["San Francisco"])
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == (200000, 300000, "USD", "year")
    assert pay.quote in text


def test_unsigned_two_line_non_pay_stays_empty_hir_1080():
    assert read_pay("Salary range:\n200K–300K records a day", ["San Francisco"]) is None
    assert read_pay("Base salary range:\n200,000 - 300,000", ["London"]) is None
    assert (
        read_pay("The base salary range for this role is 200,000 - 300,000.", ["San Francisco"])
        is None
    )


@pytest.mark.parametrize(
    "text, short_quote",
    [
        ("TC: £300k", "£300k"),
        ("TC up to £300k", "£300k"),
        ("TC:\nUp to £300k", "£300k"),
        ("TC:\nFrom £250k to £300k", "£250k"),
        ("TC:\nFrom £250k to £300k", "£300k"),
        ("£300k (TC)", "£300k"),
        ("Up to £300k in TC", "£300k"),
        ("£300k/year TC", "£300k"),
        ("£300,000 per year TC", "£300,000"),
        ("TC: £200k - £300k", "£300k"),
        ("Up to £300k total comp", "Up to £300k total comp"),
    ],
)
def test_tc_wordings_are_total_pay_hir_1080(text, short_quote):
    assert states_total_pay(text, text), text
    assert states_total_pay(text, short_quote), (text, short_quote)
    assert read_pay(text, ["London"]) is None


def test_tc_wordings_keep_non_total_cases_hir_1080():
    assert not states_total_pay("Salary: £150,000. TC39 member.", "Salary: £150,000.")
    assert not states_total_pay("£150k base, £250k TC", "£150k base")
    assert not states_total_pay("Salary: £150k, £250k TC", "Salary: £150k")


# HIR-896: older HTML postings cleaned to plain text put the "Salary" heading on its own line
# above a bulleted figure, a sub-label ("Range:"), or a prose sentence ("The range is ...").
@pytest.mark.parametrize(
    "raw",
    [
        "<h3>Salary:</h3><ul><li>€60.000 - €80.000</li></ul>",
        "Salary:\n- €60.000 - €80.000",
        "Salary:\n• €60.000 - €80.000",
        "<h3>Salary</h3><p>Range:</p><p>€60.000 - €80.000 per year</p>",
        "Salary\nRange:\n€60.000 - €80.000 per year",
        "<h3>Base salary</h3><p>The range is €60.000 - €80.000 per year</p>",
        "Base salary\nThe range is €60.000 - €80.000 per year",
    ],
)
def test_pay_under_salary_heading_layouts_hir_896(raw):
    from app.html_text import clean_posting_text

    cleaned = clean_posting_text(raw)
    pay = read_pay(cleaned, ["Berlin"])
    assert pay is not None, cleaned
    assert (pay.min, pay.max, pay.currency, pay.period) == (60000, 80000, "EUR", "year")
    assert pay.quote in cleaned


def test_bulleted_pay_under_compensation_heading_1069_hir_896():
    text = "Compensation\n• $153K – $210.5K"
    pay = read_pay(text, ["San Francisco"])
    assert pay is not None
    assert (pay.min, pay.max, pay.currency, pay.period) == (153000, 210500, "USD", "year")
    assert pay.quote == text


@pytest.mark.parametrize(
    "text",
    [
        "Total compensation\n- €60.000 - €80.000",
        "Total compensation\nRange:\n€60.000 - €80.000 per year",
        "Total compensation\nThe range is €60.000 - €80.000 per year",
        "Our numbers\n- €60.000 - €80.000",
        "Salary\nMinimum:\n€60.000",
        "Salary:\n- €60.000 - €80.000\n- €90.000 - €110.000",
        "Base salary\nThe range is €60.000 - €80.000 per year, including bonus",
        "Salary\nThe range starts at €60.000 per year",
        "Salary\nIn Zurich, the range is €60.000 - €80.000 per year",
    ],
)
def test_heading_layouts_still_refuse_non_base_and_ambiguous_pay_hir_896(text):
    assert read_pay(text, ["Berlin"]) is None, text


@pytest.mark.parametrize(
    "text",
    [
        "Salary & Benefits\n- €1,000 learning budget\n\nBase salary: €70,000 - €90,000",
        "Compensation & Mission\nWe raised $50M in Series B funding.\n\nSalary: €70,000 - €90,000",
        "Compensation\n- €5,000 signing bonus\n\nBase salary: €70,000 - €90,000",
        "Salary\nLearning budget:\n€1,000\n\nBase salary: €70,000 - €90,000",
    ],
)
def test_non_salary_money_under_pay_heading_does_not_block_real_salary_hir_896(text):
    pay = read_pay(text, ["Berlin"])
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == (70000, 90000, "EUR", "year")


@pytest.mark.parametrize(
    "text, want",
    [
        ("Compensation\nUp to:\n€120,000", (None, 120000, "EUR", "year")),
        ("Salary\nMaximum:\n€100,000", (None, 100000, "EUR", "year")),
        ("Compensation\nUp to:\n- €120,000", (None, 120000, "EUR", "year")),
        ("Salary\nMaximum:\n• €100,000", (None, 100000, "EUR", "year")),
        ("Salary up to:\n- €120,000", (None, 120000, "EUR", "year")),
    ],
)
def test_ceiling_sublabels_with_colons_read_as_up_to_hir_896(text, want):
    pay = read_pay(text, ["Berlin"])
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == want
    assert pay.quote in text


@pytest.mark.parametrize(
    "text, places",
    [
        # Floor sub-labels with colons (plain and bulleted)
        ("Salary\nFrom:\n€60,000", ["Berlin"]),
        ("Salary\nFrom: €60,000", ["Berlin"]),
        ("Salary\nStarting at:\n€60,000", ["Berlin"]),
        ("Salary\nAt least:\n€60,000", ["Berlin"]),
        ("Gehalt\nAb:\n€60,000", ["Berlin"]),
        ("Gehalt\nMindestens:\n€60,000", ["Berlin"]),
        ("Minimum salary:\n- €60,000", ["Berlin"]),
        ("Salary\nFrom:\n- €60,000", ["Berlin"]),
        ("Salary\nMinimum:\n- €60,000", ["Berlin"]),
        ("Salary\nStarting at:\n• €60,000", ["Berlin"]),
        ("Gehalt\nAb:\n- €60,000", ["Berlin"]),
        # Non-allowlisted sub-labels and non-range prose under pay headings
        ("Salary\nHome office:\n€2,000", ["Berlin"]),
        ("Salary\nLearning & Development:\n€2,000", ["Berlin"]),
        ("Salary\nTotal:\n€200,000", ["Berlin"]),
        ("Salary\nZone 1:\n$180,000 - $220,000", ["San Francisco"]),
        ("Compensation\n- €2,000 for learning and development", ["Berlin"]),
        ("Compensation\nWe provide €2,000 for home office equipment.", ["Berlin"]),
        ("Compensation\n-$50,000", ["San Francisco"]),
        # Non-pay headings that contain "base" or "paid"
        (
            "About Coinbase\nOur enterprise tier costs $50,000 - $80,000 per year.",
            ["San Francisco"],
        ),
        (
            "Our Customer Base\nTypical contracts are $50,000 - $100,000 per year.",
            ["San Francisco"],
        ),
        ("Paid Time Off\nWe give you €2,000 for travel.", ["Berlin"]),
        ("About Coinbase\n- $50,000 - $80,000", ["San Francisco"]),
        ("Our Customer Base\n- $50,000 - $80,000", ["San Francisco"]),
        ("Database\n- $50,000 - $80,000", ["San Francisco"]),
        ("Paid Time Off\n- €2,000", ["Berlin"]),
    ],
)
def test_bug_hunter_false_positives_stay_empty_hir_896(text, places):
    assert read_pay(text, places) is None, text


def test_bulleted_floor_html_and_states_floor_hir_896():
    from app.html_text import clean_posting_text
    from app.pay_text import states_floor

    cleaned = clean_posting_text("<h3>Minimum salary:</h3><ul><li>€60,000</li></ul>")
    assert read_pay(cleaned, ["Berlin"]) is None, cleaned
    assert states_floor("€60,000", 60000, "Minimum salary:\n- €60,000")
    assert states_floor("Minimum salary:\n- €60,000", 60000)
    assert states_floor("€60,000", 60000, cleaned)


# HIR-827 (job 2043): a posting with a single labelled pay zone ("Zone 1 Pay Range") stays
# empty like postings with several zones unless the sentence names cities or states covering
# every place of the job.
DATABRICKS_2043 = (
    "Pay Range Transparency\n"
    "The pay range(s) for this role is listed below.\n\n"
    "Zone 1 Pay Range\n"
    "$219,765—$302,220 USD"
)


def test_single_unnamed_zone_pay_range_stays_empty_2043():
    places = ["San Francisco", "New York", "Boston", "Chicago"]
    assert read_pay(DATABRICKS_2043, places) is None
    assert read_pay(DATABRICKS_2043, ["San Francisco"]) is None
    assert read_pay(DATABRICKS_2043) is None


@pytest.mark.parametrize(
    "text, places",
    [
        (
            "Zone 1 Pay Range: $219,765 - $302,220 USD",
            ["San Francisco", "New York", "Boston", "Chicago"],
        ),
        ("Zone 1 Pay Range: $219,765 - $302,220 USD", ["San Francisco"]),
        ("Zone 2 Base Salary: $180,000 - $220,000", ["Austin"]),
        ("Zone A Pay Range: $210,300 - $273,400", ["San Francisco"]),
        ("Zone-1 Salary: $200,000 - $250,000", ["New York"]),
        ("Zone 1A Pay Range: $200,000 - $250,000", ["New York"]),
        ("Zone II Pay Range: $190,000 - $240,000", ["Boston"]),
        ("Pay Range (Zone 1): $219,765 - $302,220 USD", ["San Francisco"]),
        ("US Zone 1 Pay Range: $219,765 - $302,220 USD", ["San Francisco"]),
        ("US Zone 1 Pay Range\n$219,765—$302,220 USD", ["San Francisco", "New York"]),
        ("Zone 1 Base Salary: 200K–300K", ["San Francisco"]),
        (
            "Zone 1 (San Francisco, New York) Pay Range: $219,765 - $302,220 USD",
            ["San Francisco", "New York", "Boston", "Chicago"],
        ),
        (
            "Zone 1 (Germany) Pay Range: €80,000 - €100,000",
            ["Remote (EU)"],
        ),
    ],
)
def test_unnamed_or_partial_pay_zone_stays_empty_hir_827(text, places):
    assert read_pay(text, places) is None, (text, places)


def test_single_unnamed_zone_in_html_stays_empty_hir_827():
    from app.html_text import clean_posting_text

    html = "<h3>Zone 1 Pay Range</h3><p>$219,765&mdash;$302,220 USD</p>"
    assert (
        read_pay(clean_posting_text(html), ["San Francisco", "New York", "Boston", "Chicago"])
        is None
    )


@pytest.mark.parametrize(
    "text, places, want",
    [
        (
            "Zone 1 (San Francisco, New York) Pay Range: $219,765 - $302,220 USD",
            ["San Francisco", "New York"],
            (219765, 302220, "USD", "year"),
        ),
        (
            "Zone 1 (California) Pay Range: $219,765 - $302,220 USD",
            ["San Francisco", "San Jose"],
            (219765, 302220, "USD", "year"),
        ),
        (
            "Based in our Zone 1 London office, base salary is £80,000 - £100,000.",
            ["London"],
            (80000, 100000, "GBP", "year"),
        ),
        (
            "In this time zone a salary of $150,000 - $200,000 is offered.",
            ["San Francisco"],
            (150000, 200000, "USD", "year"),
        ),
        (
            "Salary: $150,000 - $200,000 (US time zone).",
            ["San Francisco"],
            (150000, 200000, "USD", "year"),
        ),
        (
            "Zone & Co offers a base salary of $150,000 - $200,000.",
            ["Boston"],
            (150000, 200000, "USD", "year"),
        ),
    ],
)
def test_named_zone_covering_job_and_non_zone_prose_still_read_hir_827(text, places, want):
    pay = read_pay(text, places)
    assert pay is not None, (text, places)
    assert (pay.min, pay.max, pay.currency, pay.period) == want


def test_states_unnamed_zone_hir_827():
    from app.pay_text import states_unnamed_zone

    places = ["San Francisco", "New York", "Boston", "Chicago"]
    assert states_unnamed_zone(DATABRICKS_2043, "Zone 1 Pay Range\n$219,765—$302,220 USD", places)
    assert states_unnamed_zone(DATABRICKS_2043, "$219,765—$302,220 USD", places)
    assert states_unnamed_zone(None, "Zone 1 Pay Range: $219,765 - $302,220 USD", places)
    # A short quote cut inside a sentence that DID name San Francisco is kept for San Francisco.
    named = "Salary for San Francisco (Zone 1): $219,765 - $302,220 USD"
    assert not states_unnamed_zone(named, "Zone 1): $219,765 - $302,220 USD", ["San Francisco"])
    assert states_unnamed_zone(named, "Zone 1): $219,765 - $302,220 USD", places)


@pytest.mark.parametrize(
    "text, places",
    [
        # City + state must narrow to the city, not cover every other city in that state
        (
            "Zone 1 (San Francisco, CA) Pay Range: $219,765 - $302,220",
            ["San Francisco", "San Jose"],
        ),
        (
            "Zone 1 (Los Angeles, CA) Pay Range: $180,000 - $240,000",
            ["San Francisco"],
        ),
        (
            "Zone 1 (Austin, TX) Pay Range: $180,000 - $240,000",
            ["Austin", "Dallas"],
        ),
        # Zone heading directly above a labelled salary line
        (
            "Zone 1 Pay Range\nBase Salary: $200,000 - $250,000",
            ["San Francisco", "New York", "Boston", "Chicago"],
        ),
        (
            "Zone 1\nBase Salary: $200,000 - $250,000",
            ["San Francisco"],
        ),
        (
            "Pay Zone 1\nBase salary range: $200,000 - $250,000",
            ["San Francisco"],
        ),
    ],
)
def test_bug_hunter_zone_narrowing_and_heading_above_salary_hir_827(text, places):
    from app.pay_text import states_unnamed_zone

    assert read_pay(text, places) is None, (text, places)
    last_line = text.splitlines()[-1]
    assert states_unnamed_zone(text, text, places), (text, places)
    assert states_unnamed_zone(text, last_line, places), (text, places)


@pytest.mark.parametrize(
    "text, places, want",
    [
        (
            "Zone 1 (San Francisco, CA) Pay Range: $219,765 - $302,220",
            ["San Francisco"],
            (219765, 302220, "USD", "year"),
        ),
        (
            "Office in Zone 1, London.\nBase Salary: £100,000 - £120,000",
            ["London"],
            (100000, 120000, "GBP", "year"),
        ),
        (
            "Zone 1 (San Francisco)\nBase Salary: $200,000 - $250,000",
            ["San Francisco"],
            (200000, 250000, "USD", "year"),
        ),
    ],
)
def test_bug_hunter_zone_positive_cases_still_read_hir_827(text, places, want):
    from app.pay_text import states_unnamed_zone

    pay = read_pay(text, places)
    assert pay is not None, (text, places)
    assert (pay.min, pay.max, pay.currency, pay.period) == want
    assert not states_unnamed_zone(text, text.splitlines()[-1], places)


@pytest.mark.parametrize(
    "text, places",
    [
        # 3-line zone heading + pay label + figures-only line
        (
            "Zone 1 Pay Range\nBase Salary:\n$200,000 - $250,000",
            ["San Francisco", "Boston"],
        ),
        (
            "Zone 1\nBase Salary:\n$200,000 - $250,000",
            ["San Francisco", "Boston"],
        ),
    ],
)
def test_bug_hunter_r2_three_line_zone_heading_stays_empty_hir_827(text, places):
    from app.pay_text import states_unnamed_zone

    assert read_pay(text, places) is None, (text, places)
    lines = text.splitlines()
    assert states_unnamed_zone(text, text, places)
    assert states_unnamed_zone(text, "\n".join(lines[1:]), places)
    assert states_unnamed_zone(text, lines[-1], places)


@pytest.mark.parametrize(
    "text, places",
    [
        ("Zone 1\nBase salary range: 200,000 - 300,000", ["San Francisco", "Boston"]),
        ("Zone 1 Pay Range\nBase salary range: 200,000 - 300,000", ["San Francisco", "Boston"]),
        ("Zone 1\nBase salary range:\n200,000 - 300,000", ["San Francisco", "Boston"]),
        ("Zone 1\n200K–300K base at Senior level.", ["San Francisco", "Boston"]),
    ],
)
def test_bug_hunter_r2_unsigned_salary_under_zone_heading_stays_empty_hir_827(text, places):
    assert read_pay(text, places) is None, (text, places)


def test_bug_hunter_r2_named_zone_three_line_and_unsigned_still_read_hir_827():
    pay_signed = read_pay(
        "Zone 1 (San Francisco)\nBase Salary:\n$200,000 - $250,000", ["San Francisco"]
    )
    assert pay_signed is not None
    assert (pay_signed.min, pay_signed.max, pay_signed.currency, pay_signed.period) == (
        200000,
        250000,
        "USD",
        "year",
    )
    pay_unsigned = read_pay(
        "Zone 1 (San Francisco)\nBase salary range: 200,000 - 300,000", ["San Francisco"]
    )
    assert pay_unsigned is not None
    assert (pay_unsigned.min, pay_unsigned.max, pay_unsigned.currency, pay_unsigned.period) == (
        200000,
        300000,
        "USD",
        "year",
    )


@pytest.mark.parametrize(
    "text, quote, places",
    [
        # Unsigned salary under a zone heading (2-line and 3-line)
        (
            "Zone 1\nBase salary range: 200,000 - 300,000",
            "Base salary range: 200,000 - 300,000",
            ["San Francisco", "Boston"],
        ),
        (
            "Zone 1\nBase salary range:\n200,000 - 300,000",
            "Base salary range:\n200,000 - 300,000",
            ["San Francisco", "Boston"],
        ),
        (
            "Zone 1\nBase salary range:\n200,000 - 300,000",
            "200,000 - 300,000",
            ["San Francisco", "Boston"],
        ),
        # Bulleted figures-only line under a zone heading
        (
            "Zone 1\n• $200,000 - $250,000",
            "$200,000 - $250,000",
            ["San Francisco", "Boston"],
        ),
        (
            "Zone 1\n- $200,000 - $250,000",
            "$200,000 - $250,000",
            ["San Francisco", "Boston"],
        ),
    ],
)
def test_bug_hunter_r3_unsigned_and_bulleted_zone_parity_hir_827(text, quote, places):
    from app.pay_text import states_unnamed_zone

    assert read_pay(text, places) is None, (text, places)
    assert states_unnamed_zone(text, quote, places), (text, quote, places)


def test_bug_hunter_r3_named_zone_bulleted_and_unsigned_stay_allowed_hir_827():
    from app.pay_text import states_unnamed_zone

    bulleted_named = "Zone 1 (San Francisco)\n• $200,000 - $250,000"
    assert not states_unnamed_zone(bulleted_named, "$200,000 - $250,000", ["San Francisco"])
    assert states_unnamed_zone(bulleted_named, "$200,000 - $250,000", ["San Francisco", "Boston"])

    bulleted_pay = "Zone 1 (San Francisco) Pay Range\n• $200,000 - $250,000"
    pay = read_pay(bulleted_pay, ["San Francisco"])
    assert pay is not None
    assert (pay.min, pay.max, pay.currency, pay.period) == (200000, 250000, "USD", "year")

    unsigned_named = "Zone 1 (San Francisco)\nBase salary range: 200,000 - 300,000"
    assert not states_unnamed_zone(
        unsigned_named, "Base salary range: 200,000 - 300,000", ["San Francisco"]
    )


@pytest.mark.parametrize(
    "text",
    [
        "Zone 1 Base Salary Range:\n200,000 - 300,000",
        "Zone 1 Pay Range:\n200,000 - 300,000",
        "Zone 1\n200,000 - 300,000",
    ],
)
def test_bug_hunter_r4_zone_heading_above_bare_figures_stays_empty_hir_827(text):
    from app.pay_text import states_unnamed_zone

    places = ["San Francisco", "Boston"]
    assert read_pay(text, places) is None, text
    assert states_unnamed_zone(text, "200,000 - 300,000", places), text


def test_bug_hunter_r4_named_zone_heading_above_bare_figures_reads_hir_827():
    from app.pay_text import states_unnamed_zone

    text = "Zone 1 (San Francisco, Boston) Base Salary Range:\n200,000 - 300,000"
    places = ["San Francisco", "Boston"]
    pay = read_pay(text, places)
    assert pay is not None, text
    assert (pay.min, pay.max, pay.currency, pay.period) == (200000, 300000, "USD", "year")
    assert not states_unnamed_zone(text, "200,000 - 300,000", places)
