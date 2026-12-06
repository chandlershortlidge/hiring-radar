"""A posting whose text lists several of our cities is filed under each of them (HIR-652).

The texts are cut from the stored postings the audit of 6 Dec 2026 found under one city."""

import importlib.util

import pytest

from app import db, geo

DB_946 = (
    "Zum nächstmöglichen Zeitpunkt suchen wir dich als Senior Software Engineer – AI & "
    "Automation (w/m/d) für die DB InfraGO AG am Standort Berlin oder Frankfurt am Main.\n\n"
    "Bei dieser Stelle besteht die Möglichkeit des hybriden Arbeitens. In Abstimmung mit deiner "
    "Führungskraft kannst du sowohl am festgelegten Bürostandort, als auch mobil an einem Ort "
    "deiner Wahl innerhalb Deutschlands tätig sein."
)
DELOITTE_3373 = (
    "Sichere unseren gemeinsamen Erfolg: als Agentic AI Developer (m/w/d).\n\n"
    "Standorte: Leipzig, Berlin, Düsseldorf, Frankfurt (Main), Hamburg und München.\n\n"
    "Dein Impact:\n\n• Artificial Intelligence: Mit deinem Know-how …"
)
REPLY_3216 = (
    "BERLIN, HAMBURG, COLOGNE, MUNICH, HYBRID\n\nTasks\n\n"
    "As a Data & AI Consultant (m/f/d), you will work with the latest Microsoft technologies."
)
GRABARZ_875 = (
    "Dann bist du bei uns richtig. Wir suchen einen (Senior) AI-Engineer / Creative "
    "Technologist (all genders) für unser Team in Hamburg, Berlin oder remote.\n\n"
    "• Workation: Bis zu 28 Tage im Jahr EU-weit arbeiten\n"
    "Grabarz & Partner gibt es in Hamburg und Berlin."
)
CAPCO_1149 = (
    "Bringe Dich ein und setze Deine Ideen bei Capco in die Tat um als…\n\n"
    "(Senior) GenAI Engineer\n\nIn Frankfurt am Main, Düsseldorf oder Berlin\n\n"
    "Deine Capco Benefits\n\n"
    "- Unser Office Management in der City in FFM, direkt am Opernplatz"
)
CARIAD_2811 = (
    "Job ID: 32266\n\nCompany: CARIAD SE\n\n"
    "Location: München, DE, 80807\nBerlin, DE, 10178\nMönsheim, DE, 71297\n"
    "Ingolstadt, DE, 85053\nWolfsburg, DE, 38442\n\n"
    "Department: IT Software Development\n\nCareer Level: Professionals"
)


@pytest.mark.parametrize(
    "location, text, expected",
    [
        ("Berlin", DB_946, ["Berlin", "Frankfurt"]),
        ("Hamburg", DELOITTE_3373, ["Berlin", "Hamburg", "Frankfurt", "Munich"]),
        ("Berlin", REPLY_3216, ["Berlin", "Hamburg", "Munich"]),
        ("Hamburg", GRABARZ_875, ["Berlin", "Hamburg"]),
        ("Frankfurt am Main", CAPCO_1149, ["Berlin", "Frankfurt"]),
        ("Berlin", CARIAD_2811, ["Berlin", "Munich"]),
    ],
    ids=[
        "946-standort-oder",
        "3373-standorte-line",
        "3216-list-line",
        "875-team-in",
        "1149-in-list",
        "2811-location-lines",
    ],
)
def test_every_listed_city_is_kept(location, text, expected):
    assert geo.places_of(location, "AI Engineer", text) == expected


def test_the_first_stored_city_still_comes_first_when_it_is_first_in_order():
    assert geo.place_of("Berlin", "AI Engineer", DB_946) == "Berlin"


def test_a_company_list_of_offices_adds_no_city():
    for text in (
        "Grabarz & Partner gibt es in Hamburg und Berlin.",
        "We have offices in Berlin, London and New York.",
        "Neben unserem Hauptsitz in Berlin haben wir Standorte in Hamburg und München.",
        "Offices: Berlin, Hamburg, Munich",
    ):
        assert geo.places_of("Munich", "AI Engineer", text) == ["Munich"], text


def test_a_labelled_place_of_work_counts_but_only_up_to_the_end_of_its_sentence():
    # dida: "Standort: Schönes Büro … in Berlin-Kreuzberg." is where the hire works; the
    # next sentence, a planned office, is not read.
    text = "Standort: Schönes Büro in Berlin. Unser Büro in Hamburg ist geplant."
    assert geo.places_of("Munich", "AI Engineer", text) == ["Berlin", "Munich"]


