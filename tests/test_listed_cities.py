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
