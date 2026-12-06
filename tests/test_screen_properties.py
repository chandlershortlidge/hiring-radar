"""Rules the screens on what may be stored must keep for every input (HIR-494).

Each screen was fixed for the one posting that got past it: an aggregator's search
headline stored as a job title (HIR-96, HIR-107), an agency's posting from a country-wide
feed (HIR-220), a fake posting linking to a data-harvesting site (HIR-441). These state
the rule each one broke, for any spelling Hypothesis builds around it.
"""

from datetime import date

from hypothesis import given, strategies as st

from app import ingest
from app.sources import jsearch
from scripts import agent_label

words = st.lists(
    st.sampled_from(("AI", "Engineer", "Berlin", "Senior", "LLM", "(m/w/d)", "-", "·", "GenAI")),
    min_size=1,
    max_size=6,
).map(" ".join)
days = st.dates(min_value=date(2020, 1, 1), max_value=date(2030, 12, 31))


@given(
    words,
    days,
    st.sampled_from(("%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d", "%d.%m.%y")),
    st.sampled_from((" ", " - ", " · ", " | ", ", ")),
)
def test_a_title_ending_in_the_date_it_was_listed_is_a_headline(title, day, fmt, sep):
    """A real job title never ends in a date; an aggregator's search headline does."""
    assert jsearch.is_headline(f"{title}{sep}{day.strftime(fmt)}")


@given(
    st.sampled_from(ingest.AGENCY_WORDS),
    st.sampled_from(("", "Top ", "The ", "Berlin ")),
    st.sampled_from(("", " GmbH", " Group", " AG", "-Partners")),
    st.data(),
)
def test_an_agency_name_is_caught_however_it_is_spelled(word, before, after, data):
    """Case, spaces, hyphens and dots inside the name make no difference."""
    sep = data.draw(st.sampled_from(("", " ", "-", ".", "_")))
    cut = data.draw(st.integers(0, len(word)))
    spelled = word[:cut] + sep + word[cut:]
    spelled = data.draw(st.sampled_from((str.lower, str.upper, str.title)))(spelled)
    assert ingest.agency_name_word(before + spelled + after)


@given(
    st.sampled_from(ingest.BLOCKED_SITES),
    st.sampled_from(("https://", "http://www.", "https://jobs.", "")),
    st.sampled_from(("", "/apply?id=7", "/lowongan/ai-engineer")),
    st.sampled_from((str.lower, str.upper)),
    st.booleans(),
)
def test_a_posting_naming_a_blocked_site_is_never_stored(site, scheme, path, recase, in_text):
    link = recase(scheme + site + path)
    url, text = (
        ("https://example.com/job", f"Apply at {link}") if in_text else (link, "We build agents.")
    )
    assert ingest.blocked_site(url, text) == site


bullet_line = st.tuples(
    st.sampled_from(agent_label.BULLET_CHARS),
    st.sampled_from(("Python", "Core Requirements", "**Nice-to-haves**", "RAG", "Dein Profil")),
).map(" ".join)
heading = st.sampled_from(
    ("Core Requirements", "Nice-to-haves", "Dein Profil", "**Deine Benefits**")
)


@given(heading, st.lists(bullet_line, min_size=1, max_size=5), st.sampled_from(("", "  ")))
def test_a_list_item_is_never_read_as_a_section_heading(head, bullets, indent):
    """The section a quote sits in is the nearest heading above it, never a list item that
    happens to be short (HIR-95)."""
    posting = head + "\n" + "\n".join(indent + b for b in bullets) + "\n"
    assert agent_label.heading_above(posting, len(posting)) == head.strip("*")


GERMAN = (
    "Als AI Inference Engineer konzipierst und betreibst du produktive LLM-Plattformen.",
    "Wir suchen für unseren Kunden in Frankfurt eine Entwicklerin mit Erfahrung.",
    "Du arbeitest mit dem Team an der Architektur und bist für die Qualität verantwortlich.",
    "Deine Aufgaben sind vielfältig, und wir bieten dir ein starkes Umfeld.",
    "Liebes Netzwerk, für unseren Kunden suchen wir eine erfahrene Person.",
)
TECH = (
    "Python",
    "Kubernetes",
    "RAG",
    "LLM",
    "PyTorch",
    "MLOps",
    "Inference",
    "Pipelines",
    "Cloud",
    "Agentic AI",
)
ENGLISH_TITLES = (
    "AI Inference Engineer (all genders)",
    "Agentic AI Software Engineer (m/w/d) | Frankfurt | 80% Remote",
    "Senior ML Engineer",
    "",
)


@given(
    st.lists(st.sampled_from(GERMAN), min_size=3, max_size=12),
    st.lists(st.sampled_from(TECH), max_size=15),
    st.sampled_from(ENGLISH_TITLES),
)
def test_a_german_posting_with_an_english_title_and_terms_is_german(sentences, terms, title):
    """Two German postings were recorded as English because of their English titles and
    technical words (HIR-355). Neither is a function word, so neither may tip the count.
    Three sentences at least: under that there is too little text to judge, by design."""
    from scripts import new_goldens

    body = " ".join(sentences) + " " + " ".join(terms)
    assert new_goldens.is_german(f"{title}\n\n{body}")