def test_a_plain_mention_or_a_single_city_line_adds_no_city():
    assert geo.places_of("Munich", "AI Engineer", "Our clients sit in Berlin and Hamburg too.") == [
        "Munich"
    ]
    assert geo.places_of("Munich", "AI Engineer", "Berlin\n\nAbout us") == ["Munich"]
    long_line = (
        "We build agents for banks in Berlin, Hamburg and across Europe every day of the week"
    )
    assert geo.places_of("Munich", "AI Engineer", long_line) == ["Munich"]


def test_no_text_lists_no_city():
    assert geo.work_cities(None) == [] and geo.work_cities("") == []


def test_a_location_line_outside_the_eu_still_wins():
    text = "Location: Dubai, UAE (On-site)\nStandorte: Berlin, Hamburg"
    assert geo.places_of("Berlin", "AI Engineer", text) == []


def _script():
    spec = importlib.util.spec_from_file_location("fix", "scripts/add_listed_cities_hir652.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_repair_adds_the_listed_cities_once_and_never_a_removed_one(tmp_path):
    fix = _script()
    conn = db.connect(str(tmp_path / "t.db"))
    db.migrate(conn)
    sql = (
        "INSERT INTO job (company, title, city, location_raw, description_text, first_seen,"
        " last_seen) VALUES (?, 'AI Engineer', ?, ?, ?, '2026-12-01', '2026-12-06')"
    )
    db_job = conn.execute(sql, ("DB", "Berlin", "Berlin", DB_946)).lastrowid
    deloitte = conn.execute(sql, ("Deloitte", "Hamburg", "Hamburg", DELOITTE_3373)).lastrowid
    plain = conn.execute(sql, ("Acme", "Berlin", "Berlin", "We have offices in Hamburg.")).lastrowid
    conn.execute(
        "INSERT INTO job_place_removed (job_id, place, removed_at, reason) VALUES (?, ?, ?, ?)",
        (deloitte, "Munich", "2026-12-06", "test"),
    )
    conn.commit()

    def places(job_id):
        return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id=?", (job_id,))}

    before = conn.execute("SELECT COUNT(*) FROM job_place").fetchone()[0]
    fix.fix(conn, commit=False)
    assert conn.execute("SELECT COUNT(*) FROM job_place").fetchone()[0] == before

    lines = fix.fix(conn, commit=True)
    assert places(db_job) == {"Berlin", "Frankfurt"}
    assert places(deloitte) == {"Berlin", "Hamburg", "Frankfurt"}
    assert places(plain) == {"Berlin"}
    assert conn.execute("SELECT city FROM job WHERE id=?", (deloitte,)).fetchone()[0] == "Hamburg"
    assert lines[-1].startswith("2 jobs gain a city")
    assert fix.fix(conn, commit=True) == ["0 jobs gain a city"]


# The two wrong additions the first dry run (6 Dec) would have made, cut from the postings.
INFRASOFT_329 = (
    "Die Deutsche InfraSoft Gruppe bündelt die Kernkompetenzen mehrerer Unternehmen an "
    "verschiedenen Standorten in ganz Deutschland.\n\n"
    "Wir sind aktuell an den Standorten Berlin, Hoppegarten, Leipzig, Mellingen, "
    "Neubrandenburg, Ulm, Frankfurt, Dresden, Bautzen und Magdeburg vertreten.\n\n"
    "Klingt nach deinem nächsten Schritt? Wir freuen uns auf deine Bewerbung! \n\n \n\n"
    "Wir suchen ab sofort eine:n GIS Data and AI Engineer (m/w/d) am Standort Leipzig, "
    "Berlin, Magdeburg oder Neubrandenburg.\n\nAufgaben\n"
)
MISTRAL_1972 = (
    "ABOUT MISTRAL\n\nMistral provides full-stack AI solutions.\n\n"
    "We are a dynamic, collaborative team. Our teams are distributed between Europe, North "
    "America, Asia and the Middle East.\n\n\n\n"
    "Locations: Paris, London, Munich, Amsterdam, Berlin, Madrid, Marseille, Lausanne, Warsaw, "
    "Zurich, Brussels, Luxembourg and Stockholm, plus remote-eligible roles in select European "
    "locations. \n\n\n\nRole Summary\n\n\n\nWe are seeking an Applied AI, Forward Deployed "
    "Engineer.\n\nAbout You\n\n- You are fluent in English\n"
)
# Two of the checked, right additions: their list sits before any company section.
ML6_1699 = (
    "• Principal AI Engineer\n\n• Locations: Amsterdam, Berlin, Eindhoven, Ghent, Munich\n\n"
    "• Remote status: Hybrid\n\nYOUR IMPACT\n\nAt ML6, we design AI solutions."
)
BCG_1857 = (
    "Locations: Boston | New York | Brooklyn | Chicago | Miami | Dallas | San Francisco | "
    "Seattle | Manhattan Beach | Pittsburgh | Los Angeles | Washington\nWho We Are\n"
    "Boston Consulting Group partners with leaders in business and society."
)


def test_329_a_company_list_of_sites_adds_no_city():
    assert geo.places_of("Berlin", "GIS Data and AI Engineer", INFRASOFT_329) == ["Berlin"]


def test_1972_a_locations_line_in_the_about_section_adds_no_city():
    assert geo.work_cities(MISTRAL_1972) == []
    assert geo.places_of("Berlin; London; Amsterdam", "FDE", MISTRAL_1972) == [
        "Berlin",
        "London",
        "Amsterdam",
    ]


def test_a_locations_line_before_the_about_heading_still_counts():
    assert geo.places_of("Amsterdam", "Principal AI Engineer", ML6_1699) == [
        "Berlin",
        "Munich",
        "Amsterdam",
    ]
    assert set(geo.work_cities(BCG_1857)) == {
        "New York",
        "Boston",
        "Chicago",
        "San Francisco",
        "Seattle",
        "Los Angeles",
    }


@pytest.mark.parametrize(
    "line, expected",
    [
        ("Standort Berlin oder Frankfurt am Main", ["Berlin", "Frankfurt"]),
        ("Berlin oder München", ["Berlin", "Munich"]),
        ("Berlin or Munich", ["Berlin", "Munich"]),
    ],
)
def test_a_line_of_two_cities_on_its_own_is_a_list_not_a_heading(line, expected):
    text = f"Senior AI Engineer\n\n{line}\n\nDeine Aufgaben\n\n• Python"
    assert geo.work_cities(text) == expected
    assert geo.places_of("Berlin", "AI Engineer", text) == expected


def test_a_company_section_ends_at_the_next_heading_with_a_colon():
    text = (
        "Über uns\n\nWir sind ein KI-Unternehmen mit Büros in ganz Europa.\n\n"
        "Deine Aufgaben:\n\n• Du baust Agenten.\n\nStandort: Berlin oder München\n"
    )
    assert geo.places_of("Berlin", "AI Engineer", text) == ["Berlin", "Munich"]


def test_a_singular_place_label_ends_a_company_section():
    text = (
        "Über uns\n\nWir sind ein KI-Unternehmen.\n\nStandort: Berlin oder München\n\n"
        "Wir freuen uns auf dich."
    )
    assert geo.work_cities(text) == ["Berlin", "Munich"]


def test_a_label_standing_alone_reads_the_place_lines_below_it():
    text = "Deine Aufgaben:\n\n• Python\n\nLocation:\nMünchen, DE, 80807\nBerlin, DE, 10178\n"
    assert geo.work_cities(text) == ["Berlin", "Munich"]


def test_about_you_is_not_a_company_section():
    assert geo.work_cities("About You\n\nLocations: Berlin, Munich\n") == ["Berlin", "Munich"]


def test_the_repair_skips_the_checked_wrong_jobs_and_adds_875_by_hand(tmp_path):
    fix = _script()
    assert set(fix.SKIP) == {329, 1972, 2824}
    conn = db.connect(str(tmp_path / "t.db"))
    db.migrate(conn)
    sql = (
        "INSERT INTO job (id, company, title, city, location_raw, description_text, first_seen,"
        " last_seen) VALUES (?, ?, 'AI Engineer', ?, ?, ?, '2026-12-01', '2026-12-06')"
    )
    # 2824 stands for a job the reader would place: it is skipped all the same.
    conn.execute(sql, (2824, "DEVjobs", "Berlin", "Berlin", DB_946))
    conn.execute(sql, (329, "Deutsche InfraSoft", "Berlin", "Berlin", INFRASOFT_329))
    conn.execute(sql, (875, "Grabarz", "Hamburg", "Remote, Germany", GRABARZ_875))
    conn.commit()

    lines = fix.fix(conn, commit=True)
    assert lines == [
        "job 875 'Grabarz' — 'AI Engineer': + Berlin",
        "1 jobs gain a city: Berlin +1",
    ]
    places = {r[0] for r in conn.execute("SELECT place FROM job_place")}
    assert ("Frankfurt" in places) is False
    assert conn.execute("SELECT 1 FROM job_place WHERE job_id=875 AND place='Berlin'").fetchone()
