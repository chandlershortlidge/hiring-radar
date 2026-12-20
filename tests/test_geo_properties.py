"""Rules placing a posting must keep for every input (HIR-494).

Remote (EU) is the place a Berlin resident can work from without moving. Its bugs came
one variant at a time, each fixed with an example: an aggregator stamped "(remote,
Germany)" onto foreign locations (HIR-98, HIR-111), "Remote within the United States" in
the text slipped past (HIR-109), a US-only job filed under a German town kept the tag
because only its title said "USA" (HIR-455), and a London job with required office days
is tagged too (HIR-443, open). These state the rule all of them broke, for any title and
location Hypothesis builds from the pieces real postings use.

A posting tied to a country is one whose title or location pairs that country with a
remote word or "only" ("Remote - Canada", "(UK only)"). A title naming a country with no
such word ("AI Engineer, US Market") says who the customers are, not where the engineer
lives, and is left out by design (app/geo.py `title_restricts_to_non_eu`). So is a
posting that also names an EU-wide region or Germany ("Remote (US, Germany)"): that one is
EU-remote (HIR-325).
"""

import pytest
from hypothesis import example, given, strategies as st

from app import geo

# Countries outside the EU. The first group is the one app/geo.py named before HIR-510; the
# second is the rest of the places remote postings tie themselves to.
NAMED = (
    "USA",
    "US",
    "U.S.",
    "United States",
    "Canada",
    "UK",
    "United Kingdom",
    "India",
    "LATAM",
    "North America",
    "Latin America",
)
OTHERS = (
    "Australia",
    "Brazil",
    "Singapore",
    "Japan",
    "Mexico",
    "Israel",
    "Switzerland",
    "Argentina",
    "South Africa",
    "New Zealand",
    "Turkey",
    "Philippines",
)

ROLES = ("AI Engineer", "Senior ML Engineer", "Data Scientist", "LLM Engineer (m/f/d)")
SEP = (" - ", " – ", ", ", " | ", " (", " / ")
REMOTE_WORDS = ("Remote", "remote", "Fully Remote", "Work from home")
NO_REGION_LOCATIONS = (
    "",
    "Remote",
    "Anywhere",
    "Remote, Anywhere",
    "Worldwide",
    "Remote (EU)",
    "Germany (remote)",
    "Remote - EMEA",
    "Leipzig, Germany (remote)",
)
CITIES = ("Berlin", "San Francisco, CA", "London, UK", "New York, NY", "Munich, Germany")
TEXTS = ("", "We build agents.", "Fully remote team.", "Remote-first company in Berlin.")

country = st.sampled_from(NAMED + OTHERS)
named_country = st.sampled_from(NAMED)


@st.composite
def tied_title(draw, countries=country) -> str:
    """A title that ties the job to one non-EU country: "AI Engineer - Remote - Canada",
    "AI Engineer (UK only)", "Remote, USA - AI Engineer"."""
    role, c = draw(st.sampled_from(ROLES)), draw(countries)
    shape = draw(st.sampled_from(("remote-country", "country-remote", "only", "front")))
    if shape == "remote-country":
        return (
            f"{role}{draw(st.sampled_from(SEP))}{draw(st.sampled_from(REMOTE_WORDS))}"
            f"{draw(st.sampled_from(SEP))}{c}"
        )
    if shape == "country-remote":
        return f"{role}{draw(st.sampled_from(SEP))}{c}{draw(st.sampled_from(SEP))}Remote"
    if shape == "only":
        return f"{role} ({c} only)"
    return f"Remote, {c} - {role}"


@st.composite
def tied_location(draw) -> str:
    """A location that ties a remote job to one non-EU country: "Remote - Canada",
    "Canada (Remote)", "Remote; United States"."""
    c, r = draw(country), draw(st.sampled_from(REMOTE_WORDS))
    return draw(
        st.sampled_from(
            (
                f"{r} - {c}",
                f"{r}, {c}",
                f"{c} ({r})",
                f"{r} ({c})",
                f"{c}, {r}",
                f"{r}; {c}",
                f"{r} / {c}",
                f"{c} | {r}",
            )
        )
    )


def remote_eu(location, title, text) -> bool:
    return geo.REMOTE_EU in geo.places_of(location, title, text)


