"""EU-remote recognition (DECISIONS 2026-10-26). Location strings are the shapes the feeds
and careers pages send; the Kake case is the posting /check-url rejected on 2026-10-26."""

import pytest

from app.check import posting_from_html
from app import geo
from app.geo import REMOTE_EU, active_place, is_remote_eu, place_of


@pytest.mark.parametrize(
    "loc",
    [
        "Remote",
        "Remote (Germany)",
        "Remote - Europe",
        "Remote (EU)",
        "Remote, EMEA",
        "Europe (Remote)",
        "Fully remote / Anywhere",
        "Worldwide",
        "Leipzig, Germany (remote)",  # JOIN; a German city we do not track
        "Stuttgart (remote, Germany)",  # arbeitnow, remote: true; a city we do not track
        "Remote (CET ± 2 hours)",
        "Remote - US; Remote - Germany",  # Greenhouse multi-location
        "Remote (US or Europe)",
        "Deutschlandweit / Homeoffice",
    ],
)
def test_eu_remote_locations_count(loc):
    assert place_of(loc) == REMOTE_EU and active_place(loc) == REMOTE_EU


@pytest.mark.parametrize(
    "loc",
    [
        "Remote - US",
        "Remote (United States)",
        "Remote, Spain",  # one other country: residence/entity there
        "Remote - UK",
        "Remote (LATAM)",
        "Leipzig, Germany",  # not remote, and a city we do not track
        "Hybrid",
        None,
        "",
    ],
)
def test_other_locations_do_not(loc):
    assert place_of(loc) is None and active_place(loc) is None


def test_a_city_wins_over_remote():
    assert place_of("Berlin or Remote (EU)") == "Berlin"
    assert active_place("San Francisco, CA (Remote)") == "San Francisco"  # active since HIR-12
    # Tracking a city moves its remote postings out of Remote (EU) and into the city, the
    # same way Berlin's always have been (HIR-165 launched these three).
    assert active_place("Hamburg, Germany (remote)") == "Hamburg"
    assert active_place("Munich (remote, Germany)") == "Munich"
    assert active_place("München, Germany") == "Munich"


@pytest.mark.parametrize(
    "loc",
    [
        "New York, NY",
        "New York City",
        "NYC",
        "Manhattan, New York",
        "Brooklyn, NY",
        "New York, NY (Hybrid)",
        "Remote - New York",  # a city match wins over remote
    ],
)
def test_new_york_is_recognized_and_collected(loc):
    """New York became active with HIR-132."""
    assert place_of(loc) == "New York" and active_place(loc) == "New York"


@pytest.mark.parametrize(
    "loc",
    [
        "Rochester, NY",  # bare "NY" is not an alias: this is the state, not the city
        "Albany, NY",
        "Newark, NJ",
    ],
)
def test_new_york_state_outside_the_city_is_not_new_york(loc):
    assert place_of(loc) is None and active_place(loc) is None


def test_new_york_is_active_but_the_gate_still_drops_it_when_inactive(monkeypatch):
    """The tracked-vs-active gate applies to New York like any other city."""
    assert "New York" in geo.ACTIVE_CITIES
    monkeypatch.setattr(geo, "ACTIVE_CITIES", ("Berlin", REMOTE_EU))
    assert place_of("New York, NY") == "New York"  # still tracked
    assert active_place("New York, NY") is None  # but not collected


def test_san_francisco_is_active_but_the_gate_still_drops_an_inactive_city(monkeypatch):
    """The tracked-vs-active gate is unchanged; only SF's side of it moved."""
    assert "San Francisco" in geo.ACTIVE_CITIES
    monkeypatch.setattr(geo, "ACTIVE_CITIES", ("Berlin", REMOTE_EU))
    assert place_of("San Francisco, CA") == "San Francisco"  # still tracked
    assert active_place("San Francisco, CA") is None  # but not collected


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
CLERA_US_TAIL = (
    "COMPENSATION & BENEFITS\n\nAnnual base salary is $180,000 to $260,000 USD, "
    "depending on skills, experience,\nand role scope. Visa sponsorship is not "
    "available.\n\nLOCATION\n\nRemote within the United States."
)
CLERA_EU_TAIL = (
    "COMPENSATION & BENEFITS\n\nSalary range: €75,000 to €100,000 annually."
    "\n\nLOCATION\n\nFully remote within the EU."
)


def test_declarative_us_location_sentence_drops_a_no_region_remote_posting():
    assert not is_remote_eu("remote", text=CLERA_US_TAIL)
    assert is_remote_eu("remote", text=CLERA_EU_TAIL)


@pytest.mark.parametrize(
    "sentence",
    [
        "Remote within the United States.",
        "Fully remote within the US.",
        "Remote in the United States",
        "Remote from the US.",
        "Remote within Canada.",
        "Remote within India.",
        "LOCATION\n\nBased in the United States.",
        "This role is based in the United States.",
        "Candidates are located in the UK.",
        "You must be located in the U.S.",  # the abbreviation, now reachable
    ],
)
def test_declarative_and_imperative_residence_sentences_both_restrict(sentence):
    assert not is_remote_eu("remote", text=sentence)


