"""HIR-1180: regression tests for the five geo.py defects confirmed on main (792-2, 858-1,
858-2, 870-1, 870-3)."""

import pytest

from app import geo

R = geo.REMOTE_EU
DE = list(geo.GERMAN_CITIES)
TITLE = "Senior Machine Learning Engineer"
LEVER = "https://jobs.lever.co/acme/1"
VAIA_NY = "https://talents.vaia.com/companies/acme/new-york/senior-ai-engineer-123/"


def _office(town: str) -> str:
    return (
        f"This role is based at our office in {town}. We work in the office four days a "
        "week. You will build models for our product teams."
    )


# --- 792-2: suburban offices keep their metro city across state/county/country spellings ---


@pytest.mark.parametrize(
    "board, town, city",
    [
        ("Berlin", "Potsdam, Brandenburg", "Berlin"),
        ("Berlin", "Potsdam, Germany", "Berlin"),
        ("Hamburg", "Norderstedt, Schleswig-Holstein", "Hamburg"),
        ("London", "Slough, Berkshire", "London"),
        ("London", "Guildford, Surrey", "London"),
        ("Amsterdam", "Hoofddorp, North Holland", "Amsterdam"),
        ("Amsterdam", "Hoofddorp, Noord-Holland", "Amsterdam"),
        ("San Francisco Bay Area", "Menlo Park, USA", "San Francisco"),
        ("San Francisco Bay Area", "Menlo Park, United States", "San Francisco"),
    ],
)
def test_792_2_suburban_office_spellings_keep_their_metro_city(board, town, city):
    text = _office(town)
    assert not geo.based_elsewhere([city], TITLE, text, LEVER)
    assert geo.places_of(board, TITLE, text, LEVER) == [city]


@pytest.mark.parametrize(
    "board, town",
    [
        ("San Francisco Bay Area", "McLean, Virginia"),
        ("New York", "Jersey City, New Jersey"),
        ("Berlin", "Stuttgart, Germany"),
        ("Los Angeles", "San Diego, USA"),
        ("Los Angeles", "Carlsbad, USA"),
        ("Austin", "McLean, USA"),
        ("New York", "Denver, USA"),
        ("San Francisco Bay Area", "Miami, United States"),
    ],
)
def test_792_2_other_states_and_non_suburb_cities_still_leave_the_city(board, town):
    assert geo.places_of(board, TITLE, _office(town), LEVER) == []


# --- 858-1: Germany-only hiring verbs with a company word in the gap ---


@pytest.mark.parametrize(
    "text",
    [
        "Remote, but the company can only hire in Germany.",
        "Remote, our company only employs staff in Germany.",
        "Remote, the company only hires in Germany.",
        "Remote, our company hires in Germany only.",
    ],
)
def test_858_1_company_only_hiring_in_germany_is_germany_only(text):
    assert geo.germany_only_remote(TITLE, text)
    assert geo.places_of("Remote", TITLE, text) == DE


def test_858_1_company_founded_in_germany_stays_remote_eu():
    text = "Fully remote. We are a remote-first company founded in Germany."
    assert not geo.germany_only_remote(TITLE, text)
    assert geo.places_of("Remote", TITLE, text) == [R]


@pytest.mark.parametrize(
    "text",
    [
        "Remote, but the company can only hire in Germany or Austria.",
        "Fully remote. We don't only hire in Germany.",
        "Fully remote. We don\u2019t only hire in Germany.",
        "Fully remote. We are not only hiring in Germany.",
        "Fully remote. We do not hire in Germany only.",
        "Fully remote. We never only hire in Germany.",
    ],
)
def test_858_1_negated_or_multi_country_hiring_stays_remote_eu(text):
    assert not geo.germany_only_remote(TITLE, text)
    assert geo.places_of("Remote", TITLE, text) == [R]


# --- 858-2: organization, team, and "remote-first and based in Germany" ---


@pytest.mark.parametrize(
    "sentence",
    [
        "We are a remote-first organization based in Germany.",
        "We are a remote-first organisation based in Germany.",
        "We are a remote-first team based in Germany.",
        "We are remote-first and based in Germany.",
        "We are remote-first, based in Germany.",
        "We are remote-friendly and located in Germany.",
    ],
)
def test_858_2_org_and_team_sentences_keep_eu_wide_job_in_remote_eu(sentence):
    text = f"Work from anywhere in Europe. {sentence}"
    assert not geo.germany_only_remote(TITLE, text)
    assert geo.places_of("Remote (Europe)", TITLE, text) == [R]


def test_858_2_berlin_office_of_remote_friendly_organization_stays_in_berlin():
    text = (
        "We are a remote-friendly organization based in Germany. You will join our Berlin office."
    )
    assert not geo.germany_only_remote(TITLE, text, strong=True)
    assert geo.places_of("Berlin", TITLE, text) == ["Berlin"]


# --- 870-1: Amazon pay lines capture state alongside town ---


@pytest.mark.parametrize(
    "line, expected",
    [
        ("USA, WA, Bellevue - 100,000.00 - 200,000.00 USD annually", ["Seattle"]),
        ("USA, WA, Redmond - 100,000.00 - 200,000.00 USD annually", ["Seattle"]),
        ("USA, MA, Cambridge - 100,000.00 - 200,000.00 USD annually", ["Boston"]),
        ("USA, CA, Sunnyvale - 100,000.00 - 200,000.00 USD annually", ["San Jose"]),
        ("USA, WA, Seattle - 100,000.00 - 200,000.00 USD annually", ["Seattle"]),
        ("Bellevue, WA, USA - 129,000.00 USD Annually", ["Seattle"]),
        ("Bellevue, WA, USA - 100,000.00 - 200,000.00 USD annually", ["Seattle"]),
        ("Redmond, WA, USA - 129,000.00 USD Annually", ["Seattle"]),
        ("Cambridge, MA, USA - 129,000.00 USD Annually", ["Boston"]),
        # Non-matching state or prefix still excluded
        ("USA, OH, Cambridge - 100,000.00 - 200,000.00 USD annually", []),
        ("USA, CA, East Palo Alto - 176,600.00 - 247,300.00 USD annually", []),
    ],
)
def test_870_1_pay_line_cities_uses_state_with_town(line, expected):
    assert geo.pay_line_cities(line) == expected


def test_870_1_new_york_job_with_bellevue_pay_line_gets_both_cities():
    text = (
        "USA, NY, New York - 158,100.00 - 213,800.00 USD annually\n"
        "USA, WA, Bellevue - 143,700.00 - 194,400.00 USD annually"
    )
    assert geo.places_of("New York, NY", TITLE, text) == ["New York", "Seattle"]


# --- 870-3: "not a remote full-time/part-time position" is not read as remote ---


@pytest.mark.parametrize(
    "text",
    [
        "Please note, not a remote full-time position.",
        "Please note, not a remote full\u2011time position.",
        "Please note, not a remote part-time position.",
        "Please note, not a remote US position.",
        "Please note, not a remote position.",
        "This is not a remote full-time role.",
    ],
)
def test_870_3_not_a_remote_full_time_position_keeps_vaia_city(text):
    assert not geo.says_remote_job(TITLE, text)
    assert geo.places_of("New York", TITLE, text, VAIA_NY) == ["New York"]
