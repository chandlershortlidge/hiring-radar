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


# HIR-1129: slogans and board words that go whether or not places are kept, and places that go
# only when places may.
JUNK_HIR1129 = (
    " Build AI That Scales",
    " Agentic Ad-Tech Startup",
    " — Protect Next-Gen Intelligence",
    " — Models to Deployment",
    ", End-to-End Product Impact",
    " at Global Scale",
    " - Locals",
    " - Location OPEN",
    " (Sofort einstellen)",
    " - For German Resident Only",
    " - SAID 26-18540",
    " / 1708",
)
PLACES_HIR1129 = (
    ", Hamburg location",
    ", Remote",
    "-100% Remote",
    " (Hybrid NYC or Reno, NV)",
    " | NYC (FiDi)",
    ", The Netherlands",
)
PLAIN_AI_HEADS = ("AI Engineer", "Senior Machine Learning Engineer", "Field AI Engineer")


@given(
    st.sampled_from(PLAIN_AI_HEADS),
    st.sampled_from(JUNK_HIR1129),
    st.sampled_from(("", *PLACES_HIR1129)),
)
def test_hir1129_junk_then_a_place_leaves_the_title_in_front(head, junk, place):
    assert clean_title(head + junk + place) == head
    assert clean_title(head + junk, keep_places=True) == head
    if place:
        assert clean_title(head + place, keep_places=True) == head + place


@given(st.sampled_from(OTHER_HEADS), st.sampled_from(JUNK_HIR1129 + PLACES_HIR1129))
def test_hir1129_junk_never_changes_the_family(head, tail):
    once = clean_title(head + tail)
    assert once.startswith(head)
    assert clean_title(once) == once
    assert family_of(once) == family_of(head + tail)


@given(
    st.sampled_from(AI_HEADS + OTHER_HEADS),
    st.sampled_from(("", " ")),
    st.characters(min_codepoint=0xE000, max_codepoint=0xF8FF),
    st.sampled_from(("",) + JUNK_HIR1129 + PLACES_HIR1129),
)
def test_hir1129_a_private_use_character_is_read_as_a_space(head, space, icon, tail):
    raw = head.replace(" ", space + icon + space) + tail
    assert clean_title(raw) == clean_title(head + tail)
    assert clean_title(icon + raw + icon) == clean_title(head + tail)


# --- HIR-1260 Layer 2: general idempotence and sole-AI-keyword tail preservation ------------

AI_KEYWORD_TAILS = (
    "Deploy LLMs & RAG",
    "LLMs, RAG & Fintech",
    "Production GenAI, Data Pipelines",
    "Power AI at Scale",
    "End-to-End ML Delivery",
)


@given(
    st.sampled_from(AI_HEADS + OTHER_HEADS),
    st.lists(
        st.one_of(
            st.tuples(st.sampled_from(SEPARATORS), st.sampled_from(TAILS)).map(
                lambda x: x[0] + x[1]
            ),
            st.sampled_from(BOARD_TEXT + JUNK_HIR1129 + PLACES_HIR1129),
        ),
        max_size=3,
    ),
    st.booleans(),
)
def test_hir1260_clean_title_is_idempotent_on_realistic_titles(head, pieces, keep_places):
    raw = head + "".join(pieces)
    once = clean_title(raw, keep_places=keep_places)
    twice = clean_title(once, keep_places=keep_places)
    assert twice == once, (raw, once, twice)


@given(
    st.sampled_from(OTHER_HEADS),
    st.sampled_from(SEPARATORS),
    st.sampled_from(AI_KEYWORD_TAILS),
)
def test_hir1260_sole_ai_keyword_in_tail_preserves_ai_track(head, sep, ai_tail):
    """When the sole AI keyword lives in a slogan/keyword tail, cleaning preserves its AI track."""
    raw = f"{head}{sep}{ai_tail}"
    raw_family = family_of(raw)
    cleaned = clean_title(raw)
    assert family_of(cleaned) == raw_family, (raw, cleaned, raw_family, family_of(cleaned))


# --- HIR-894: track invariance over tails with track-naming words and trailing specialisms ---

HIR894_HEADS = (
    *AI_HEADS,
    *OTHER_HEADS,
    "Software Engineer (RAG)",
    "Software Engineer (MLE)",
    "ML Engineer",
)
HIR894_TRACK_TAILS = (
    *TAILS,
    "Deploy ML Platform",
    "Deploy LLMs, Forward Deployed",
    "Deploy Research Models",
    "Deploy Data Science Pipelines",
    "Deploy Team",
    "Deploy Squad",
    "Deploy Engineering",
    "LA, ML & Cloud",
    "Legal AI Startup",
    "Job in Berlin",
    "Job in Hamburg German Careers",
)
HIR894_SPECIALISMS = ("Computer Vision", "NLP", "Speech Recognition")


@given(
    st.sampled_from(HIR894_HEADS),
    st.lists(
        st.tuples(st.sampled_from(SEPARATORS), st.sampled_from(HIR894_TRACK_TAILS)),
        min_size=1,
        max_size=3,
    ),
    st.booleans(),
)
def test_hir894_cleaning_never_changes_the_track_even_with_track_naming_tails(
    head, pieces, keep_places
):
    raw = head + "".join(sep + tail for sep, tail in pieces)
    cleaned = clean_title(raw, keep_places=keep_places)
    assert family_of(cleaned) == family_of(raw), (raw, cleaned, family_of(raw), family_of(cleaned))
    assert clean_title(cleaned, keep_places=keep_places) == cleaned


@given(
    st.sampled_from(AI_HEADS),
    st.sampled_from((": Deploy LLMs", " | Job in Berlin", " - Job in Munich")),
    st.sampled_from((" - ", " | ", " — ")),
    st.sampled_from(HIR894_SPECIALISMS),
)
def test_hir894_a_specialism_after_a_cut_segment_is_preserved(head, middle, sep, specialism):
    raw = f"{head}{middle}{sep}{specialism}"
    cleaned = clean_title(raw)
    assert specialism in cleaned, (raw, cleaned)
    assert family_of(cleaned) == family_of(raw)
    assert clean_title(cleaned) == cleaned
