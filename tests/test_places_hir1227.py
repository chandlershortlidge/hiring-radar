"""HIR-1227: two Wirtgen jobs in Windhagen, near Bonn, listed under Berlin, the search town in
their beBee links; and the repair of the stored ones. The wording is the postings' own."""

import importlib.util

import pytest

from app import db, geo
from app.ingest import _add_places
from app.sources import Posting

SITE = "Am Unternehmensstandort\n\nWindhagen arbeiten rund 2.100 Beschäftigte.\n\n"
ADDRESS = (
    "WIRTGEN GmbH\nPersonalabteilung · Carolin Gruber\n"
    "Reinhard-Wirtgen-Straße 2 · 53578 Windhagen\n\n"
)
TEXT = "Instandsetzung von Fahrbahnen ist Wirtgen Marktführer.\n" + SITE + ADDRESS
BEBEE = "https://bebee.com/de/jobs/"
VISION = (
    "Computer Vision / ML Engineer (m/w/d) gesucht",
    TEXT + "Kennwort: Computer Vision / ML Engineer",
    BEBEE + "computer-vision-ml-engineer-gesucht-wirtgen-gmbh-berlin--talent-650992030802056209",
)
FLEET = (
    "Data Scientist / ML Engineer (m/w/d) - Flotten- & Maschinendaten",
    TEXT + "Kennwort: Data Scientist / ML Engineer - Flotten- & Maschinendaten",
    BEBEE + "data-scientist-ml-engineer-flotten-maschinendaten-wirtgen-gmbh-berlin"
    "--talent-650992066313065489",
)
JOBS = [(4622, VISION), (4624, FLEET)]


@pytest.mark.parametrize("posting", [VISION, FLEET])
@pytest.mark.parametrize("location", ["Berlin", "Berlin, Deutschland"])
def test_a_job_in_windhagen_is_not_listed_under_its_links_search_town(location, posting):
    assert geo.places_of(location, *posting) == []


# The five the ticket keeps: their texts name no other town.
@pytest.mark.parametrize(
    "places, title, text, url",
    [
        (  # 4340
            ["Berlin"],
            "AI Platform Engineer (w/m/d)",
            "Wenn du dich für Capgemini entscheidest, wählst du ein Unternehmen, in dem du die "
            "Möglichkeit hast, deinen Karriereweg selbst zu gestalten.",
            "https://de.jooble.org/jdp/-2833256001321269394/AI-Platform-Engineer-(w%2Fm%2Fd)-+-"
            "Ingenieur%2C-System-Engineering-%2F-Admin-Berlin",
        ),
        (  # 3895
            ["Berlin"],
            "Senior Perception & Targeting Engineer — Computer Vision / Edge AI",
            "Promethion Industries is a European defence technology company building autonomous "
            "supremacy systems for aerial and multi-domain operations.",
            "https://de.jooble.org/jdp/2353539516003363718/Senior-Perception-%26-Targeting-"
            "Engineer-%E2%80%94-Computer-Vision-%2F-Edge-AI-Berlin",
        ),
        (  # 3907
            ["Frankfurt"],
            "Senior Forward Deployed Engineer - QuantumBlack, AI by McKinsey (m/f/d) - Ingenieur",
            "As a Senior Forward Deployed Engineer, you'll deploy and scale EcliptOS.",
            "https://de.jooble.org/jdp/-858186491332530815/Senior-Forward-Deployed-Engineer-+-"
            "QuantumBlack%2C-AI-by-McKinsey-(m%2Ff%2Fd)-+-Ingenieur-Frankfurt-am-Main",
        ),
        (  # 3902
            ["Berlin", "Munich"],
            "AI Engineer – AWS & Generative AI (m/w/d)",
            "BERLIN, MÜNCHEN\n\nAufgaben\n\nIn dieser Position entwickelst und betreibst du "
            "innovative Generative-AI- und Agentic-AI-Lösungen auf AWS.",
            "https://www.experteer.de/career/view-jobs/"
            "ai-engineer-aws-and-generative-ai-m-w-d-berlin-deutschland-61162779",
        ),
        (  # 2631
            ["Hamburg"],
            "System Engineer – Data Science",
            "Je nach Einsatzgebiet und Spezialisierung arbeiten Sie an ausgewählten Themen aus "
            "den folgenden Aufgabenfeldern.",
            "https://talents.studysmarter.de/companies/sva-system-vertrieb-alexander-gmbh/"
            "hamburg/system-engineer-data-science-m-w-d-51170185/",
        ),
    ],
)
def test_the_jobs_the_ticket_keeps_stay_in_their_cities(places, title, text, url):
    assert geo.places_of("; ".join(places), title, text, url) == places