@given(
    tied_title(named_country), st.sampled_from(NO_REGION_LOCATIONS + CITIES), st.sampled_from(TEXTS)
)
@example("Fullstack Engineer - Remote - USA", "Remote", "")  # HIR-455, job 1826's shape
def test_a_title_tying_the_job_to_a_named_non_eu_country_is_never_remote_eu(title, location, text):
    assert not remote_eu(location, title, text)


@given(tied_title(), st.sampled_from(NO_REGION_LOCATIONS), st.sampled_from(TEXTS))
@example("AI Engineer - Remote - Australia", "Remote", "")
def test_a_title_tying_the_job_to_any_non_eu_country_is_never_remote_eu(title, location, text):
    assert not remote_eu(location, title, text)


@given(tied_location(), st.sampled_from(("",) + ROLES), st.sampled_from(TEXTS))
@example("Remote; United States", "AI Engineer", "")
def test_a_location_tying_the_job_to_a_non_eu_country_is_never_remote_eu(location, title, text):
    assert not remote_eu(location, title, text)


OFFICE_DAYS = (
    "You will work from our London office at least three days a week.",
    "Hybrid: 2 days per week in the office.",
    "This is a hybrid role with 3 office days a week in Berlin.",
    "We expect you on-site four days a week.",
)


@pytest.mark.xfail(
    strict=True,
    reason="HIR-443: required office days are not read, so a hybrid job keeps the Remote (EU) tag",
)
@given(
    st.sampled_from(("Remote", "Remote (EU)", "Remote - EMEA", "")),
    st.sampled_from(ROLES),
    st.sampled_from(OFFICE_DAYS),
)
@example("Remote", "Applied AI Engineer", OFFICE_DAYS[0])  # job 1327's shape
def test_a_job_that_requires_office_days_is_never_remote_eu(location, title, text):
    assert not remote_eu(location, title, text)


location_text = st.one_of(
    st.text(max_size=40),
    st.lists(
        st.sampled_from(CITIES + NO_REGION_LOCATIONS + ("Hybrid", "Canada", "Ontario")), max_size=3
    ).map("; ".join),
)


@given(
    location_text,
    st.one_of(st.just(""), st.sampled_from(ROLES), st.text(max_size=30)),
    st.sampled_from(TEXTS),
)
def test_place_of_is_the_first_place_and_a_named_city_beats_remote(location, title, text):
    """`job.city` is the first place a posting names (HIR-289), and a tracked city in the
    location always wins over remote: "Berlin or remote" is Berlin. Unless the posting never
    names that city and says itself where it is (HIR-650: the aggregator's search town)."""
    places = geo.places_of(location, title, text)
    assert geo.place_of(location, title, text) == (places[0] if places else None)
    assert len(places) == len(set(places))
    if geo.city_of(location) and geo.own_location(geo._cities_in(location), title, text) is None:
        assert geo.REMOTE_EU not in places


GERMAN_TOWNS = ("Leipzig", "Köln", "Stuttgart", "Dresden", "Bonn", "Karlsruhe", "Kiel", "Jena")


@given(
    st.sampled_from(GERMAN_TOWNS),
    st.sampled_from(REMOTE_WORDS + ("Home Office", "homeoffice")),
    st.sampled_from(
        ("{t}, Germany ({r})", "{r} - {t}, Deutschland", "{r} (Germany)", "{t}, DE; {r}, Germany")
    ),
    st.sampled_from(("",) + ROLES),
)
def test_a_remote_posting_in_germany_is_remote_eu_wherever_the_town(town, remote, shape, title):
    """Work-from-home postings at German towns we do not track were dropped (HIR-102): a
    remote job anywhere in Germany is one a Berlin resident can take."""
    assert remote_eu(shape.format(t=town, r=remote), title, "")


countries = st.lists(
    st.sampled_from(NAMED + OTHERS + ("France", "Spain", "Germany", "Poland")),
    min_size=1,
    max_size=4,
    unique=True,
)


@given(countries, st.sampled_from((", ", "; ", " | ", " / ")))
def test_marking_a_posting_remote_never_invents_a_region(names, sep):
    """A board's own remote flag turns the location into "Remote (...)" (HIR-325). That must
    never add a region the posting did not name: "(remote, Germany)" stamped onto foreign
    locations made them EU-remote (HIR-98, HIR-111)."""
    raw = sep.join(names)
    marked = geo.remote_location(raw)
    assert geo.names_eu_region(marked) == geo.names_eu_region(raw)
    if geo.city_of(raw) is None:
        assert remote_eu(marked, "AI Engineer", "") == geo.names_eu_region(raw)


