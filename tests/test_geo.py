"""EU-remote recognition (DECISIONS 2026-10-26). Location strings are the shapes the feeds
and careers pages send; the Kake case is the posting /check-url rejected on 2026-10-26."""

import pytest

from app.check import posting_from_html
from app import geo
from app.geo import REMOTE_EU, active_place, is_remote_eu, place_of


@pytest.mark.parametrize("loc", [
    "Remote",
    "Remote (Germany)",
    "Remote - Europe",
    "Remote (EU)",
    "Remote, EMEA",
    "Europe (Remote)",
    "Fully remote / Anywhere",
    "Worldwide",
    "Leipzig, Germany (remote)",          # JOIN; a German city we do not track
    "Stuttgart (remote, Germany)",        # arbeitnow, remote: true; a city we do not track
    "Remote (CET ± 2 hours)",
    "Remote - US; Remote - Germany",      # Greenhouse multi-location
    "Remote (US or Europe)",
    "Deutschlandweit / Homeoffice",
])
def test_eu_remote_locations_count(loc):
    assert place_of(loc) == REMOTE_EU and active_place(loc) == REMOTE_EU


@pytest.mark.parametrize("loc", [
    "Remote - US",
    "Remote (United States)",
    "Remote, Spain",                      # one other country: residence/entity there
    "Remote - UK",
    "Remote (LATAM)",
    "Leipzig, Germany",                   # not remote, and a city we do not track
    "Hybrid",
    None,
    "",
])
def test_other_locations_do_not(loc):
    assert place_of(loc) is None and active_place(loc) is None


def test_a_city_wins_over_remote():
    assert place_of("Berlin or Remote (EU)") == "Berlin"
    assert active_place("San Francisco, CA (Remote)") == "San Francisco"   # active since HIR-12
    # Tracking a city moves its remote postings out of Remote (EU) and into the city, the
    # same way Berlin's always have been (HIR-165 launched these three).
    assert active_place("Hamburg, Germany (remote)") == "Hamburg"
    assert active_place("Munich (remote, Germany)") == "Munich"
    assert active_place("München, Germany") == "Munich"


@pytest.mark.parametrize("loc", [
    "New York, NY",
    "New York City",
    "NYC",
    "Manhattan, New York",
    "Brooklyn, NY",
    "New York, NY (Hybrid)",
    "Remote - New York",                  # a city match wins over remote
])
def test_new_york_is_recognized_and_collected(loc):
    """New York became active with HIR-132."""
    assert place_of(loc) == "New York" and active_place(loc) == "New York"


@pytest.mark.parametrize("loc", [
    "Rochester, NY",        # bare "NY" is not an alias: this is the state, not the city
    "Albany, NY",
    "Newark, NJ",
])
def test_new_york_state_outside_the_city_is_not_new_york(loc):
    assert place_of(loc) is None and active_place(loc) is None


def test_new_york_is_active_but_the_gate_still_drops_it_when_inactive(monkeypatch):
    """The tracked-vs-active gate applies to New York like any other city."""
    assert "New York" in geo.ACTIVE_CITIES
    monkeypatch.setattr(geo, "ACTIVE_CITIES", ("Berlin", REMOTE_EU))
    assert place_of("New York, NY") == "New York"    # still tracked
    assert active_place("New York, NY") is None      # but not collected


def test_san_francisco_is_active_but_the_gate_still_drops_an_inactive_city(monkeypatch):
    """The tracked-vs-active gate is unchanged; only SF's side of it moved."""
    assert "San Francisco" in geo.ACTIVE_CITIES
    monkeypatch.setattr(geo, "ACTIVE_CITIES", ("Berlin", REMOTE_EU))
    assert place_of("San Francisco, CA") == "San Francisco"   # still tracked
    assert active_place("San Francisco, CA") is None          # but not collected


def test_no_region_remote_is_dropped_when_the_description_restricts_it():
    assert not is_remote_eu("Remote", text="You must be located in the United States.")
    assert not is_remote_eu("Remote", text="Candidates must be authorized to work in the US.")
    assert not is_remote_eu("Remote", text="This role is US-only.")
    # Time-zone overlap is not a residence rule, and an EU region named in the location wins.
    assert is_remote_eu("Remote", text="US Timezone Overlap: 5h–6h daily PST")
    assert is_remote_eu("Remote (Europe)", text="US citizens and EU residents welcome")


# --- HIR-109: the declarative residence sentence counts too ----------------------