@pytest.mark.parametrize(
    "location, text, url",
    [
        ("Berlin", SITE, VISION[2]),  # no address
        ("Berlin", ADDRESS, VISION[2]),  # an address alone may be a head office's
        ("Berlin", TEXT + "Oder in unserem Büro in Berlin.", VISION[2]),  # names the city
        ("Berlin", TEXT + "Torstraße 1, 10119 Mitte", VISION[2]),  # a second address, in Berlin
        ("Berlin", TEXT, "https://www.wirtgen-group.com/jobs/4622"),  # not a repost site
        ("Munich", "Am Standort Gräfelfing. Am Haag 14, 82166 Gräfelfing", VISION[2]),  # suburb
        ("Berlin", "Am Standort Potsdam. Allee 1, 14467 Potsdam", VISION[2]),
        ("Amsterdam", TEXT, VISION[2]),  # only German cities are judged by a German address
        # The listing's own title, in its link, names the city.
        ("Berlin", TEXT, "https://de.jooble.org/jdp/-28332560/ML-Engineer-Berlin"),
    ],
)
def test_without_a_firm_place_elsewhere_the_city_stays(location, text, url):
    assert geo.places_of(location, VISION[0], text, url) == [location]


XING = "https://www.xing.com/jobs/hamburg-ml-engineer-1"


# Towns people commute from stay with their city, at each city's edges.
@pytest.mark.parametrize("url", [VISION[2], XING])
@pytest.mark.parametrize(
    "city, code, town",
    [
        ("Hamburg", "24558", "Henstedt-Ulzburg"),
        ("Hamburg", "24568", "Kaltenkirchen"),
        ("Hamburg", "23843", "Bad Oldesloe"),
        ("Hamburg", "21335", "Lüneburg"),
        ("Hamburg", "27356", "Rotenburg"),
        ("Hamburg", "19258", "Boizenburg"),
        ("Berlin", "16225", "Eberswalde"),
        ("Berlin", "14943", "Luckenwalde"),
        ("Berlin", "03222", "Lübbenau"),
        ("Berlin", "17268", "Templin"),
        ("Frankfurt", "35510", "Butzbach"),
        ("Frankfurt", "56410", "Montabaur"),
        ("Frankfurt", "67547", "Worms"),
        ("Munich", "86899", "Landsberg"),
        ("Munich", "85049", "Ingolstadt"),
    ],
)
def test_a_town_in_the_commuter_area_keeps_the_city(city, code, town, url):
    text = f"Am Unternehmensstandort {town} arbeiten wir.\nHauptstraße 1 · {code} {town}"
    assert geo.places_of(city, VISION[0], text, url) == [city]


GERMAN = list(geo.GERMAN_CITIES)


# Where the employer sits does not contradict a remote job: only the search town goes.
@pytest.mark.parametrize(
    "words, places",
    [
        ("Du arbeitest remote innerhalb Deutschlands.", GERMAN),
        ("Remote in Germany.", GERMAN),
        ("Homeoffice deutschlandweit.", GERMAN),
        ("", [geo.REMOTE_EU]),
    ],
)
@pytest.mark.parametrize(
    "location", ["Berlin; Remote (Germany)", "Remote (Germany)", "Berlin (Remote)"]
)
def test_a_remote_job_loses_only_the_search_town(location, words, places):
    assert geo.places_of(location, VISION[0], f"{words}\n{TEXT}", VISION[2]) == places


