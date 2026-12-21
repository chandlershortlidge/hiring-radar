"""Property-based invariants for pay parsing and retired-copy dedup (HIR-1260, Layer 2).

- Pay (`app.pay_text.read_pay`): adding an additive holiday/Christmas bonus clause beside
  a valid base salary range never erases that base salary range.
- Dedup (`app.dedup.find_match`): a retired duplicate copy (`Candidate(..., retired=True)`)
  never folds two postings with completely disjoint body text on title alone.
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from app import dedup
from app.pay_text import read_pay

_BASE_WORDS = ("Salary", "Base salary", "Gehalt", "Compensation", "Base pay")
_ADDITIVE_HOLIDAY_CLAUSES = (
    ", plus 8% holiday pay",
    ", plus holiday pay",
    ", excluding 8% holiday pay",
    " plus Christmas bonus",
    " zzgl. Urlaubs- und Weihnachtsgeld",
    " zzgl. Weihnachtsgeld",
)

_TITLES = (
    "Senior AI Engineer",
    "Machine Learning Engineer",
    "Staff LLM Engineer (m/w/d)",
    "Data Scientist",
    "AI Platform Engineer",
)
_COMPANIES = ("Acme GmbH", "Contoso AI", "Nordic Labs AG", "Kestrel Systems")
_BODY_A_VOCAB = (
    "kubernetes",
    "terraform",
    "postgres",
    "grafana",
    "prometheus",
    "kafka",
    "rust",
    "grpc",
    "linux",
    "ansible",
    "nginx",
    "redis",
)
_BODY_B_VOCAB = (
    "biotech",
    "genomics",
    "microscopy",
    "proteomics",
    "wetlab",
    "pathology",
    "chromatography",
    "spectroscopy",
    "clinical",
    "oncology",
    "assay",
    "reagent",
)


@given(
    st.integers(min_value=45_000, max_value=180_000),
    st.integers(min_value=5_000, max_value=60_000),
    st.sampled_from(("EUR", "USD", "GBP")),
    st.sampled_from(_BASE_WORDS),
    st.sampled_from(_ADDITIVE_HOLIDAY_CLAUSES),
)
def test_hir1260_additive_holiday_or_christmas_bonus_never_erases_base_salary(
    lo: int, spread: int, currency: str, word: str, bonus_clause: str
):
    hi = lo + spread
    sign = {"EUR": "€", "USD": "$", "GBP": "£"}[currency]
    base_line = f"{word}: {sign}{lo:,} - {sign}{hi:,} per year"
    with_bonus = f"{base_line}{bonus_clause}."

    base_pay = read_pay(base_line)
    bonus_pay = read_pay(with_bonus)

    assert base_pay is not None, base_line
    assert bonus_pay is not None, with_bonus
    assert (bonus_pay.min, bonus_pay.max, bonus_pay.currency, bonus_pay.period) == (
        lo,
        hi,
        currency,
        "year",
    ), (with_bonus, bonus_pay)


@given(
    st.sampled_from(_COMPANIES),
    st.sampled_from(_TITLES),
    st.lists(st.sampled_from(_BODY_A_VOCAB), min_size=15, max_size=35),
    st.lists(st.sampled_from(_BODY_B_VOCAB), min_size=15, max_size=35),
)
def test_hir1260_retired_copy_never_folds_disjoint_postings_on_title_alone(
    company: str, title: str, words_a: list[str], words_b: list[str]
):
    body_a = " ".join(words_a)
    body_b = " ".join(words_b)
    retired_candidate = dedup.Candidate(
        job_id=42,
        company=company,
        title=title,
        description_text=body_a,
        retired=True,
    )
    match = dedup.find_match(company, title, body_b, [retired_candidate])
    assert match is None, (company, title, body_a, body_b, match)