@pytest.mark.parametrize(
    "sentence",
    [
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
    ],
)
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
    p, _ = posting_from_html(
        "u",
        _ld(
            {
                **base,
                "jobLocationType": "TELECOMMUTE",
                "applicantLocationRequirements": [
                    {"@type": "Country", "name": "Germany"},
                    {"@type": "Country", "name": "France"},
                ],
            }
        ),
    )
    assert p.location_raw == "Remote (Germany, France)" and place_of(p.location_raw) == REMOTE_EU
    p, _ = posting_from_html(
        "u",
        _ld(
            {
                **base,
                "jobLocationType": "TELECOMMUTE",
                "applicantLocationRequirements": {"@type": "Country", "name": "USA"},
            }
        ),
    )
    assert p.location_raw == "Remote (USA)" and place_of(p.location_raw) is None


# --- every place a posting names (HIR-289) ------------------------------------------


@pytest.mark.parametrize(
    "loc, places",
    [
        # jupus, 2026-11-13: one posting for four of our cities.
        (
            "Cologne; Berlin; Frankfurt; Munich; Hamburg",
            ["Berlin", "Hamburg", "Frankfurt", "Munich"],
        ),
        # perplexity: San Francisco and New York in one posting.
        ("San Francisco; New York City", ["San Francisco", "New York"]),
        ("Belgrade; London; Berlin", ["Berlin", "London"]),
        ("Berlin or remote", ["Berlin"]),  # a city match still wins over remote
        ("Remote (EMEA)", [REMOTE_EU]),
        ("Paris, France", []),
        (None, []),
    ],
)
def test_places_of_names_every_tracked_city(loc, places):
    assert geo.places_of(loc) == places
    assert place_of(loc) == (places[0] if places else None)


@pytest.mark.parametrize(
    "location", ["Austin, TX", "Austin, Texas, United States", "Hybrid - Austin"]
)
def test_austin_is_collected_hir_252(location):
    """Austin launched on 2026-11-19 (HIR-252): its postings are kept."""
    assert active_place(location) == "Austin"


def test_every_hir_252_city_has_a_start_date():
    for city in ("Austin", "Boston", "London", "Amsterdam"):
        assert city in geo.ACTIVE_CITIES and city in geo.COLLECTING_SINCE


@pytest.mark.parametrize(
    "location", ["Boston, MA", "Cambridge, MA", "Cambridge, Massachusetts, United States"]
)
def test_boston_is_collected_hir_252(location):
    """Boston launched on 2026-11-19 (HIR-252); Cambridge, MA is part of its job market."""
    assert active_place(location) == "Boston"


def test_cambridge_in_england_is_not_boston():
    assert place_of("Cambridge, UK") is None
    assert place_of("Cambridge, England") is None


@pytest.mark.parametrize(
    "location",
    [
        "London, UK",
        "London, England, United Kingdom",
        "London Office",
        "London, on-site",
        "Hybrid (London)",
    ],
)
def test_london_is_collected_hir_252(location):
    """London launched on 2026-11-19 (HIR-252)."""
    assert active_place(location) == "London"


@pytest.mark.parametrize(
    "location",
    ["London, Ontario", "London, ON", "London, ON, Canada", "London, Canada", "New London, CT"],
)
def test_places_named_london_that_are_not_london(location):
    assert place_of(location) is None


@pytest.mark.parametrize(
    "location",
    [
        "Amsterdam, Netherlands",
        "Amsterdam, Noord-Holland",
        "Amsterdam-Zuidoost",
        "Amsterdam, Noord-Holland, Nederland",
    ],
)
def test_amsterdam_is_collected_hir_252(location):
    """Amsterdam launched on 2026-11-19 (HIR-252), Dutch spellings of its address included."""
    assert active_place(location) == "Amsterdam"


# --- Seattle, Los Angeles, Chicago and San Jose (HIR-302) ------------------------------


def test_every_hir_302_city_has_a_start_date():
    for city in ("Seattle", "Los Angeles", "Chicago", "San Jose"):
        assert city in geo.ACTIVE_CITIES and city in geo.COLLECTING_SINCE


@pytest.mark.parametrize(
    "location, city",
    [
        ("Seattle, WA", "Seattle"),
        ("Bellevue, WA", "Seattle"),
        ("Redmond, Washington, United States", "Seattle"),
        ("Los Angeles, CA", "Los Angeles"),
        ("LA, CA", "Los Angeles"),
        ("Santa Monica, California", "Los Angeles"),
        ("Chicago, IL", "Chicago"),
        ("Chicago, Illinois, United States", "Chicago"),
        ("San Jose, CA", "San Jose"),
        ("Santa Clara, CA", "San Jose"),
        ("Sunnyvale, CA", "San Jose"),
        ("Mountain View, California", "San Jose"),
        ("Palo Alto", "San Jose"),
        ("Cupertino, CA", "San Jose"),
    ],
)
def test_hir_302_cities_are_collected(location, city):
    assert active_place(location) == city


@pytest.mark.parametrize(
    "location",
    [
        "Bellevue, NE",
        "Redmond, OR",  # same names, other states
        "LA",
        "Remote - LA",
        "New Orleans, LA",  # a bare LA is never Los Angeles
        "Los Angeles, Chile",
        "San Jose, Costa Rica",
        "San José, CR",
        "San Jose, Philippines",
        "San Jose del Monte, Bulacan",
        "Santa Clara, Cuba",
    ],
)
def test_places_named_like_hir_302_cities_that_are_not_them(location):
    assert place_of(location) is None