# The cities the posting gives as its workplace stay; only the search town goes.
@pytest.mark.parametrize("url", [VISION[2], XING])
@pytest.mark.parametrize(
    "location", ["Berlin", "Berlin; Remote (Germany)", "Berlin (Remote)", "Berlin, Deutschland"]
)
@pytest.mark.parametrize(
    "line, places",
    [
        ("Einsatzort: Windhagen oder München.", ["Munich"]),
        ("Du arbeitest am Standort München oder Windhagen.", ["Munich"]),
        ("Arbeitsort: München", ["Munich"]),
        ("Standorte: München, Windhagen", ["Munich"]),
        ("📍 München", ["Munich"]),
        ("Du arbeitest am Standort Hamburg oder Frankfurt am Main.", ["Hamburg", "Frankfurt"]),
        ("Our office in Munich is open to you.", ["Munich"]),
        # The search's town is a workplace too, in a line that reads as the company's offices.
        ("Einsatzorte: Berlin, München - weltweit vertreten", ["Berlin", "Munich"]),
    ],
)
def test_a_workplace_the_posting_names_stays(line, places, location, url):
    assert geo.places_of(location, VISION[0], f"{TEXT}{line}", url) == places


def test_a_workplace_stays_when_hamburg_is_the_search_town():
    text = TEXT + "Einsatzort: Windhagen oder München."
    assert geo.places_of("Hamburg", VISION[0], text, VISION[2]) == ["Munich"]


@pytest.mark.parametrize("title", ["ML Engineer - München", "ML Engineer in München"])
def test_a_city_in_the_title_stays(title):
    assert geo.places_of("Berlin", title, TEXT, VISION[2]) == ["Munich"]


def test_the_companys_own_offices_are_not_workplaces():
    text = TEXT + "Wir sind an den Standorten München und Frankfurt vertreten."
    assert geo.places_of("Berlin", VISION[0], text, VISION[2]) == []


# Two city offices in one company-presence sentence must keep the search town and never loop.
@pytest.mark.parametrize(
    "line, search_towns",
    [
        (
            "The teams in our Berlin office and our Munich office work with colleagues worldwide.",
            ("Berlin", "Munich"),
        ),
        (
            "We are present in Germany with our Berlin office and our Munich office.",
            ("Berlin", "Munich"),
        ),
        (
            "Neben unserem Berlin Büro und unserem Hamburg Büro sind wir weltweit vertreten.",
            ("Berlin", "Hamburg"),
        ),
        (
            "Our office in Munich and our Berlin office support customers worldwide.",
            ("Berlin", "Munich"),
        ),
    ],
)
def test_two_company_offices_keep_the_search_town_without_looping(line, search_towns):
    text = f"{TEXT}{line}"
    for town in search_towns:
        assert town in geo.places_of(town, VISION[0], text, VISION[2])


def test_two_company_offices_under_another_search_town_never_loop():
    line = "Our office in Munich and our office in Berlin support customers worldwide."
    assert geo.places_of("Berlin", VISION[0], f"{TEXT}{line}", VISION[2]) == ["Munich"]
    assert geo.places_of("Frankfurt", VISION[0], f"{TEXT}{line}", VISION[2]) == ["Munich"]


