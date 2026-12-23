"""HIR-891: ordinary sentences that put remote jobs in the wrong place."""

import pytest

from app import geo

from tests.test_places_hir820 import JOBS

R = geo.REMOTE_EU
VAIA_NY = "https://talents.vaia.com/companies/acme/new-york/ai-engineer-1/"
WORLDWIDE = "This is a fully remote job. Work from anywhere in the world."
OFFICES = "one of several offices including San Francisco, New York, Los Angeles, Austin, Seattle, or London."
SIX = {"San Francisco", "New York", "Los Angeles", "Austin", "Seattle", "London"}


# --- 1. only a sentence about the job itself cancels a remote statement -------------------


@pytest.mark.parametrize(
    "extra",
    [
        "We do not require remote employees to travel.",
        "Whether or not you have worked remote before, apply.",
        "Not sure you have done remote work? Apply anyway.",
        # HIR-1076 review round 2
        "This role not only offers fully remote work but also a learning budget.",
        "This role never requires remote employees to travel.",
        # HIR-1076 review round 3
        "This role does not expect remote employees to travel.",
        "This role never asks remote staff to relocate.",
        "This role does not need remote experience.",
        "This position doesn't mean remote employees are second class.",
    ],
)
@pytest.mark.parametrize("url", [VAIA_NY, None])
def test_a_not_elsewhere_in_the_text_leaves_a_worldwide_remote_job_remote(extra, url):
    text = f"{WORLDWIDE} {extra}"
    assert geo.says_remote_job("AI Engineer", text)
    assert geo.places_of("New York", "AI Engineer", text, url) == [R]


@pytest.mark.parametrize(
    "sentence",
    [
        "This role is not eligible for 100% remote work.",  # Slalom, job 2703
        "This position is not remote.",
        "The job isn't fully remote.",
        "This is not a remote role.",
        "Please note this is not a fully remote position.",
        "This opportunity will be not remote.",
        "This position is not available as a remote role.",  # HIR-1076 review
        "This role is not eligible for the remote work program.",
        "This job is not offered as a fully remote position.",
        # HIR-1076 review round 2: "a"/"an" alone is no comparison word
        "This is not an entirely remote role.",
        "This is not a remote-first role.",
        "This is not a completely remote position.",
        "This is not a 100 percent remote role.",
    ],
)
def test_a_sentence_saying_the_job_is_not_remote_still_cancels(sentence):
    assert not geo.says_remote_job("AI Engineer", f"{WORLDWIDE} {sentence}")


def test_germany_only_remote_is_not_cancelled_by_a_not_elsewhere():
    """HIR-498 reads the same check: a remote job open only to people in Germany stays so."""
    text = "This is a fully remote role. You must be living in Germany."
    assert geo.germany_only_remote("AI Engineer", text, strong=True)
    extra = f"{text} We do not require remote employees to travel."
    assert geo.germany_only_remote("AI Engineer", extra, strong=True)


# --- 2. "New York City" is never the state -----------------------------------------------


@pytest.mark.parametrize(
    "places",
    [
        "California, Texas, New York City",
        "California, Texas, New York city",
        "California, Texas, New York CITY",
        "New York City, California, Texas",
        "California, New York City, Texas",
        "California, Texas and New York City",
        "California, Texas and New York city",
    ],
)
def test_new_york_city_in_a_list_of_states_is_the_city(places):
    text = f"This is a remote position. We are in {places}."
    assert geo.places_of("New York", "AI Engineer", text, "https://jooble.org/jdp/1") == [
        "New York"
    ]


def test_new_york_state_in_a_list_of_states_is_still_dropped():
    """Zillow, job 4174 (HIR-820): unchanged."""
    text = "This is a remote position. Pay differs in California, Texas, New York."
    assert geo.places_of("New York", "AI Engineer", text, "https://jooble.org/jdp/1") == []


# --- 3. "This role is based in one of several offices including …" ------------------------


@pytest.mark.parametrize(
    "lead",
    [
        "This role is based in",
        "This position is based in",
        "The job is based in",
        "You will be based in",
    ],
)
def test_one_of_several_offices_after_role_gives_every_city(lead):
    text = f"{lead} {OFFICES}"
    assert set(geo.work_cities(text)) == SIX
    assert set(geo.places_of("Seattle", "AI Engineer", text)) == SIX


def test_role_based_in_a_plain_list_is_unchanged():
    """Medwing, job 1028 (HIR-743)."""
    text = "This role requires 2 days per week in the office and is based in Munich, Berlin, or Dublin."
    assert set(geo.work_cities(text)) == {"Munich", "Berlin"}


# --- the jobs the rules were written for stay right -------------------------------------


@pytest.mark.parametrize("job_id, posting, city, after", JOBS, ids=[str(j[0]) for j in JOBS])
def test_the_hir820_jobs_stay_right(job_id, posting, city, after):
    assert set(geo.places_of(city, *posting)) == after