@pytest.mark.parametrize(
    "location, places",
    [
        ("San Jose, CA (Bay Area)", ["San Jose"]),  # the ticket's case
        ("San Jose, CA (San Francisco Bay Area)", ["San Jose"]),
        ("Sunnyvale, CA - SF Bay Area", ["San Jose"]),
        ("San Francisco Bay Area", ["San Francisco"]),  # Bay Area alone stays SF
        ("Bay Area", ["San Francisco"]),
        ("San Francisco, CA; Sunnyvale, CA", ["San Francisco", "San Jose"]),  # names both cities
        (
            "Mountain View, CA; San Francisco Bay Area; San Francisco, CA",
            ["San Francisco", "San Jose"],
        ),
    ],
)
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

    item = {
        "job_id": "abc",
        "job_title": FULLSTACK_TITLE,
        "employer_name": "FullStack",
        "job_description": "Build LLM and RAG systems with our US clients.",
        "job_city": "Geldern",
        "job_location": "Geldern, Germany",
        "job_country": "DE",
        "job_is_remote": True,
    }
    posting = jsearch.parse({"data": [item]}, country="de")[0]
    assert posting.location_raw == "Geldern; Remote (Germany)"
    # The location alone still reads as remote from Germany: that is where the tag came from.
    assert place_of(posting.location_raw) == REMOTE_EU
    assert geo.places_of(posting.location_raw, posting.title, posting.description_text) == []
    assert ingest.screen(posting) == ingest.SKIPPED_CITY
    # A real Remote (EU) posting from the same search keeps its tag and is collected.
    real = jsearch.parse(
        {
            "data": [
                {
                    **item,
                    "job_title": "Senior AI Engineer (m/f/d) - Remote",
                    "employer_name": "Acme",
                }
            ]
        },
        country="de",
    )[0]
    assert geo.places_of(real.location_raw, real.title, real.description_text) == [REMOTE_EU]
    assert ingest.screen(real) is None


@pytest.mark.parametrize(
    "title",
    [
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
    ],
)
def test_a_title_restricted_to_a_non_eu_country_is_never_remote_eu(title):
    for location in (
        "Geldern; Remote (Germany)",
        "Remote (Germany)",
        "Remote",
        "Remote - Europe",
        None,
    ):
        assert not is_remote_eu(location, title, "jd") and place_of(location, title, "jd") is None


@pytest.mark.parametrize(
    "title",
    [
        "AI Engineer",
        "Senior AI Engineer (m/f/d) - Remote",
        "AI Engineer - Remote (US or Europe)",  # names an EU-wide region too
        "AI Engineer (Remote, Europe) - UK market",
        "AI Engineer, US Market",  # customers, not where you may live
        "Join us as AI Engineer - Remote",  # "us" is not the US
        "AI Engineer - Remote - Indiana Jones Team",  # "India" only as a whole word
        "AI Engineer - Remote (Europe or Switzerland)",  # HIR-510: names Europe too
        "AI Engineer - Remote - Chad's Team",  # a first name, not the country
        "AI Engineer - Remote, nz-based team",  # short forms in capitals only
    ],
)
def test_other_titles_leave_the_location_rule_alone(title):
    assert place_of("Remote (Germany)", title, "jd") == REMOTE_EU


def test_a_city_still_wins_over_a_restricted_title():
    assert place_of("New York; Remote (US)", FULLSTACK_TITLE) == "New York"


# --- HIR-534: the posting's own text ties it to the UK, Switzerland or the US ---------
# Sentences are the ones the stored postings write (bjakcareer, Striveworks, arbeitnow's
# footer, Honeycomb's pay band), or the ticket's quotes. Each is read whatever the location
# says: these jobs had been stored under an adapter's "Remote (Germany)".

LOCATIONS = ("Remote (Germany)", "Remote", "Remote - Europe", None)


def _never_remote_eu(text, title="AI Engineer"):
    for location in LOCATIONS:
        assert not is_remote_eu(location, title, text), location
        assert place_of(location, title, text) is None, location


def test_arbeitnow_country_footer_is_non_eu_evidence():
    _never_remote_eu("Build agents.\nFind Jobs in United Kingdom on Arbeitnow")
    _never_remote_eu("Build agents.\nFind Jobs in Switzerland on Arbeitnow")
    assert (
        place_of("Remote (Germany)", "AI Engineer", "Find Jobs in Germany on Arbeitnow")
        == REMOTE_EU
    )


def test_pay_in_pounds_or_francs_is_non_eu_evidence():
    _never_remote_eu("Salary: £96,400—£108,960 GBP")  # Honeycomb, job 2801
    _never_remote_eu("Compensation: CHF 120,000 per year")


def test_pay_in_pounds_with_europe_named_keeps_the_tag():
    """A UK company can hire across Europe and quote pounds: the job is open to the EU too."""
    assert (
        place_of("Remote (Germany)", "AI Engineer", "Salary £90k. We hire anywhere in Europe.")
        == REMOTE_EU
    )
    assert place_of("Remote", "AI Engineer (Remote, EMEA)", "Salary £90k.") == REMOTE_EU


def test_pay_in_dollars_is_not_evidence():
    """DECISIONS 2026-10-26 (HIR-109): EU companies quote USD too."""
    assert (
        place_of("Remote (Germany)", "AI Engineer", "Salary: $150,000 - $180,000 USD") == REMOTE_EU
    )


@pytest.mark.parametrize(
    "text",
    [
        "You are expected to work from our United Kingdom office at least 3 days per week.",  # bjakcareer
        "Work from our London office two days a week.",
        "Hybrid: 3 days per week in our UK office.",
    ],
)
def test_a_uk_office_to_attend_is_non_eu_evidence(text):
    _never_remote_eu(text)


