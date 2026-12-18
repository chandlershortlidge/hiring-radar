"""HIR-890: a role based at an office in a suburb of a tracked city (Menlo Park, Waltham,
El Segundo, Kirkland, Garching) keeps the metro city. The rule from HIR-820 that sends a role
based in a town we do not track out of the board's city applies only when that town is in
another US state or another country, or is a large German city of its own."""

import pytest

from app import geo, ingest
from app.sources import Posting

TITLE = "Senior Machine Learning Engineer"
LEVER = "https://jobs.lever.co/acme/1"
SEARCH = "https://www.monster.com/job-openings/senior-machine-learning-engineer--abc"


def _office(town: str, office: str = "headquarters") -> str:
    return (
        f"This role is based at our {office} in {town}. We work in the office four days a "
        "week. You will build models for our product teams."
    )


# (board's location, town in the text, the metro city it keeps)
SUBURBS = [
    ("San Francisco Bay Area", "Menlo Park, California", "San Francisco"),
    ("Greater Boston", "Waltham, Massachusetts", "Boston"),
    ("Los Angeles Metropolitan Area", "El Segundo, California", "Los Angeles"),
    ("Greater Seattle Area", "Kirkland, Washington", "Seattle"),
    ("Munich, Bavaria", "Garching, Germany", "Munich"),
]


@pytest.mark.parametrize("url", [LEVER, SEARCH], ids=["employer board", "search board"])
@pytest.mark.parametrize("board, town, city", SUBURBS, ids=[s[2] for s in SUBURBS])
def test_a_suburban_office_keeps_the_metro_city(board, town, city, url):
    text = _office(town)
    assert not geo.based_elsewhere([city], TITLE, text, url)
    assert geo.places_of(board, TITLE, text, url) == [city]
    posting = Posting("url", "1", url, "Acme", TITLE, board, text)
    assert ingest.screen(posting) is None


@pytest.mark.parametrize(
    "board, town, city",
    [
        ("Greater Seattle Area", "Kirkland, WA", "Seattle"),
        ("San Francisco Bay Area", "Menlo Park, CA", "San Francisco"),
        ("Greater Boston", "Waltham, MA", "Boston"),
        ("Berlin", "Potsdam, Deutschland", "Berlin"),
        ("London", "Reading, United Kingdom", "London"),
        ("Amsterdam", "Amstelveen, the Netherlands", "Amsterdam"),
    ],
)
def test_state_codes_and_other_countries_spellings(board, town, city):
    assert geo.places_of(board, TITLE, _office(town, "office"), LEVER) == [city]


# --- what still leaves the city --------------------------------------------------------------


def test_4193_the_virginia_job_still_leaves_austin():
    from tests.test_places_hir820 import APPIAN

    assert geo.based_elsewhere(["Austin"], *APPIAN)
    assert geo.places_of("Austin", *APPIAN) == []


@pytest.mark.parametrize(
    "board, town",
    [
        ("San Francisco Bay Area", "McLean, Virginia"),
        ("Greater Boston", "Providence, Rhode Island"),
        ("Greater Seattle Area", "Portland, Oregon"),
        ("New York", "Jersey City, New Jersey"),
        ("Munich, Bavaria", "Vienna, Austria"),
        ("London", "Dublin, Ireland"),
    ],
)
def test_an_office_in_another_state_or_country_still_leaves_the_city(board, town):
    text = _office(town)
    assert geo.places_of(board, TITLE, text, LEVER) == []
    posting = Posting("url", "1", LEVER, "Acme", TITLE, board, text)
    assert ingest.screen(posting) == ingest.SKIPPED_CITY


@pytest.mark.parametrize("town", ["Stuttgart, Germany", "Leipzig, Germany", "Köln, Germany"])
def test_a_large_german_city_we_do_not_track_is_not_a_suburb(town):
    assert geo.places_of("Berlin", TITLE, _office(town, "office"), LEVER) == []
