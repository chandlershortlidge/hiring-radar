"""The rule-based pay reader (HIR-689): one test per way the audit found pay written, and
the shapes it must leave alone. The texts are cut from the live postings named on the
ticket (job ids in each test's name)."""

import pytest

from app.pay_text import Pay, read_pay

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
    pay = read_pay("The total cash range for this position in Madrid is €43,000.00 to €60,500.00.")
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
    pay = read_pay(GRAFANA)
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
        "Salary: €70,000 - €80,000. We also give a €1,000 learning budget.",
        "We raised $20M. Salary: €70,000 - €80,000.",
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