def test_a_uk_office_mentioned_without_attendance_is_not_evidence():
    assert (
        place_of("Remote (Germany)", "AI Engineer", "We have a UK office and a Paris office.")
        == REMOTE_EU
    )


@pytest.mark.parametrize(
    "text",
    [
        "You must have the right to work in the UK.",
        "Candidates must be eligible to work in the United Kingdom.",
        "You will need to be eligible for UK Security Clearance (SC).",
    ],
)
def test_uk_right_to_work_is_non_eu_evidence(text):
    _never_remote_eu(text)


def test_right_to_work_in_the_uk_or_the_eu_keeps_the_tag():
    assert (
        place_of(
            "Remote (Germany)", "AI Engineer", "You need the right to work in the UK or the EU."
        )
        == REMOTE_EU
    )


@pytest.mark.parametrize(
    "text",
    [
        "- Active US Security clearance",  # job 2065
        "- Active Secret (or above) US security clearance and US citizenship",  # Striveworks
        "Must hold an active TS/SCI clearance.",
    ],
)
def test_a_us_clearance_is_non_eu_evidence(text):
    _never_remote_eu(text)


def test_remote_usa_and_a_preferred_country_in_the_text_are_non_eu_evidence():
    _never_remote_eu("Location: Remote - USA")  # job 1826's wording
    _never_remote_eu("Work setup: 100% Remote (India preferred)")  # job 1181
    assert (
        place_of("Remote (Germany)", "AI Engineer", "We are a remote, US-based company.")
        == REMOTE_EU
    )


@pytest.mark.parametrize(
    "text",
    [
        "Join us. Write to us@acme.io",  # "us" is not the US
        "We pay in USD and EUR.",
        "Fully remote within Europe; our UK office is optional.",
    ],
)
def test_everyday_text_leaves_the_tag_alone(text):
    assert place_of("Remote (Germany)", "AI Engineer", text) == REMOTE_EU


def test_a_remote_job_naming_its_office_in_a_tracked_city_counts_there():
    """Job 1005, Hybrid Heroes: "office in Berlin Schöneberg"."""
    text = "Hybrid work: our office in Berlin Schöneberg is open three days a week."
    assert geo.places_of("Remote (Germany)", "AI Engineer", text) == ["Berlin"]
    assert active_place("Remote (Germany)", "AI Engineer", text) == "Berlin"


@pytest.mark.parametrize(
    "text",
    [
        "We have offices in Berlin, London and New York.",  # a list of offices, not this job's
        "Our office in London, Ontario is new.",  # not London
        "Our office in Leipzig is close to the station.",  # a city we do not track
    ],
)
def test_other_office_sentences_leave_the_tag_alone(text):
    assert geo.places_of("Remote (Germany)", "AI Engineer", text) == [REMOTE_EU]


# HIR-575: worldwide remote counts as Remote (EU) (Chandler, 2026-12-02). The sentences are
# the stored postings' own: GitLab 1993 / 2721, Tether 307-312, Zone & Co 409, all collected
# from arbeitnow's UK site, whose footer alone had taken the tag off.
FOOTER = "\nFind Jobs in United Kingdom on Arbeitnow"


@pytest.mark.parametrize(
    "title, text",
    [
        ("Senior Threat Research Engineer", "Remote-Global\nAll of our roles are remote." + FOOTER),
        (
            "Data Scientist",
            "Country Hiring Guidelines: GitLab hires new team members in countries "
            "around the world." + FOOTER,
        ),
        ("AI Research Engineer - 100% Remote Worldwide", "Build models." + FOOTER),
        (
            "Research Engineer Intern",
            "Our team is a global talent powerhouse, working remotely from "
            "every corner of the world." + FOOTER,
        ),
        (
            "AI Software Engineer",
            "We operate as a high-velocity, fully remote, global team." + FOOTER,
        ),
    ],
)
def test_a_worldwide_remote_job_keeps_the_tag_despite_the_uk_board_footer(title, text):
    for location in ("Remote (Germany)", "Remote", None):
        assert is_remote_eu(location, title, text), location
        assert place_of(location, title, text) == REMOTE_EU, location


def test_a_worldwide_remote_job_paid_in_pounds_keeps_the_tag():
    assert is_remote_eu("Remote", "AI Engineer", "Fully remote, global team. Salary £80,000.")


def test_a_worldwide_remote_job_with_a_uk_residence_rule_still_loses_the_tag():
    text = "Remote-Global. Candidates must have the right to work in the UK."
    assert not is_remote_eu("Remote", "AI Engineer", text)


@pytest.mark.parametrize(
    "text",
    [
        "Our stablecoin is relied upon by millions worldwide." + FOOTER,
        "Zone enables more than 4,500 customers worldwide." + FOOTER,
        "We are building a global financial revolution." + FOOTER,
    ],
)
def test_a_company_that_is_merely_global_is_not_worldwide_remote(text):
    _never_remote_eu(text)


# --- HIR-511: a location in two parts, a bare remote word beside a non-EU country ---


@pytest.mark.parametrize(
    "location",
    [
        "Remote; United States",
        "Remote / UK",
        "Canada | Remote",
        "Remote; USA; Canada",
        "Work from home / India",
    ],
)
def test_a_remote_part_beside_a_non_eu_country_part_is_not_remote_eu(location):
    assert not is_remote_eu(location)
    assert place_of(location) is None


