"""HIR-1076: sentences the remote rules misread. An office job with a perk of remote days, a
role that is "not fully remote" in other words, and a Europe-remote role limited to the UK
are not Remote (EU); "This is not your average remote job" is still a remote job."""

import pytest

from app import geo

from tests.test_places_hir1000 import DOCUSKETCH, FAIRPHONE, RECARE

R = geo.REMOTE_EU
WORLDWIDE = "This is a fully remote job. Work from anywhere in the world."


# --- 1. remote days a year are a benefit of an office job ---------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "In this role you can work remotely from anywhere in the EU for up to 30 days a year.",
        "This is a hybrid role: the position allows you to work remotely from anywhere in the "
        "EU for up to 20 days a year.",
        "Hybrid work in our office. In this role you can work remotely from anywhere in the EU "
        "for up to 4 weeks per year.",
    ],
)
@pytest.mark.parametrize("city", ["London", "Berlin"])
def test_remote_days_a_year_keep_the_city_only(text, city):
    assert geo.places_of(city, "ML Engineer", text) == [city]


@pytest.mark.parametrize(
    "text",
    [
        "This role is fully remote within Europe, with 28 days a year of paid holiday.",
        "This role is fully remote within Europe, and the whole team meets in Lisbon 2 weeks a "
        "year.",
    ],
)
def test_a_yearly_holiday_or_meetup_beside_a_europe_remote_role_keeps_remote_eu(text):
    assert geo.places_of("Berlin", "ML Engineer", text) == ["Berlin", R]


# --- 2. every way of saying "not" refuses the role ----------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "This role is not fully remote within Europe.",
        "This role isn't fully remote within Europe.",
        "This role cannot be fully remote within Europe.",
        "This role is no longer fully remote within Europe.",
    ],
)
def test_a_role_that_is_not_remote_across_europe_keeps_the_city_only(text):
    assert geo.places_of("Berlin", "ML Engineer", text) == ["Berlin"]


@pytest.mark.parametrize(
    "sentence",
    [
        "This role is not fully remote.",
        "This role is currently not fully remote.",
        "This role isn't remote.",
        "This role cannot be fully remote.",
        "This role is no longer fully remote.",
        "This position can't be remote.",
        "This role does not allow remote work.",
        "This role is not eligible for 100% remote work.",  # Slalom, job 2703
        # HIR-1076 review round 3
        "This role will never be remote.",
        "This position will never be fully remote.",
        "This role will not be remote.",
    ],
)
def test_a_sentence_saying_the_job_is_not_remote_cancels(sentence):
    assert not geo.says_remote_job("AI Engineer", f"{WORLDWIDE} {sentence}")


# --- 3. a Europe-remote role limited to the UK is not Remote (EU) -------------------------


@pytest.mark.parametrize(
    "text",
    [
        "The role is fully remote within Europe. Candidates must be based in the UK.",
        "The role is fully remote within Europe, but you must be based in the UK.",
        # Dotted abbreviations like "U.S." and "e.g." must not break the sentence
        "This role is fully remote within Europe, but you must be based in the U.S.",
        "This role is fully remote within Europe, U.S.-only.",
        "This role is fully remote within Europe, U.S. residents only.",
        "This role is fully remote within Europe, U.S. Residents only.",
        "This role is fully remote within Europe (e.g. CET), but you must be based in the UK.",
    ],
)
def test_a_role_remote_in_europe_for_uk_residents_only_keeps_london_only(text):
    assert geo.places_of("London", "ML Engineer", text) == ["London"]