TRACKED = tuple(c for c in geo.CITIES if c in geo.ACTIVE_CITIES)


@given(
    st.lists(st.sampled_from(TRACKED), min_size=1, max_size=4, unique=True),
    st.sampled_from(("; ", " | ", " · ", ", ", " or ", " / ")),
    st.sampled_from(("", " (Hybrid)", ", Germany", " - Office")),
)
def test_a_posting_for_several_cities_counts_in_each(cities, sep, tail):
    """Jobs posted for several cities at once were read with one city or none (HIR-268,
    HIR-289): every tracked city the location names is one of the posting's places."""
    location = sep.join(c + tail for c in cities)
    assert set(geo.places_of(location, "AI Engineer", "")) == set(cities)


US_CITIES = tuple(c for c in TRACKED if geo.REGION_OF[c] == geo.US)
REMOTE_SENTENCES = (
    "This is a remote position.",
    "This fully remote role offers the chance to shape architecture.",
    "In this remote US role, engineers collaborate across functions.",
    "AI Engineer Remote, United States Acme is hiring.",
    "This role has been categorized as a Remote position.",
    "You will build workflows in a Remote full-time role.",  # HIR-1131, job 4464
)


@given(
    st.sampled_from(US_CITIES),
    st.sampled_from(("{c}", "{c}; Remote", "{c}; Remote (US)")),
    st.sampled_from(ROLES),
    st.sampled_from(REMOTE_SENTENCES),
)
@example("New York", "{c}", "AI Engineer", REMOTE_SENTENCES[1])  # HIR-820, job 4029
def test_a_remote_us_job_under_a_search_town_has_no_place(city, shape, title, text):
    """The town in a Vaia link is the search's (HIR-806, HIR-820): a remote job that names
    neither it nor Europe is in no city and is not Remote (EU), whatever its wording."""
    url = f"https://talents.vaia.com/companies/acme/{city.lower().replace(' ', '-')}/ai-engineer-1/"
    assert geo.places_of(shape.format(c=city), title, text, url) == []


@given(st.lists(st.sampled_from(TRACKED), min_size=2, max_size=6, unique=True), st.data())
def test_one_of_several_offices_counts_in_each(cities, data):
    """ "Based in one of several offices including X, Y or Z" offers the hire every one of
    them (HIR-820, job 4207)."""
    text = f"Engineer based in one of several offices including {', '.join(cities[:-1])}, or {cities[-1]}."
    location = data.draw(st.sampled_from(cities))
    assert set(geo.places_of(location, "AI Engineer", text)) == set(cities)


OTHER_TOWNS = ("stuttgart", "leipzig", "koeln", "duesseldorf", "dresden", "hannover", "bonn")


@given(
    st.sampled_from(tuple(c for c in TRACKED if geo.REGION_OF[c] == geo.EUROPE)),
    st.sampled_from(("{c}", "{c}; Remote", "Remote", "Remote (Germany)")),
    st.sampled_from(OTHER_TOWNS),
    st.sampled_from(("com", "nl", "co.uk")),
)
@example("Berlin", "{c}", "stuttgart", "com")  # HIR-939, job 4334
def test_an_arbeitnow_link_to_another_town_outranks_the_boards_place(city, shape, town, host):
    """A posting that names no tracked city and says nothing about remote work is in the town
    its Arbeitnow link ends in (HIR-939), whatever location a board gave it."""
    url = f"https://www.arbeitnow.{host}/jobs/companies/acme/ai-engineer-{town}-135958"
    assert geo.places_of(shape.format(c=city), "AI Engineer", "Python and SQL.", url) == []