# A remote job the board files under the town alone, with no remote mark in the location.
@pytest.mark.parametrize("url", [VISION[2], XING])
@pytest.mark.parametrize(
    "words, places",
    [
        ("Du arbeitest remote innerhalb Deutschlands.", GERMAN),
        ("Remote in Germany. Einsatzort: Windhagen oder München.", GERMAN),
        ("Location: Remote", [geo.REMOTE_EU]),
        ("This role is fully remote within Europe.", [geo.REMOTE_EU]),
        ("This is a remote position.", [geo.REMOTE_EU]),
        ("Die Stelle ist komplett remote.", [geo.REMOTE_EU]),
        ("Du arbeitest vollständig remote.", [geo.REMOTE_EU]),
        ("Arbeitsort: Remote", [geo.REMOTE_EU]),
        ("Die Stelle ist nicht komplett remote.", []),
        ("Arbeitsort: Remote (USA)", []),
        ("Arbeitsort: Remote (UK)", []),
        ("Arbeitsort: Remote (Switzerland)", []),
        ("Arbeitsort: Remote (Schweiz)", []),
        ("Einsatzort: Remote (Spanien)", []),
        ("Standort: Remote (nicht möglich)", []),
        ("Arbeitsort: Windhagen, Deutschland (Homeoffice möglich)", []),
        ("Arbeitsort: Windhagen, Deutschland (2 Tage Homeoffice pro Woche)", []),
        ("Standort: 53578 Windhagen, Deutschland - Homeoffice nach Absprache", []),
        ("Arbeitsort: Windhagen, Deutschland (1 Tag Remote)", []),
        ("Arbeitsort: Remote (Deutschland / Schweiz)", []),
        ("Location: Remote (Spain)", []),
        ("Homeoffice möglich, 2 Tage pro Woche.", []),  # a perk, not a remote job
    ],
)
def test_a_job_whose_text_says_remote_is_not_lost(words, places, url):
    assert geo.places_of("Berlin", VISION[0], f"{words}\n{TEXT}", url) == places


def test_non_repost_german_posting_with_homeoffice_perk_stays_in_its_city():
    text = (
        "Arbeitsort: Berlin, Deutschland (Homeoffice möglich)\n"
        "Kandidaten sollten ihren Wohnsitz in Deutschland haben."
    )
    assert geo.places_of("Berlin", "ML Engineer", text, "https://company.de/jobs/1") == ["Berlin"]


@pytest.mark.parametrize(
    "location",
    [
        "Berlin; Remote (Spain)",
        "Berlin; Remote (France)",
        "Berlin; Hybrid (2 days remote)",
        "Berlin; Temporarily remote",
        "Berlin (Remote US)",
    ],
)
def test_restricted_remote_location_beside_search_town_stays_excluded(location):
    assert geo.places_of(location, VISION[0], TEXT, VISION[2]) == []


@pytest.mark.parametrize(
    "remote, line, places",
    [
        (True, "Du arbeitest remote innerhalb Deutschlands.", GERMAN),
        (True, "Einsatzort: Windhagen oder München.", ["Munich"]),
        (False, "Einsatzort: Windhagen oder München.", ["Munich"]),
        (False, "This is a remote position.", [geo.REMOTE_EU]),
        (False, "Die Stelle ist komplett remote.", [geo.REMOTE_EU]),
    ],
)
def test_a_job_found_under_a_search_town_is_stored(tmp_path, remote, line, places):
    from app import ingest
    from app.sources import jsearch

    payload = {
        "data": [
            {
                "job_id": "x1",
                "employer_name": "Wirtgen GmbH",
                "job_title": "Machine Learning Engineer (m/w/d)",
                "job_city": "Berlin",
                "job_country": "DE",
                "job_is_remote": remote,
                "job_apply_link": VISION[2],
                "job_description": f"{line}\n{TEXT}",
            }
        ]
    }
    [posting] = jsearch.parse(payload)
    assert posting.location_raw == ("Berlin; Remote (Germany)" if remote else "Berlin")
    conn = db.connect(str(tmp_path / "i.db"))
    db.migrate(conn)
    ingest.ingest(conn, [posting])
    stored = {r[0] for r in conn.execute("SELECT place FROM job_place")}
    assert stored == set(places)