@pytest.mark.parametrize(
    "location", ["Remote; Germany", "Remote | EMEA", "Remote; Europe", "Remote"]
)
def test_a_remote_part_beside_an_eu_part_is_still_remote_eu(location):
    assert place_of(location) == REMOTE_EU


@pytest.mark.parametrize(
    "location,city",
    [
        ("Berlin; Remote", "Berlin"),
        ("Munich / Remote", "Munich"),
        ("Remote; Berlin", "Berlin"),
    ],
)
def test_a_remote_part_beside_a_tracked_city_is_still_that_city(location, city):
    assert place_of(location) == city


def test_a_remote_part_beside_a_non_country_part_keeps_the_tag():
    """Only a country outside the EU ties the job: "Remote; Full-time" names none."""
    assert place_of("Remote; Full-time") == REMOTE_EU


# --- HIR-589: a residence sentence outranks a Europe location -------------------------
# Job 1324, bjakcareer, collected from Ashby as a remote posting whose location says Europe.

BJAK_1324 = (
    "LOCATION\n\nThis role is remote, but candidates must be based in United Kingdom.\n\n"
    "LANGUAGE\n\nEnglish is our main working language across global teams."
)


@pytest.mark.parametrize(
    "location", ["Remote, Europe", "Remote (Europe)", "Remote - EMEA", "Remote (Germany)"]
)
def test_a_uk_residence_sentence_outranks_a_europe_location(location):
    assert not is_remote_eu(location, "Android Developer - AI Finance Agent", BJAK_1324)
    assert geo.places_of(location, "Android Developer - AI Finance Agent", BJAK_1324) == []


def test_the_1324_text_with_a_london_location_is_london():
    assert geo.places_of("London", "Android Developer - AI Finance Agent", BJAK_1324) == ["London"]


@pytest.mark.parametrize(
    "text",
    [
        "You must be located in the United States.",
        "Remote within Canada.",
        "This role is US-only.",
    ],
)
def test_other_residence_sentences_outrank_a_europe_location(text):
    assert not is_remote_eu("Remote, Europe", "AI Engineer", text)


def test_a_residence_sentence_that_also_names_europe_keeps_the_tag():
    assert is_remote_eu(
        "Remote, Europe", "AI Engineer", "Candidates must be based in the UK or the EU."
    )
    assert is_remote_eu("Remote (Europe)", text="US citizens and EU residents welcome")


@pytest.mark.parametrize(
    "location",
    ["Berlin, Munich", "Berlin / Munich", "Munich, Berlin, Germany", "Berlin; Munich"],
)
def test_worldwide_remote_two_city_location_keeps_the_named_city(location):
    """HIR-838: a worldwide-remote posting whose location lists two cities and whose text
    names only one used to read the same location again without end (RecursionError)."""
    text = "Fully remote, work from anywhere in the world. Our product team sits in Munich."
    assert geo.places_of(location, "AI Engineer", text) == ["Munich"]


def test_a_city_that_cannot_be_cut_from_the_location_still_returns():
    """HIR-838: no separator between the two cities; the lookup still ends."""
    text = "Fully remote, work from anywhere in the world. Our product team sits in Munich."
    assert geo.places_of("Berlin Munich", "AI Engineer", text) == ["Munich"]


def test_places_of_stops_when_a_city_cannot_be_cut_out(monkeypatch):
    """HIR-1084: the guard above, reached for certain. The cutting step is made to fail
    (it gives the location back whole), as it would for a spelling it does not handle;
    without the guard the lookup reads the same location again without end."""
    text = "Fully remote, work from anywhere in the world. Our product team sits in Munich."
    monkeypatch.setattr(geo, "_without_cities", lambda location_raw, gone: location_raw)
    assert geo.places_of("Berlin, Munich", "AI Engineer", text) == ["Munich"]


# --- HIR-655: title city lists, StepStone link city lists, city + Remote (EU), footers ---

PTA_204_URL = (
    "https://www.stepstone.de/stellenangebote--Software-Engineer-AI-driven-Development-"
    "Agentic-Coding-m-w-d-Berlin-Dresden-Duesseldorf-Frankfurt-Hamburg-Karlsruhe-Kassel-"
    "Koeln-Mannheim-Muenchen-u-a-PTA-GmbH--14670162-inline.html"
)
DIDA_1118_STEPSTONE = (
    "https://www.stepstone.de/stellenangebote--Solutions-Engineer-Machine-Learning-all-"
    "genders-Hybrid-Berlin-Frankfurt-10827-Berlin-dida-Datenschmiede-GmbH--14768775-inline.html"
)
DIDA_1118_INDEED = "https://de.indeed.com/viewjob?jk=8203ee52bc83e894"


def test_hir655_204_stepstone_multi_city_link_adds_tracked_cities():
    places = geo.places_of(
        "Berlin     •  über Stepstone",
        "Software Engineer AI-driven Development / Agentic Coding (m/w/d)",
        "Als IT-Beratung gestalten wir kundenorientierte IT-Lösungen.",
        PTA_204_URL,
    )
    assert places == ["Berlin", "Hamburg", "Frankfurt", "Munich"]
    assert geo.stepstone_link_cities(
        "https://www.stepstone.de/stellenangebote--AI-Engineer-Frankfurt-am-Main-Muenchen-"
        "Siemens-AG--14999999-inline.html"
    ) == ["Frankfurt", "Munich"]