# The tails of the two real Clera postings, which share one LOCATION template and differ
# only in the region named. One must drop out, the other must stay in.
CLERA_US_TAIL = ("COMPENSATION & BENEFITS\n\nAnnual base salary is $180,000 to $260,000 USD, "
                 "depending on skills, experience,\nand role scope. Visa sponsorship is not "
                 "available.\n\nLOCATION\n\nRemote within the United States.")
CLERA_EU_TAIL = ("COMPENSATION & BENEFITS\n\nSalary range: €75,000 to €100,000 annually."
                 "\n\nLOCATION\n\nFully remote within the EU.")


def test_declarative_us_location_sentence_drops_a_no_region_remote_posting():
    assert not is_remote_eu("remote", text=CLERA_US_TAIL)
    assert is_remote_eu("remote", text=CLERA_EU_TAIL)


@pytest.mark.parametrize("sentence", [
    "Remote within the United States.",
    "Fully remote within the US.",
    "Remote in the United States",
    "Remote from the US.",
    "Remote within Canada.",
    "Remote within India.",
    "LOCATION\n\nBased in the United States.",
    "This role is based in the United States.",
    "Candidates are located in the UK.",
    "You must be located in the U.S.",          # the abbreviation, now reachable
])
def test_declarative_and_imperative_residence_sentences_both_restrict(sentence):
    assert not is_remote_eu("remote", text=sentence)


@pytest.mark.parametrize("sentence", [
    # The documented accepted risk: no residence sentence at all still gets in.
    "We are a fully remote team building agents. Python and RAG required.",
    # An EU region in the same template is not on the non-EU country list.
    "Fully remote within the EU.",
    "Remote within Europe.",
    # Explicitly rejected as residence evidence (HIR-109): each has a counter-example.
    "Annual base salary is $180,000 to $260,000 USD, depending on skills.",
    "Visa sponsorship is not available.",
    "We are a US-based company with a distributed team.",
    "Clera is a company based in the United States, with a remote team across the EU.",
    # Anchored on a named country, so no country means no restriction.
    "Remote within your timezone.",
    "Remote within the CET timezone.",
    # A country named for some other reason than where you live.
    "You will support customers in the United States.",
    "We serve clients in India and the UK.",
])
def test_phrases_that_do_not_restrict_where_you_live(sentence):
    assert is_remote_eu("remote", text=sentence)


def test_empty_location_falls_back_to_title_then_strong_description_phrases():
    assert place_of(None, title="Senior AI/LLM Engineer (Python) - Remote") == REMOTE_EU
    assert place_of(None, title="AI Engineer (Remote, US)") is None
    assert place_of(None, title="AI Engineer", text="We are a remote-first company.") == REMOTE_EU
    # Plain "remote" in a description is not enough: hybrid postings mention remote days.
    assert place_of(None, title="AI Engineer", text="Two remote days a week.") is None
    # A location that is present is not overridden by the description.
    assert place_of("Leipzig, Germany", text="We are a fully remote team.") is None


# Synthetic page built from the text of https://kake.co/jobs/senior-ai-llm-engineer-python-56a4536c4a20
# (no JSON-LD on that page, so --location is empty and the page text is all there is).
KAKE_PAGE = """<html><head><title>Senior AI/LLM Engineer (Python) | Kake</title></head><body>
<h1>Senior AI/LLM Engineer (Python) - Remote</h1>
<p>Kake is a remote-first company and a people-first global community of senior engineers.</p>
<ul><li>Strong Python and FastAPI</li><li>RAG, embeddings, vector databases</li>
<li>US Timezone Overlap: 5h–6h daily PST</li></ul>
<p>Fully Remote: Simply put, we trust you.</p></body></html>"""


def test_kake_page_without_json_ld_is_eu_remote():
    p, how = posting_from_html("https://kake.co/jobs/x", KAKE_PAGE, company="Kake")
    assert how == "page-text" and p.location_raw is None
    assert active_place(p.location_raw, p.title, p.description_text) == REMOTE_EU


def _ld(job: dict) -> str:
    import json
    return f'<html><script type="application/ld+json">{json.dumps(job)}</script></html>'


def test_json_ld_telecommute_becomes_a_remote_location():
    base = {"@type": "JobPosting", "title": "AI Engineer", "description": "<p>Python</p>"}
    p, _ = posting_from_html("u", _ld({**base, "jobLocationType": "TELECOMMUTE",
                                       "applicantLocationRequirements": [{"@type": "Country", "name": "Germany"},
                                                                         {"@type": "Country", "name": "France"}]}))
    assert p.location_raw == "Remote (Germany, France)" and place_of(p.location_raw) == REMOTE_EU
    p, _ = posting_from_html("u", _ld({**base, "jobLocationType": "TELECOMMUTE",
                                       "applicantLocationRequirements": {"@type": "Country", "name": "USA"}}))
    assert p.location_raw == "Remote (USA)" and place_of(p.location_raw) is None


