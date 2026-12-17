"""Property tests for the title tidy-up (HIR-821).

The rule: a sales tail after a whole job title goes, what is left is the title in front of it,
tidying again changes nothing, and the job family read from the title never changes."""

from hypothesis import given
from hypothesis import strategies as st

from app.ingest import family_of
from app.titles import clean_title

AI_HEADS = (
    "AI Engineer",
    "Senior Machine Learning Engineer",
    "Field AI Engineer",
    "Generative AI & ML Engineer",
    "Forward Deployed Engineer",
    "Lead LLM Developer (m/w/d)",
)
OTHER_HEADS = ("Software Engineer", "Full Stack Developer", "Backend Engineer", "Data Engineer")
TAILS = (
    "Production Impact",
    "Enterprise Impact & Travel",
    "Startup",
    "Profitable AI Startup",
    "End-to-End Delivery",
    "End-to-End ML Delivery",
    "Deploy LLMs & RAG",
    "Deploy Models at Scale",
    "LLMs, RAG & Fintech",
    "Production GenAI, Data Pipelines",
    "Global Impact",
    "Mission Impact",
    "Power AI at Scale",
)
SEPARATORS = (" - ", " – ", " — ", " | ", " · ", ": ")


@given(st.sampled_from(AI_HEADS), st.sampled_from(SEPARATORS), st.sampled_from(TAILS))
def test_a_sales_tail_after_an_ai_title_goes(head, sep, tail):
    assert clean_title(head + sep + tail) == head
    assert clean_title(head) == head


@given(
    st.sampled_from(AI_HEADS + OTHER_HEADS),
    st.lists(st.tuples(st.sampled_from(SEPARATORS), st.sampled_from(TAILS)), max_size=3),
)
def test_dropping_sales_tails_is_stable_and_never_changes_the_family(head, pieces):
    raw = head + "".join(sep + tail for sep, tail in pieces)
    once = clean_title(raw)
    assert once.startswith(head)
    assert clean_title(once) == once
    assert family_of(once) == family_of(raw)


# HIR-998: board text of kinds that say where, how or for whom, never what.
BOARD_TEXT = (
    " - Boston, MA, Hartford, CT, Newark",
    ", UKI",
    " – Vollzeit (40h)",
    " - Freelance - Freelance",
    " - Now Hiring",
    " : Python : New York",
    " : Python",
    " | YC-Backed AI Startup",
    " | a16z-Backed Startup",
    " — Hybrid Remote for EdTech AI",
    " | Python | Pytorch | Distributed Training | GPU",
)


@given(st.sampled_from(AI_HEADS), st.sampled_from(BOARD_TEXT))
def test_board_text_after_an_ai_title_goes_and_the_family_stays(head, tail):
    if head == "Forward Deployed Engineer" and ("EdTech" in tail or "Pytorch" in tail):
        return  # the title does not name AI, so a tail that does stays
    assert clean_title(head + tail) == head
    assert family_of(head + tail) == family_of(head)


@given(st.sampled_from(OTHER_HEADS), st.sampled_from(BOARD_TEXT))
def test_board_text_never_changes_the_family_except_who_funds_the_employer(head, tail):
    once = clean_title(head + tail)
    assert once.startswith(head)
    assert clean_title(once) == once
    if "-Backed" not in tail:
        assert family_of(once) == family_of(head + tail)
