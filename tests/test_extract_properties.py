"""Rules the checks on the model's answer must keep for any answer it gives (HIR-494).

The model's reading is not deterministic, but what the app does with it is: these
functions check each answer before it is stored, and their bugs were answers stored half
checked. A one-member "any one of" group reached the job page and the assistant tools as
an alternative to nothing (HIR-251, HIR-485). Here Hypothesis plays the model: it
generates answers of every shape, valid and not, and the rules say what may be stored.
No model is called.
"""

from hypothesis import given, strategies as st

from app import extract
from app.extract import Mention

SKILLS = ("python", "rag", "aws", "docker", "sql", "llm", "go")
JD = "We need Python and RAG. Senior role, 5+ years. Fließend Deutsch. MSc in CS. Shipped to production."
QUOTES = (
    "Senior role",
    "5+ years",
    "Fließend Deutsch",
    "MSc in CS",
    "Shipped to production",
    "not in the posting",
    "",
    "  ",
)

group = st.one_of(st.none(), st.integers(1, 4), st.integers(-2, 100))
mention = st.builds(
    Mention,
    st.sampled_from(SKILLS),
    st.sampled_from(("required", "nice_to_have")),
    st.just("x"),
    group,
)


@given(st.lists(mention, max_size=10, unique_by=lambda m: m.skill_id))
def test_no_any_one_of_group_has_one_member_and_groups_count_from_1(mentions):
    settled = extract._settle_groups(mentions)
    assert [m.skill_id for m in settled] == [m.skill_id for m in mentions]
    sizes: dict[int, int] = {}
    for m in settled:
        if m.alternative_group is not None:
            sizes[m.alternative_group] = sizes.get(m.alternative_group, 0) + 1
    assert all(n >= 2 for n in sizes.values())
    assert sorted(sizes) == list(range(1, len(sizes) + 1))


def answer_field(values):
    """A field as the model might fill it: one of the allowed answers, a wrong one, or none."""
    return st.one_of(st.sampled_from(values), st.none(), st.sampled_from(("", "yes", 1, True)))


quote = st.one_of(st.sampled_from(QUOTES), st.none(), st.integers())


@given(answer_field(extract.SENIORITY_LEVELS), answer_field(("stated", "inferred")), quote)
def test_seniority_is_never_half_an_answer(level, basis, signal):
    s = extract.parse_seniority(
        {"seniority": level, "seniority_basis": basis, "seniority_signal": signal}, JD
    )
    if s.level is None:
        assert s == extract.NO_SENIORITY
        return
    assert s.level in extract.SENIORITY_LEVELS and s.basis in ("stated", "inferred")
    assert s.signal is None or extract._norm(s.signal) in extract._norm(JD)
    if s.basis == "stated":
        assert s.signal


@given(answer_field(extract.REQUIREMENT_LEVELS), answer_field(("stated", "inferred")), quote)
def test_german_is_never_half_an_answer(req, basis, signal):
    g = extract.parse_german({"german": req, "german_basis": basis, "german_signal": signal}, JD)
    if g.requirement is None:
        assert g == extract.NO_GERMAN
        return
    # HIR-535: the posting's language is never evidence, so "stated" with a quote is the
    # only way German gets a value.
    assert g.basis == "stated"
    assert g.signal and extract._norm(g.signal) in extract._norm(JD)


@given(
    answer_field(extract.DEGREE_LEVELS),
    answer_field(extract.REQUIREMENT_LEVELS),
    quote,
    st.booleans(),
)
def test_degree_is_never_half_an_answer(level, req, signal, equivalent):
    d = extract.parse_degree(
        {
            "degree": level,
            "degree_requirement": req,
            "degree_signal": signal,
            "degree_or_equivalent": equivalent,
        },
        JD,
    )
    if d.level is None:
        assert d == extract.NO_DEGREE
        return
    assert d.requirement in extract.REQUIREMENT_LEVELS
    assert d.signal and extract._norm(d.signal) in extract._norm(JD)


@given(answer_field(extract.REQUIREMENT_LEVELS), answer_field(("stated", "inferred")), quote)
def test_production_is_never_half_an_answer(req, basis, signal):
    p = extract.parse_production(
        {"production": req, "production_basis": basis, "production_signal": signal}, JD
    )
    if p.requirement is None:
        assert p == extract.NO_PRODUCTION
        return
    assert p.basis == "stated"
    assert p.signal and extract._norm(p.signal) in extract._norm(JD)


title = st.lists(
    st.sampled_from(("Senior", "Werkstudent", "AI", "Engineer", "(m/w/d)", "Lead", "KI")),
    min_size=1,
    max_size=5,
).map(" ".join)
body = st.lists(
    st.sampled_from(("We", "build", "agents", "Python", "\n", "RAG", "Senior")), max_size=80
).map(" ".join)


@given(title, body)
def test_the_model_always_sees_the_title(t, text):
    """Feed jobs keep their title in a column of its own, and the model never saw it, so
    "Senior" in a title was lost (HIR-57). Whatever the posting, the text the model is
    given holds the title near the top, and the whole posting after it."""
    seen = extract.extraction_input(t, text)
    assert extract._norm(t) in extract._norm(seen[: 300 + len(t) + 2])
    assert seen.endswith(text)