# --- every place a posting names (HIR-289) ------------------------------------------

@pytest.mark.parametrize("loc, places", [
    # jupus, 2026-11-13: one posting for four of our cities.
    ("Cologne; Berlin; Frankfurt; Munich; Hamburg", ["Berlin", "Hamburg", "Frankfurt", "Munich"]),
    # perplexity: San Francisco and New York in one posting.
    ("San Francisco; New York City", ["San Francisco", "New York"]),
    ("Belgrade; London; Berlin", ["Berlin", "London"]),
    ("Berlin or remote", ["Berlin"]),          # a city match still wins over remote
    ("Remote (EMEA)", [REMOTE_EU]),
    ("Paris, France", []),
    (None, []),
])
def test_places_of_names_every_tracked_city(loc, places):
    assert geo.places_of(loc) == places
    assert place_of(loc) == (places[0] if places else None)


@pytest.mark.parametrize("location", ["Austin, TX", "Austin, Texas, United States", "Hybrid - Austin"])
def test_austin_is_collected_hir_252(location):
    """Austin launched on 2026-11-19 (HIR-252): its postings are kept."""
    assert active_place(location) == "Austin"


def test_every_hir_252_city_has_a_start_date():
    for city in ("Austin", "Boston", "London", "Amsterdam"):
        assert city in geo.ACTIVE_CITIES and city in geo.COLLECTING_SINCE


@pytest.mark.parametrize("location", ["Boston, MA", "Cambridge, MA", "Cambridge, Massachusetts, United States"])
def test_boston_is_collected_hir_252(location):
    """Boston launched on 2026-11-19 (HIR-252); Cambridge, MA is part of its job market."""
    assert active_place(location) == "Boston"


def test_cambridge_in_england_is_not_boston():
    assert place_of("Cambridge, UK") is None
    assert place_of("Cambridge, England") is None


@pytest.mark.parametrize("location", ["London, UK", "London, England, United Kingdom", "London Office",
                                      "London, on-site", "Hybrid (London)"])
def test_london_is_collected_hir_252(location):
    """London launched on 2026-11-19 (HIR-252)."""
    assert active_place(location) == "London"


@pytest.mark.parametrize("location", ["London, Ontario", "London, ON", "London, ON, Canada", "London, Canada",
                                      "New London, CT"])
def test_places_named_london_that_are_not_london(location):
    assert place_of(location) is None


@pytest.mark.parametrize("location", ["Amsterdam, Netherlands", "Amsterdam, Noord-Holland", "Amsterdam-Zuidoost",
                                      "Amsterdam, Noord-Holland, Nederland"])
def test_amsterdam_is_collected_hir_252(location):
    """Amsterdam launched on 2026-11-19 (HIR-252), Dutch spellings of its address included."""
    assert active_place(location) == "Amsterdam"


# --- Seattle, Los Angeles, Chicago and San Jose (HIR-302) ------------------------------

def test_every_hir_302_city_has_a_start_date():
    for city in ("Seattle", "Los Angeles", "Chicago", "San Jose"):
        assert city in geo.ACTIVE_CITIES and city in geo.COLLECTING_SINCE


@pytest.mark.parametrize("location, city", [
    ("Seattle, WA", "Seattle"), ("Bellevue, WA", "Seattle"), ("Redmond, Washington, United States", "Seattle"),
    ("Los Angeles, CA", "Los Angeles"), ("LA, CA", "Los Angeles"), ("Santa Monica, California", "Los Angeles"),
    ("Chicago, IL", "Chicago"), ("Chicago, Illinois, United States", "Chicago"),
    ("San Jose, CA", "San Jose"), ("Santa Clara, CA", "San Jose"), ("Sunnyvale, CA", "San Jose"),
    ("Mountain View, California", "San Jose"), ("Palo Alto", "San Jose"), ("Cupertino, CA", "San Jose"),
])
def test_hir_302_cities_are_collected(location, city):
    assert active_place(location) == city


@pytest.mark.parametrize("location", [
    "Bellevue, NE", "Redmond, OR",                    # same names, other states
    "LA", "Remote - LA", "New Orleans, LA",            # a bare LA is never Los Angeles
    "Los Angeles, Chile",
    "San Jose, Costa Rica", "San José, CR", "San Jose, Philippines", "San Jose del Monte, Bulacan",
    "Santa Clara, Cuba",
])
def test_places_named_like_hir_302_cities_that_are_not_them(location):
    assert place_of(location) is None