@pytest.mark.parametrize(
    "text",
    [
        # HIR-1076 review round 3: additive UK option widens Europe-remote, does not restrict it
        "This role is fully remote within Europe, and candidates can also be based in the UK.",
        "This role is fully remote within Europe, with candidates based in the UK also welcome.",
        "This position is fully remote within the EU, and you may also be based in the UK.",
        # Same-sentence "UK or <EU/Europe/Germany>" and lowercase "us only" keep Remote (EU)
        "This role is fully remote within Europe, and candidates must be based in the UK or the EU.",
        "This role is fully remote within Europe, and candidates must be based in the UK or Europe.",
        "This role is fully remote within Europe, and candidates must be based in the UK or Germany.",
        "This role is fully remote within Europe, contact us only via email.",
        "This role is fully remote within Europe. Contact us only via email.",
        "This role is fully remote within Europe, e.g. Berlin, and candidates can also be based in the UK.",
    ],
)
def test_a_role_remote_in_europe_also_open_to_uk_keeps_remote_eu(text):
    assert geo.places_of("Berlin", "ML Engineer", text) == ["Berlin", R]


def test_germany_only_under_berlin_is_still_the_german_cities():
    text = "This is a fully remote role. You must be living in Germany."
    assert geo.places_of("Berlin", "ML Engineer", text) == list(geo.GERMAN_CITIES)


# --- 4. a sentence comparing the job to others does not cancel it -------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "This is not your average remote job.",
        "This is not a typical remote role.",
        "This is not just another remote job.",
    ],
)
def test_not_your_average_remote_job_is_still_remote(sentence):
    text = f"{WORLDWIDE} {sentence}"
    assert geo.says_remote_job("AI Engineer", text)
    assert geo.places_of("Remote", "AI Engineer", text) == [R]


# --- the jobs the rules were written for stay right ---------------------------------------


@pytest.mark.parametrize("posting", [RECARE, DOCUSKETCH])
def test_hir1000_berlin_jobs_keep_remote_eu(posting):
    assert geo.places_of("Berlin", *posting) == ["Berlin", R]


def test_hir1000_fairphone_keeps_remote_eu():
    assert geo.places_of("Amsterdam", *FAIRPHONE) == ["Amsterdam", R]


# --- the before/after run over stored jobs ------------------------------------------------

PERK = "In this role you can work remotely from anywhere in the EU for up to 30 days a year."
UK = "The role is fully remote within Europe, but you must be based in the UK."


def _load_script():
    import importlib.util

    spec = importlib.util.spec_from_file_location("fix1076", "scripts/fix_places_hir1076.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def conn(tmp_path):
    from app import db

    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    rows = [
        (1, "London", PERK, {"London", R}),
        (2, "London", UK, {"London", R}),
        (3, "Berlin", RECARE[1], {"Berlin", R}),  # unchanged: still Remote (EU) too
        (4, "Berlin", "A Berlin office job.", {"Berlin"}),
    ]
    for job_id, city, text, places in rows:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " first_seen, last_seen) VALUES (?,'Acme','ML Engineer','x',?,?,?,'2026-12-18',"
            "'2026-12-18')",
            (job_id, city, city, text),
        )
        for p in places:
            c.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?,?)", (job_id, p))
    c.commit()
    return c


def _stored(conn, job_id, table="job_place"):
    return {r[0] for r in conn.execute(f"SELECT place FROM {table} WHERE job_id=?", (job_id,))}


def test_the_run_lists_only_the_jobs_the_new_readings_move(conn):
    found = _load_script().changes(conn)
    assert [(j, add, take) for j, add, take, *_ in found] == [(1, [], [R]), (2, [], [R])]


def test_the_rules_before_are_restored_after_the_run(conn):
    _load_script().changes(conn)
    assert geo.places_of("London", "ML Engineer", PERK) == ["London"]


def test_dry_run_changes_nothing(conn):
    _load_script().fix(conn)
    assert _stored(conn, 1) == {"London", R}
    assert _stored(conn, 2) == {"London", R}


def test_apply_takes_remote_eu_off_and_keeps_it_off(conn):
    _load_script().fix(conn, commit=True)
    assert _stored(conn, 1) == {"London"}
    assert _stored(conn, 2) == {"London"}
    assert _stored(conn, 3) == {"Berlin", R}
    assert R in _stored(conn, 1, "job_place_removed")