@pytest.mark.parametrize(
    "url",
    [
        # Single-city StepStone listing
        "https://www.stepstone.de/stellenangebote--AI-Engineer-Berlin-ai-coustics-UG--14924047-inline.html",
        # US city in employer name on StepStone .de
        "https://www.stepstone.de/stellenangebote--AI-Engineer-Berlin-Boston-Consulting-Group--14999999-inline.html",
        # Known employer-name collision ("Munich Re")
        "https://www.stepstone.de/stellenangebote--AI-Engineer-Berlin-Munich-Re--14999999-inline.html",
        # City-prefixed German employer names right after a single-city listing
        "https://www.stepstone.de/stellenangebote--AI-Engineer-Hamburg-Berlin-Chemie-AG--14999999-inline.html",
        "https://www.stepstone.de/stellenangebote--AI-Engineer-Berlin-Hamburg-Sued--14999999-inline.html",
        "https://www.stepstone.de/stellenangebote--AI-Engineer-Berlin-Frankfurt-School-of-Finance--14999999-inline.html",
        # City in employer name separated by non-city words
        "https://www.stepstone.de/stellenangebote--AI-Engineer-Hamburg-Bank-of-Berlin--14999999-inline.html",
        # Non-StepStone boards
        "https://www.arbeitnow.com/jobs/companies/acme/ai-engineer-berlin-frankfurt-12345",
        "https://www.xing.com/jobs/berlin-frankfurt-ai-engineer-12345",
    ],
)
def test_hir655_stepstone_link_cities_ignores_single_city_and_employer_names(url):
    assert geo.stepstone_link_cities(url) == []
    assert geo.places_of("Berlin", "AI Engineer", "Work in Berlin.", url) == ["Berlin"]


def test_hir655_1118_title_city_list_adds_frankfurt_and_respects_stored_title():
    from app import titles

    raw_title = "Solutions Engineer Machine Learning (all genders) - Hybrid, Berlin/Frankfurt"
    text = "Standort: Schönes Büro mit gutem Kaffee in Berlin-Kreuzberg nahe Moritzplatz."
    # Title tail alone adds Frankfurt even on a non-StepStone link.
    assert geo.places_of("Berlin     •  über Stepstone", raw_title, text, DIDA_1118_INDEED) == [
        "Berlin",
        "Frankfurt",
    ]
    # Cleaned title still gets Berlin + Frankfurt via the StepStone link.
    cleaned = "Solutions Engineer Machine Learning (all genders)"
    assert geo.places_of("Berlin     •  über Stepstone", cleaned, text, DIDA_1118_STEPSTONE) == [
        "Berlin",
        "Frankfurt",
    ]
    # stored_title strips the tail when the StepStone link preserves both places,
    # and keeps it when stripping would lose Frankfurt.
    assert (
        titles.stored_title(
            "Berlin     •  über Stepstone",
            raw_title,
            text,
            "dida Datenschmiede GmbH",
            [DIDA_1118_STEPSTONE],
        )
        == cleaned
    )
    assert (
        titles.stored_title(
            "Berlin     •  über Stepstone",
            raw_title,
            text,
            "dida Datenschmiede GmbH",
            [DIDA_1118_INDEED],
        )
        == raw_title
    )
    # Single city already in location still strips cleanly.
    assert titles.stored_title("Berlin", "AI Engineer - Hybrid, Berlin", text) == "AI Engineer"


@pytest.mark.parametrize(
    "title",
    [
        "ML Engineer - Boston Dynamics",
        "AI Engineer (New York Times)",
        "Boston Dynamics ML Engineer",
        "AI Engineer - London Bridge Project",
        "AI Engineer - Relocation to San Francisco",
        "AI Engineer - London & Partners",
        "AI Engineer - New York & Company",
        "AI Engineer - Supporting our London, Berlin and Munich teams",
    ],
)
def test_hir655_title_work_cities_rejects_company_and_project_names(title):
    assert geo.title_work_cities(title) == []
    assert geo.places_of("Berlin", title, "Work in Berlin.") == ["Berlin"]


def test_hir655_1753_makersite_location_eu_remote_and_remote_first_anywhere_in_eu():
    # Split "Location: EU\n\n(Remote)" header beside a Berlin location.
    header_only = (
        "Senior Data Scientist - Research (m/f/x)\n\nLocation: EU\n\n(Remote)\n\nOffice in Berlin."
    )
    assert geo.places_of(
        "Berlin (remote)", "Senior Data Scientist - Research (m/f/x)", header_only
    ) == [
        "Berlin",
        REMOTE_EU,
    ]
    # "Remote-First … Work from anywhere in the EU" paragraph beside a Berlin location.
    body_only = (
        "Remote-First Flexibility – Work from anywhere in the EU, with the option to "
        "collaborate in person at our offices in Stuttgart, Berlin (role dependent)."
    )
    assert geo.places_of(
        "Berlin (remote)", "Senior Data Scientist - Research (m/f/x)", body_only
    ) == [
        "Berlin",
        REMOTE_EU,
    ]