@given(
    city=st.sampled_from(sorted(geo.CITIES)),
    subject=st.sampled_from(("The role is", "This position will be", "Location: {} or")),
    remote=st.sampled_from(
        ("fully remote within", "100% remote across", "remote in any location of choice in")
    ),
    region=st.sampled_from(("Europe", "the EU", "the European Union", "the European time zone")),
    company=st.sampled_from(("We are a company", "Our team is", "Our customers are")),
)
def test_a_role_remote_across_europe_adds_remote_eu_beside_its_city(
    city, subject, remote, region, company
):
    """HIR-1000: the same words about the role add Remote (EU) to a job filed under a city; about
    the company, its team or its customers they add nothing."""
    role, other = f"{subject.format(city)} {remote} {region}.", f"{company} {remote} {region}."
    assert geo.places_of(city, "AI Engineer", role) == [city, geo.REMOTE_EU]
    assert geo.places_of(city, "AI Engineer", other) == [city]


US_STATE_CODE = {
    "San Francisco": "CA",
    "San Jose": "CA",
    "Los Angeles": "CA",
    "New York": "NY",
    "Austin": "TX",
    "Boston": "MA",
    "Seattle": "WA",
    "Chicago": "IL",
}


@given(
    st.lists(st.sampled_from(sorted(US_STATE_CODE)), min_size=2, max_size=6, unique=True),
    st.sampled_from(
        (
            "USA, {s}, {c} - 158,100.00 - 213,800.00 USD annually",
            "USA, {s}, {c} - 158,100.00 USD annually",
            "{c}, {s}, USA - 129,000.00 USD Annually",
        )
    ),
    st.data(),
)
def test_a_pay_line_per_city_counts_in_each(cities, shape, data):
    """Amazon states pay for every city the hire may work in, the country first or last
    (HIR-769, HIR-1131)."""
    text = "\n\n".join(shape.format(c=c, s=US_STATE_CODE[c]) for c in cities)
    location = data.draw(st.sampled_from(cities))
    assert set(geo.places_of(location, "AI Engineer", text)) == set(cities)


@given(
    st.lists(st.sampled_from(geo.GERMAN_CITIES), min_size=1, max_size=4, unique=True),
    st.sampled_from(("ab sofort an", "ab sofortan")),
    st.sampled_from(("", "deutschen ")),
    st.data(),
)
def test_one_of_our_german_sites_counts_in_each(cities, start, adjective, data):
    """HIR-1131, job 2789: "an einem unserer deutschen Standorte in X, Y oder Z"."""
    text = f"Wir suchen Dich {start} einem unserer {adjective}Standorte in Essen, "
    text += f"{', '.join(cities)} oder Leipzig!"
    location = data.draw(st.sampled_from(cities))
    assert set(geo.places_of(location, "AI Engineer", text)) == set(cities)


@given(
    st.sampled_from(US_CITIES),
    st.lists(
        st.sampled_from(
            ("Carlsbad, California", "Lafayette, Indiana", "Boulder, Colorado", "Northern Virginia")
        ),
        min_size=1,
        max_size=4,
        unique=True,
    ),
)
def test_a_role_available_only_in_other_us_towns_leaves_the_boards_city(city, towns):
    """HIR-1131, job 4499: the towns the posting lists outrank the board's city."""
    text = f"The onsite role is available in {'; or '.join(towns)}."
    assert geo.places_of(city, "AI Engineer", text) == []


# --- HIR-892: the Germany-only check, for every form of the two wordings three reviews found ---

from itertools import product  # noqa: E402

from tests import test_places_hir498 as h498  # noqa: E402

GERMANY_ONLY_SENTENCES = (
    # the texts of the jobs behind HIR-498, whole
    h498.FINDR_4162,
    h498.PROJEKT3T_2806,
    h498.SPORT_ALLIANCE_2202,
    h498.GRAFANA_3036,
    h498.SYNERA_1910,
    h498.ANACISION_951,
    h498.MAIA_367,
    h498.SODA_2241,
    h498.DEEPREC_2628,
    h498.ALIGNERR_1101,
    # their Germany sentence alone, so the requirement lands right after it
    "working fully remotely from anywhere in Germany",
    "100 % remote innerhalb von Deutschland möglich",
    "This is a remote opportunity and we would be interested in applicants from Germany",
    "you decide when & where to work (as long as you have a residency in Germany)",
    "Innerhalb Deutschlands kannst du überall wohnen",
    "Location: Remote (Germany-based)",
    "Remote within Germany",
    # the third review's German sentences
    "Homeoffice ist in unserem Unternehmen deutschlandweit möglich.",
    "Remote-Arbeit ist in unserer Firma bundesweit möglich.",
)


