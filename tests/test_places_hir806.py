"""HIR-806: a remote job's Vaia search town, and a worldwide-remote job's city, that the
posting never names are not the job's place."""

import pytest

from app import geo
from app.sources import jsearch

R = geo.REMOTE_EU

NUBEERO = (
    "Senior Staff Machine Learning Engineer, Post Training via Greenhouse | Location: Remote | "
    "Employment Type: Full Time | Location Type: Remote | Department: Software Engineering | "
    "Compensation: Not disclosed About the role Airbnb was born in 2007 when two hosts welcomed "
    "three guests to their San Francisco home."
)
NUBEERO_TITLE = (
    "A Senior Staff Machine Learning Engineer, Post Training Airbnb via Greenhouse Remote - USA "
    "Software"
)
NUBEERO_URL = (
    "https://talents.vaia.com/companies/nubeero-limited/new-york/a-senior-staff-machine-"
    "learning-engineer-post-training-airbnb-via-greenhouse-remote-usa-software-279796007/"
)
PRAXIS = (
    "Paylocity is seeking a Manager of Machine Learning Engineering to lead a talented team. "
    "The role requires 5+ years in AI/ML, 2+ years in people leadership, and hands-on Python "
    "with AWS. This remote position offers strong compensation and bonus potential within the "
    "Paylocity ecosystem."
)
PRAXIS_TITLE = "ML Engineering Manager — AI Platform Lead"
PRAXIS_URL = (
    "https://talents.vaia.com/companies/praxis-inc/new-york/remote-ml-engineering-manager-ai-"
    "platform-lead-279882973/"
)
MCGRAW = (
    "McGraw Hill is seeking a Lead Engineer to help build digital learning products. The "
    "position is fully remote for applicants authorized to work in the United States, with an "
    "annual base pay range of $140,000–$176,000 and a potential annual bonus."
)
MCGRAW_TITLE = "Lead Engineer, AI-Powered Learning Products"
MCGRAW_URL = (
    "https://talents.vaia.com/companies/mcgraw-hill/chicago/remote-lead-engineer-ai-powered-"
    "learning-products-279845388/"
)
WILLWERK = (
    "Wil jij bouwen aan de AI-modellen die tekst en beeld slim samenbrengen?\n\n"
    "Arbeidsvoorwaarden\n- Vast contract\n- Salaris in overleg\n"
    "- 100% remote werken, wereldwijd\n- Een werkplek in een internationaal team vol talent"
)
WILLWERK_TITLE = "AI Research Engineer (Multi-Modal & Vision)"
WILLWERK_URL = (
    "https://www.willwerk.nl/vacatures/word-ai-research-engineer-multi-modal-vision-in-"
    "amsterdam-f12c15"
)
TEKFORTUNE = (
    "Tekfortune Inc. in the United States is hiring a Generative AI Engineer.\n\nThe role "
    "supports remote or hybrid work in the PST zone, offers a $45 per hour rate, and requires "
    "USC status."
)
TEK_TITLE = "GenAI Engineer - Remote (PST) AI App Prototyping"
TEK_URL = (
    "https://talents.vaia.com/companies/tekfortune-inc/san-jose/"
    "genai-engineer-remote-pst-ai-app-prototyping-267377331/"
)

LOCATIONS = ["New York", "New York, NY", "New York; Remote (US)", "New York, NY, United States"]


@pytest.mark.parametrize("location", LOCATIONS)
@pytest.mark.parametrize(
    "title, text, url",
    [(NUBEERO_TITLE, NUBEERO, NUBEERO_URL), (PRAXIS_TITLE, PRAXIS, PRAXIS_URL)],
)
def test_4117_4118_vaia_new_york_is_the_search_town(title, text, url, location):
    assert "New York" not in geo.places_of(location, title, text, url)


@pytest.mark.parametrize("location", ["Chicago", "Chicago, IL", "Chicago; Remote (US)"])
def test_4144_vaia_chicago_is_the_search_town(location):
    places = geo.places_of(location, MCGRAW_TITLE, MCGRAW, MCGRAW_URL)
    assert "Chicago" not in places
    assert R not in places  # US work authorisation: not open to the EU