def test_a_batch_with_a_two_office_posting_first_stores_both_jobs(tmp_path):
    from app import ingest
    from app.sources import jsearch

    line = "The teams in our Berlin office and our Munich office work with colleagues worldwide."
    payload = {
        "data": [
            {
                "job_id": "x1",
                "employer_name": "Wirtgen GmbH",
                "job_title": "Machine Learning Engineer (m/w/d)",
                "job_city": "Berlin",
                "job_country": "DE",
                "job_is_remote": False,
                "job_apply_link": VISION[2],
                "job_description": f"{TEXT}{line}",
            },
            {
                "job_id": "x2",
                "employer_name": "Berlin AI Labs",
                "job_title": "ML Engineer",
                "job_city": "Berlin",
                "job_country": "DE",
                "job_is_remote": False,
                "job_apply_link": "https://example.com/jobs/2",
                "job_description": "Join our engineering team in Berlin.",
            },
        ]
    }
    postings = jsearch.parse(payload)
    conn = db.connect(str(tmp_path / "b.db"))
    db.migrate(conn)
    ingest.ingest(conn, postings)
    rows = [
        (r[0], r[1])
        for r in conn.execute(
            "SELECT j.company, p.place FROM job j JOIN job_place p ON p.job_id = j.id"
            " ORDER BY j.company"
        ).fetchall()
    ]
    assert rows == [("Berlin AI Labs", "Berlin"), ("Wirtgen GmbH", "Berlin")]


def test_the_other_boards_that_file_under_a_search_town_are_read_the_same_way():
    url = "https://www.xing.com/jobs/berlin-ml-engineer-1"
    assert geo.places_of("Berlin", VISION[0], TEXT, url) == []


def _load_script():
    spec = importlib.util.spec_from_file_location("fix1227", "scripts/fix_places_hir1227.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _places(conn, job_id, table="job_place"):
    return {r[0] for r in conn.execute(f"SELECT place FROM {table} WHERE job_id=?", (job_id,))}


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    # 9000 reads like 4622 but is not named
    for job_id, (title, text, url) in [*JOBS, (9000, VISION)]:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " first_seen, last_seen)"
            " VALUES (?,'Wirtgen GmbH',?,'x','Berlin','Berlin',?,'2026-12-19','2026-12-19')",
            (job_id, title, text),
        )
        c.execute(
            "INSERT INTO job_source (job_id, source, url, first_seen, last_seen)"
            " VALUES (?,'url',?,'2026-12-19','2026-12-19')",
            (job_id, url),
        )
        c.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?,'Berlin')", (job_id,))
    c.commit()
    return c


def test_dry_run_changes_nothing(conn):
    lines = _load_script().fix(conn, commit=False)
    assert lines[-1] == "0 places added, 2 places taken off"
    assert not any("skipped" in line for line in lines)
    assert all(_places(conn, i) == {"Berlin"} for i, _ in JOBS)
    assert conn.execute("SELECT count(*) FROM job_place_removed").fetchone()[0] == 0


def test_apply_takes_berlin_off_the_two_jobs_and_nothing_else(conn):
    _load_script().fix(conn, commit=True)
    for job_id, _ in JOBS:
        assert _places(conn, job_id) == set()
        assert _places(conn, job_id, "job_place_removed") == {"Berlin"}
        assert conn.execute("SELECT city FROM job WHERE id=?", (job_id,)).fetchone()[0] is None
    assert _places(conn, 9000) == {"Berlin"}
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 3
    for (reason,) in conn.execute("SELECT reason FROM job_place_removed").fetchall():
        assert "HIR-1227" in reason
    assert _load_script().fix(conn, commit=True)[-1] == "0 places added, 0 places taken off"


def test_the_next_collection_does_not_undo_the_repair(conn):
    _load_script().fix(conn, commit=True)
    for job_id, (title, text, url) in JOBS:
        posting = Posting(
            source="url",
            source_job_id=None,
            company="Wirtgen GmbH",
            title=title,
            url=url,
            location_raw="Berlin",
            description_text=text,
        )
        _add_places(conn, job_id, posting)
        assert _places(conn, job_id) == set()


def test_a_job_whose_text_changed_is_skipped(conn):
    conn.execute("UPDATE job SET description_text='Work in Berlin.' WHERE id=4622")
    conn.commit()
    lines = _load_script().fix(conn, commit=True)
    assert any(line.startswith("job 4622: skipped, its stored text") for line in lines)
    assert _places(conn, 4622) == {"Berlin"}


def test_the_repair_workflow_accepts_the_script():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir1227.py") is None