COMPANY_NOUNS = (
    "company",
    "startup",
    "scale-up",
    "start up",
    "scale up",
    "employer",
    "consultancy",
    "agency",
    "firm",
    "business",
)


# Small enough to try every combination, so these do not sample.
def test_a_requirement_after_a_separator_never_undoes_a_germany_only_sentence():
    """A bar, a bullet or a line break ends the Germany sentence: what follows is a new
    statement, never the next country of a list."""
    requirements = ("EU work permit required", "EU citizens only", "Fluent German required")
    for sentence, sep, req in product(GERMANY_ONLY_SENTENCES, (" | ", " • ", "\n"), requirements):
        assert geo.germany_only_remote("AI Engineer", sentence + sep + req), (sentence, sep, req)


def test_a_company_founded_or_based_in_germany_is_never_germany_only():
    for noun, verb in product(COMPANY_NOUNS, ("founded", "headquartered", "based", "registered")):
        text = f"Fully remote. We are a remote-first {noun} {verb} in Germany."
        assert not geo.germany_only_remote("AI Engineer", text), text
        assert geo.places_of("Remote", "AI Engineer", text) == [geo.REMOTE_EU], text


def test_a_german_company_word_never_hides_a_germany_wide_rule():
    for work, company, where in product(
        ("Homeoffice", "Remote-Arbeit", "Mobiles Arbeiten"),
        ("in unserem Unternehmen", "in unserer Firma"),
        ("deutschlandweit möglich", "bundesweit möglich", "innerhalb Deutschlands möglich"),
    ):
        text = f"{work} ist {company} {where}."
        assert geo.germany_only_remote("AI Engineer", text), text


# --- HIR-1260 Layer 2: prose preservation, non-EU-only limits, and ReDoS latency guard ------

import time  # noqa: E402

BENIGN_PROSE_TAILS = (
    "Please contact us only via our careers portal.",
    "Join us to build next-generation AI tools.",
    "Reach out to us if you have questions about the process.",
    "We operate across European hubs (e.g. Berlin, Amsterdam, Munich).",
    "We host quarterly offsites in major hubs, e.g. Berlin or Paris.",
    "Contact us for reasonable accommodations during interviews.",
)

NON_EU_ONLY_CLAUSES = (
    "Candidates must be based in the UK.",
    "This role is US-only.",
    "Applicants must reside in the United States.",
    "Remote (UK only).",
    "Must be located in Canada to apply.",
    "Remote (US only).",
)


@given(
    st.sampled_from(ROLES),
    st.lists(st.sampled_from(BENIGN_PROSE_TAILS), min_size=1, max_size=3),
)
def test_hir1260_benign_english_prose_never_strips_remote_eu(role, tails):
    """Appending lowercase 'contact us only' or 'e.g. Berlin' prose to a Europe-remote
    Berlin posting never strips Remote (EU)."""
    text = "Fully remote across Europe (EU timezone). Our HQ is in Berlin.\n" + "\n".join(tails)
    places = geo.places_of("Remote (EU)", role, text)
    assert geo.REMOTE_EU in places, (role, text, places)


@given(
    st.sampled_from(ROLES),
    st.sampled_from(NON_EU_ONLY_CLAUSES),
    st.sampled_from(("Remote", "Anywhere", "")),
)
def test_hir1260_explicit_non_eu_only_residence_limits_never_yield_remote_eu(
    role, clause, location
):
    """Explicit non-EU-only residence limits without an EU alternative never yield Remote (EU)."""
    text = f"Fully remote engineering role. {clause}"
    assert geo.REMOTE_EU not in geo.places_of(location, role, text), (location, role, text)


@pytest.mark.parametrize(
    "payload",
    [
        "remote " * 200,
        "not " * 200,
        "U.S. " * 200,
        "only " * 200,
        "Remote (US, " * 100 + ")",
        "Berlin, " * 200,
    ],
)
def test_hir1260_redos_latency_guard_places_of_under_50ms(payload):
    """Pathological repeated strings complete geo.places_of in < 50ms (no catastrophic backtracking)."""
    t0 = time.perf_counter()
    geo.places_of(payload, payload, payload)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 50.0, f"geo.places_of took {elapsed_ms:.1f}ms on pathological input"