def test_4118_gets_no_remote_eu_from_a_bare_remote_position():
    # The text never ties it to the US, but it never says the job is open to Europe either.
    assert geo.places_of("New York", PRAXIS_TITLE, PRAXIS, PRAXIS_URL) == []
    assert geo.places_of("New York; Remote (US)", PRAXIS_TITLE, PRAXIS, PRAXIS_URL) == []


@pytest.mark.parametrize("location", ["Amsterdam", "Amsterdam, Netherlands"])
def test_4112_worldwide_remote_is_remote_eu_not_amsterdam(location):
    assert geo.worldwide_remote(WILLWERK_TITLE, WILLWERK)
    assert geo.places_of(location, WILLWERK_TITLE, WILLWERK, WILLWERK_URL) == [R]


def test_the_four_jobs_as_they_arrive_from_jsearch():
    def parse(title, text, url, **kw):
        item = {
            "job_id": "x",
            "job_title": title,
            "job_description": text,
            "employer_name": "C",
            "job_apply_link": url,
            **kw,
        }
        (p,) = jsearch.parse({"data": [item]})
        return geo.places_of(p.location_raw, p.title, p.description_text, p.url)

    us = {"job_city": "New York", "job_is_remote": True, "job_country": "US"}
    assert parse(NUBEERO_TITLE, NUBEERO, NUBEERO_URL, **us) == []
    assert parse(PRAXIS_TITLE, PRAXIS, PRAXIS_URL, job_location="New York, NY") == []
    assert parse(MCGRAW_TITLE, MCGRAW, MCGRAW_URL, job_location="Chicago, IL") == []
    assert parse(WILLWERK_TITLE, WILLWERK, WILLWERK_URL, job_location="Amsterdam") == [R]


# --- what stays -------------------------------------------------------------------------


def test_3302_remote_or_hybrid_keeps_its_vaia_town():
    assert not geo.says_remote_job(TEK_TITLE, TEKFORTUNE)
    assert "San Jose" in geo.places_of("San Jose, CA", TEK_TITLE, TEKFORTUNE, TEK_URL)


def test_a_vaia_job_whose_text_names_the_town_keeps_it():
    text = NUBEERO + " You will join our New York team, fully remote."
    assert "New York" in geo.places_of("New York", NUBEERO_TITLE, text, NUBEERO_URL)


def test_a_vaia_job_that_does_not_say_remote_keeps_its_town():
    text = "Paylocity is seeking a Manager of Machine Learning Engineering."
    url = "https://talents.vaia.com/companies/praxis-inc/new-york/ml-manager-1/"
    assert geo.places_of("New York", "ML Manager", text, url) == ["New York"]


def test_a_remote_job_on_another_board_keeps_its_city():
    # Only Vaia's link town is a search town here; a worldwide job is another rule.
    url = "https://boards.greenhouse.io/acme/jobs/1"
    assert geo.places_of("New York", NUBEERO_TITLE, NUBEERO, url) == ["New York"]


def test_a_worldwide_job_that_names_its_city_keeps_it():
    text = WILLWERK + "\nOns kantoor staat in Amsterdam."
    assert "Amsterdam" in geo.places_of("Amsterdam", WILLWERK_TITLE, text, WILLWERK_URL)


def test_a_worldwide_job_with_hybrid_wording_keeps_its_city():
    text = WILLWERK + "\n- Hybride werken mogelijk, hybrid"
    assert geo.places_of("Amsterdam", WILLWERK_TITLE, text, WILLWERK_URL) == ["Amsterdam"]


def test_vaia_link_town():
    assert geo.link_search_town_cities(NUBEERO_URL) == ["New York"]
    assert geo.link_search_town_cities(MCGRAW_URL) == ["Chicago"]
    assert geo.link_search_town_cities(WILLWERK_URL) == []
    assert geo.link_search_town_cities(None) == []