@pytest.mark.parametrize(
    ("location", "text"),
    [
        # Germany-only is not EU-wide (HIR-498).
        ("Berlin (remote)", "Location: Germany\n\n(Remote)\n\nOffice in Berlin."),
        # Days-per-year workation perk (HIR-1076).
        (
            "Berlin (remote)",
            "Remote-First mindset – Work from anywhere in the EU for up to 30 days a year. Office in Berlin.",
        ),
        # No strong remote phrase in the paragraph.
        ("Berlin (remote)", "Workation benefit: Work from anywhere in the EU. Office in Berlin."),
        # Required office attendance overrides EU-remote.
        ("Berlin (remote)", "Location: EU\n\n(Remote)\n2 days per week in the office in Berlin."),
        # Non-EU residence restriction overrides EU-remote.
        (
            "Berlin (remote)",
            "Location: EU\n\n(Remote)\nCandidates must be based in the UK. Office in Berlin.",
        ),
        # Explicit not-remote / fully on-site overrides remote-first + anywhere in EU.
        (
            "Berlin",
            "We are a remote-first company where eligible teams work from anywhere in the EU.\nThis role is not remote.",
        ),
        (
            "Berlin",
            "We are a remote-first company where eligible teams work from anywhere in the EU.\nThis is a fully on-site position in Berlin.",
        ),
        # Negated or prose remote lines after "Location: EMEA/Europe\n".
        ("Berlin", "Location: EMEA\nRemote: No\nOffice in Berlin."),
        (
            "Berlin",
            "Location: Europe\n\nRemote work is not offered for this role. Office in Berlin.",
        ),
        # Explicit Germany residence requirement overrides "Location: EU\n(Remote)".
        ("Berlin", "Location: EU\n(Remote)\nCandidates must reside in Germany. Office in Berlin."),
        # Same-line non-EU restrictions on Location: EU/Europe/EMEA (Remote).
        ("London", "Location: Remote - Europe (UK-only)\nOffice in London."),
        (
            "Berlin",
            "Location: EMEA (Remote) — candidates must be based in the UK.\nOffice in Berlin.",
        ),
        # Explicit on-site location line overrides remote-first company paragraph.
        (
            "Berlin",
            "Location: On-site\n\nAbout us: We are a remote-first company where eligible teams work from anywhere in the EU.",
        ),
        # Same-line negated remote wording beyond "Remote: No".
        ("Berlin", "Location: Europe - Remote not available\nOffice in Berlin."),
        ("Berlin", "Location: Europe - Remote: Nein\nOffice in Berlin."),
        ("Berlin", "Location: Non-remote, Europe\nOffice in Berlin."),
    ],
)
def test_hir655_city_plus_remote_eu_negative_guards(location, text):
    assert REMOTE_EU not in geo.places_of(location, "AI Engineer", text)


def test_hir655_bare_multi_city_footer_adds_no_cities():
    text = (
        "Senior AI Engineer\n\n"
        "We build LLM pipelines in Berlin.\n\n"
        "Requirements:\n"
        "- Python and PyTorch\n\n"
        "Berlin | Hamburg | München"
    )
    assert geo.work_cities(text) == []
    assert geo.places_of("Berlin", "Senior AI Engineer", text) == ["Berlin"]
    # Trailing copyright / imprint line below the bare city footer is also skipped.
    with_copyright = text + "\n© 2026 Acme GmbH"
    assert geo.work_cities(with_copyright) == []
    assert geo.places_of("Berlin", "Senior AI Engineer", with_copyright) == ["Berlin"]
    # A labelled footer still counts.
    labelled = text.replace("Berlin | Hamburg | München", "Standorte: Berlin | Hamburg | München")
    assert geo.work_cities(labelled) == ["Berlin", "Hamburg", "Munich"]


# --- HIR-443: required office days are never Remote (EU) ---------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "You will work from our London office at least three days a week.",  # job 1327 shape
        "You are expected to work from our United Kingdom office at least 3 days per week.",
        "Hybrid: 2 days per week in the office.",
        "Hybrid: 2 days a week on-site.",
        "Hybrid: 2–3 days/week in-office.",
        "This is a hybrid role with 3 office days a week in Berlin.",
        "We require 2–3 on-site days per week.",
        "This role includes 2 in-office days every week.",
        "This role requires 3 office days/week.",
        "We expect you on-site four days a week.",
        "We expect you on-site at least 3 days per week.",
        "Work together in-office at least 2 days a week.",
        "Work 3 days per week from our United Kingdom office.",
        "You will work from our Berlin office at least 3 days/week.",
        "You will work from our office 3 days/week.",
        "We expect you on-site 3 days/week.",
        "We expect you in-office at least 2 days/week.",
        "In-office 3–4 days/week.",
        "2 days/week in our Berlin office.",
        "mindestens 3 Tage/Woche im Büro",
        "in our Berlin office for at least 3 days a week",
        "on-site for 3 days a week",
        "in-office for 2 days per week",
        # Round 2: unrelated optional perks / extra days must NOT hide required office days.
        "We work in our Berlin office 2 days a week (optional lunch provided).",
        "We work in-office 3–4 days a week (optional team lunches).",
        "We expect 2 days per week in our Berlin office (optional relocation package available).",
        "You must work in our office 3 days a week (optionally 4 days if you prefer).",
        "You must work in our office 2 days per week — optionally on Mondays too.",
        "We work 3 days a week in our Berlin office — optional gym membership.",
        # Round 2: unrelated negations earlier in the sentence must NOT hide required office days.
        "We do not have a relocation budget, so you must be in our Berlin office 3 days a week.",
        "We do not require experience in Go, but you will work 2 days a week in our office.",
        "We don't require a PhD; you will work in our Berlin office 2 days a week.",
        "We don't have a dress code; you'll work 2 days per week in the office.",
        "We do not require German, just 2 days per week in the office.",
        "No required German, just 2 days per week in the office.",
        "No mandatory overtime; we expect you in-office 3–4 days a week.",
        "We do not require a degree, but we do require in-office 3–4 days a week.",
        "Not required: a CS degree; you will be in our Berlin office 2 days a week.",
        # Round 3: slash/hyphen office qualifiers.
        "work from our London/United Kingdom office at least 3 days a week",
        "work from our Berlin/Munich office at least 3 days a week",
        "2 days a week in our Berlin/Munich office",
        "work from our Berlin-based office at least 3 days a week",
    ],
)
@pytest.mark.parametrize("location", ["Remote", "Remote (EU)", "Remote - EMEA", ""])
def test_hir443_required_office_days_are_never_remote_eu(location, text):
    assert geo.required_office_time(text) is True
    assert geo.is_remote_eu(location, "Applied AI Engineer", text) is False
    assert REMOTE_EU not in geo.places_of(location, "Applied AI Engineer", text)