@pytest.mark.parametrize("location, places", [
    ("San Jose, CA (Bay Area)", ["San Jose"]),                 # the ticket's case
    ("San Jose, CA (San Francisco Bay Area)", ["San Jose"]),
    ("Sunnyvale, CA - SF Bay Area", ["San Jose"]),
    ("San Francisco Bay Area", ["San Francisco"]),             # Bay Area alone stays SF
    ("Bay Area", ["San Francisco"]),
    ("San Francisco, CA; Sunnyvale, CA", ["San Francisco", "San Jose"]),  # names both cities
    ("Mountain View, CA; San Francisco Bay Area; San Francisco, CA", ["San Francisco", "San Jose"]),
])
def test_san_jose_vs_san_francisco(location, places):
    assert geo.places_of(location) == places
    assert geo.city_of(location) == places[0]


# --- HIR-455: a title that ties a remote job to a non-EU country outranks the location ---

# Job 1826, as the German search of the web-wide job search most likely returned it:
# JobLeads' German site files the posting under a German town and flags it remote, and
# the adapter writes that as "Geldern; Remote (Germany)".
FULLSTACK_TITLE = "Senior Forward Deployed AI Engineer - LLMs & RAG - Remote - USA"


def test_job_1826_is_not_remote_eu_and_is_not_collected():
    from app import ingest
    from app.sources import jsearch
    item = {"job_id": "abc", "job_title": FULLSTACK_TITLE, "employer_name": "FullStack",
            "job_description": "Build LLM and RAG systems with our US clients.",
            "job_city": "Geldern", "job_location": "Geldern, Germany", "job_country": "DE",
            "job_is_remote": True}
    posting = jsearch.parse({"data": [item]}, country="de")[0]
    assert posting.location_raw == "Geldern; Remote (Germany)"
    # The location alone still reads as remote from Germany: that is where the tag came from.
    assert place_of(posting.location_raw) == REMOTE_EU
    assert geo.places_of(posting.location_raw, posting.title, posting.description_text) == []
    assert ingest.screen(posting) == ingest.SKIPPED_CITY
    # A real Remote (EU) posting from the same search keeps its tag and is collected.
    real = jsearch.parse({"data": [{**item, "job_title": "Senior AI Engineer (m/f/d) - Remote",
                                    "employer_name": "Acme"}]}, country="de")[0]
    assert geo.places_of(real.location_raw, real.title, real.description_text) == [REMOTE_EU]
    assert ingest.screen(real) is None


@pytest.mark.parametrize("title", [
    FULLSTACK_TITLE,
    "AI Engineer (US only)",
    "AI Engineer - USA only",
    "ML Engineer - Remote, Canada",
    "Machine Learning Engineer (UK only)",
    "Remote AI Engineer - U.S.",
    "AI Engineer, Remote (United States)",
    "LLM Engineer - Remote - India",
    # HIR-510: any country or region outside the EU, not only the six above
    "AI Engineer - Remote - Australia",
    "AI Engineer (Brazil only)",
    "ML Engineer - Remote, Singapore",
    "AI Engineer (Switzerland only)",
    "Data Scientist | Remote | Norway",
    "LLM Engineer - Remote (New Zealand)",
    "AI Engineer - Remote - APAC",
    "AI Engineer, Remote - Türkiye",
])
def test_a_title_restricted_to_a_non_eu_country_is_never_remote_eu(title):
    for location in ("Geldern; Remote (Germany)", "Remote (Germany)", "Remote", "Remote - Europe", None):
        assert not is_remote_eu(location, title, "jd") and place_of(location, title, "jd") is None


@pytest.mark.parametrize("title", [
    "AI Engineer",
    "Senior AI Engineer (m/f/d) - Remote",
    "AI Engineer - Remote (US or Europe)",        # names an EU-wide region too
    "AI Engineer (Remote, Germany) - UK market",
    "AI Engineer, US Market",                     # customers, not where you may live
    "Join us as AI Engineer - Remote",            # "us" is not the US
    "AI Engineer - Remote - Indiana Jones Team",  # "India" only as a whole word
    "AI Engineer - Remote (Europe or Switzerland)",  # HIR-510: names Europe too
    "AI Engineer - Remote - Chad's Team",         # a first name, not the country
    "AI Engineer - Remote, nz-based team",        # short forms in capitals only
])
def test_other_titles_leave_the_location_rule_alone(title):
    assert place_of("Remote (Germany)", title, "jd") == REMOTE_EU


def test_a_city_still_wins_over_a_restricted_title():
    assert place_of("New York; Remote (US)", FULLSTACK_TITLE) == "New York"