@pytest.mark.parametrize(
    "text",
    [
        "This is a fully remote role for candidates based in Europe.\n"
        "You will work from our London office at least three days a week.",
        "Fully remote for candidates based in Europe.\nOn-site 3 days/week.",
    ],
)
def test_hir443_city_with_europe_and_office_days_keeps_city_only(text):
    assert geo.required_office_time(text) is True
    assert geo.remote_open_to_europe(text) is False
    city = "London" if "London" in text else "Berlin"
    assert geo.places_of(city, "Applied AI Engineer", text) == [city]


@pytest.mark.parametrize(
    "text",
    [
        "Fully remote across Europe; 0 office days a week.",
        "Fully remote across Europe; 0-2 office days a week.",
        "0–3 office days per week",
        "0 to 2 office days a week",
        "0 or 2 office days a week",
        "0-2 days/week in-office",
        "0-2 days/week on-site",
        "0-2 days per week on-site",
        "0-2 days a week in our Berlin office",
        "0–2 Tage/Woche im Büro",
        "0 Tage/Woche im Büro",
        "0 Tage pro Woche im Büro",
        "zero to two office days a week",
        "zero to 2 office days a week",
        "zero-to-two office days a week",
        "zero or two days/week in-office",
        "zero to two days/week in our Berlin office",
        "0 and 2 office days a week",
        "between 0 and 2 office days a week",
        "null bis zwei Tage/Woche im Büro",
        "in our Berlin office 0-2 days a week",
        "in-office 0-2 days a week",
        "on-site 0–3 days per week",
        "Remote across Europe. You can work from our Berlin office 3 days a week if you like.",
        "Remote across Europe. Optional: 2 office days a week.",
        "Remote across Europe. Up to 2 office days per week.",
        "Remote across Europe. 2-3 office days a week (optional).",
        "Remote across Europe. 2-3 office days a week ( optional ).",
        "Remote across Europe. 3 days/week on-site (optional).",
        "Remote across Europe. 2-3 office days a week — only if you want.",
        "Remote across Europe. 2-3 office days a week, optional.",
        "Remote across Europe. 3 days/week in-office, optional.",
        "Remote across Europe. 3 office days a week, if you want.",
        "Remote across Europe. 3 office days a week; optional.",
        "Remote across Europe. 3 office days a week, optional but welcome.",
        "Remote across Europe. 3 office days a week, optional and flexible.",
        "Remote across Europe. 3 office days a week are not required.",
        "Remote across Europe. 2-3 office days a week is not required.",
        "Remote across Europe. 3 office days a week aren't required.",
        "Remote across Europe. 3 days/week on-site isn't mandatory.",
        "Remote across Europe. 3 days/week on-site is not mandatory.",
        "Remote across Europe. 3 office days a week (not required).",
        "Remote across Europe. 3 office days a week (not mandatory).",
        "Remote across Europe. 3 days/week in our Berlin office — completely optional.",
        "Remote across Europe. 2 office days a week — not mandatory.",
        "Remote across Europe. No required office days — 2 office days a week.",
        "Remote across Europe. We do not have 3 office days a week.",
        "Remote across Europe. We do not require: 3 office days a week.",
        "Remote across Europe. We don't require at least 2 days/week in-office.",
        "Remote across Europe. We don't require any office days — 2 office days a week.",
        "Remote across Europe. No mandatory on-site — 3 days/week on-site.",
        "Remote across Europe. There are no required 3 office days a week.",
        "Not required: 3 office days a week.",
        "not required:3 office days a week.",
        "Remote across Europe. We meet on-site 3 days a quarter.",
        "Remote across Europe. We have a London office and a Berlin office.",
        "Fully remote position for candidates based in the UK or Europe.",
    ],
)
def test_hir443_genuinely_remote_postings_keep_remote_eu(text):
    assert geo.required_office_time(text) is False
    assert geo.is_remote_eu("Remote (EU)", "Applied AI Engineer", text) is True
    assert REMOTE_EU in geo.places_of("Remote (EU)", "Applied AI Engineer", text)


def test_hir443_optional_london_office_days_is_not_required_office_time():
    # _NON_EU_EVIDENCE (HIR-534) separately flags "London office ... 3 days"; the
    # required_office_time rule itself still recognizes "you can ... if you like" as optional.
    assert (
        geo.required_office_time(
            "Remote across Europe. You can work from our London office 3 days a week if you like."
        )
        is False
    )
