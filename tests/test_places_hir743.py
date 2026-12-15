"""HIR-743: Remote (EU) on jobs that require set office time or are tied to the US or UK, and
cities a posting names as "based in A, B, or C" or in a US pay line per city. Found in the
10 Dec 2026 audit.

One test per job the ticket named, with each posting's own wording cut to the lines that
decide its place. The repair tests run the stored-job fix on a scratch database.
"""

import importlib.util

import pytest

from app import db, geo
from app.ingest import _add_places
from app.sources import Posting

R = geo.REMOTE_EU

# --- the place reader: office time --------------------------------------------------------

PASSION_389 = (
    "Job-Nr: 2684753GS Einsatzort: Berlin\n"
    "Unser Mandant ist die Management-, Fach- und Technologieberatung für Deutschlands führende "
    "Banken und Fondsgesellschaften in Frankfurt am Main. Es gilt ein hybrides Arbeitsmodell. "
    "50% der Arbeitszeit kann man remote vom Homeoffice aus arbeiten. Die anderen 50% sollte "
    "man in der Zentrale in Frankfurt am Main bzw. beim Kunden vornehmlich im Rhein/Main Gebiet "
    "sein.\n• 50% remote arbeiten, 30+ Urlaubstage, Sabbatical- und Workation-Möglichkeiten"
)
BAFIN_2638 = (
    "Gleitzeit mit Freizeitausgleich, Möglichkeit zur Teilzeit) Mobiles Arbeiten mit grds. 40% "
    "Mindest-Präsenz im Büro Umfangreiche Sozialleistungen und Benefits"
)
GRABARZ_875 = (
    "Wir suchen eine:n (Senior) AI-Engineer / Creative Technologist (all genders) für unser "
    "Team in Hamburg, Berlin oder remote.\n"
    "• Flexibilität pur: Vertrauensurlaub und hybrides Arbeiten (50 % Büro für den "
    "Teamspirit, 50 % Remote für den Fokus)\n• Workation: Bis zu 28 Tage im Jahr EU-weit arbeiten"
)
QUBIT_2723 = (
    "Remote-Anteil: 60–80 %\n\n-\nPräsenz: In der Regel ein Tag pro Woche im Raum Bern\n\n"
    "Find more English Speaking Jobs in Switzerland on Arbeitnow"
)
BD_1073 = (
    "Join us and enjoy a culture where face-to-face collaboration supports your learning.\n\n"
    "Primary Work Location\nDEU Heidelberg - Tullastrasse\n\nAdditional Locations\n\n"
    "Salary Range Information\n€53,200.00 - €81,100.00 EUR Annual"
)


@pytest.mark.parametrize(
    "loc, title, text",
    [
        ("Remote", "Senior AI / ML Engineer (w/m/d)", PASSION_389),
        ("Remote (Germany)", "AI Engineer (w/m/d)", BAFIN_2638),
        ("Remote", "(Senior) AI Engineer / (Senior) Creative Technologist", GRABARZ_875),
        ("Remote", "Senior AI Engineer Kunden-Service", QUBIT_2723),
        ("Remote", "Junior Software Developer AI & Digital Solutions", BD_1073),
    ],
    ids=["389", "2638", "875", "2723", "1073"],
)
def test_required_office_time_is_not_remote_eu(loc, title, text):
    assert geo.is_remote_eu(loc, title, text) is False
    assert R not in geo.places_of(loc, title, text)


def test_389_keeps_its_berlin_place_of_work():
    assert geo.places_of("Berlin", "Senior AI / ML Engineer (w/m/d)", PASSION_389) == ["Berlin"]


def test_875_keeps_both_its_cities():
    assert geo.places_of("Hamburg", "AI Engineer", GRABARZ_875) == ["Berlin", "Hamburg"]


@pytest.mark.parametrize(
    "text",
    [
        "Fully remote across Europe. We pay for your home office setup.",
        "Remote across the EU, with a budget for your Home-Office.",
        "Remote (EU). 100% Homeoffice möglich, Büro in Berlin optional.",
        "Remote within Europe; you can work from our Berlin office 2 days a week if you like.",
        "Remote across Europe. Up to 2 days per week in the office, if you want.",
        "Remote in Europe; willingness to travel 20% to client offices.",
        "Fully remote team across Europe, with an optional on-site week each quarter.",
        "We are a 100% remote team across Europe; no office required.",
        "100% Remote oder im Büro in Berlin – du entscheidest.",
        "Work 100% remote or from our office in Berlin.",
    ],
)
def test_a_remote_europe_role_that_mentions_an_office_keeps_remote_eu(text):
    assert geo.required_office_time(text) is False
    assert geo.is_remote_eu("Remote (Europe)", "AI Engineer", text) is True
    # A remote posting that names its own office in a tracked city ("from our office in
    # Berlin") counts under that city instead (HIR-534); every other one is Remote (EU).
    own = geo.office_city(text)
    assert geo.places_of("Remote (Europe)", "AI Engineer", text) == ([own] if own else [R])


# --- the place reader: tied to the US or UK -----------------------------------------------

EGEN_695 = (
    "Our AI Practice comprises roughly 78 top-tier engineers across North America, Europe, and "
    "India, delivering cutting-edge AI and machine learning solutions for global enterprise "
    "clients.\nBenefits\n- Paid Holidays - Sick Leave - Parental Leave - 401 (k) Employer Match"
)
CIRCUITHUB_3782 = (
    "Pay\n\nUK £80k–£125k · US $125k–$250k, depending on experience, plus equity.\n\n"
    "Compensation: £80K – £125K • Offers Equity • Multiple Ranges\n\n"
    "Find more English Speaking Jobs in Germany on Arbeitnow"
)
FAL_1588 = (
    "We are a small team moving fast.\n\n-\nWe offer relocation assistance to San Francisco.\n\n"
    "-\nHealth, dental, and vision insurance (US)\n\n"
    "Find more English Speaking Jobs in Germany on Arbeitnow"
)


@pytest.mark.parametrize(
    "title, text",
    [
        ("Director of Engineering, Artificial Intelligence (AI)", EGEN_695),
        ("Software Engineer, Applied AI", CIRCUITHUB_3782),
        ("AI Fabric Architect", FAL_1588),
    ],
    ids=["695", "3782", "1588"],
)
def test_us_or_uk_only_remote_is_not_remote_eu(title, text):
    assert geo.places_of("Remote", title, text) == []


@pytest.mark.parametrize(
    "text",
    [
        # A hiring sentence that names Europe beside the US is open to the EU.
        "We hire remotely across North America and Europe. 401(k) match for US employees.",
        # Pay in euros is pay for Europe.
        "UK: £80k–£125k · EU: €90k–€140k.\n\nFind Jobs in Germany on Arbeitnow",
        # Relocation to a European city says nothing about the US.
        "Remote across Europe; relocation assistance to Berlin if you want it.",
    ],
)
def test_us_or_uk_wording_beside_europe_for_the_hire_keeps_remote_eu(text):
    assert geo.places_of("Remote", "AI Engineer", text) == [R]


# --- the place reader: cities named in the text -------------------------------------------

MEDWING_1028 = (
    "This role requires 2 days per week in the office and is based in Munich, Berlin, or "
    "Dublin.\n\nWho will thrive here"
)
CAPITAL_ONE_3718 = (
    "The minimum and maximum full-time annual salaries for this role are listed below, by "
    "location. McLean, VA: $269,100 - $307,200 for Director, Machine Learning Engineer New "
    "York, NY: $293,600 - $335,100 for Director, Machine Learning Engineer San Francisco, CA: "
    "$293,600 - $335,100 for Director, Machine Learning Engineer San Jose, CA: $293,600 - "
    "$335,100 for Director, Machine Learning Engineer  Candidates hired to work in other "
    "locations will be subject to the pay range associated with that location."
)
CAPITAL_ONE_3768 = (
    "Cambridge, MA: $197,300 - $225,100 for AI Engineer 4McLean, VA: $197,300 - $225,100 for "
    "AI Engineer 4\n\nNew York, NY: $215,200 - $245,600 for AI Engineer 4\n\nSan Jose, CA: "
    "$215,200 - $245,600 for AI Engineer 4"
)


def test_1028_based_in_a_list_of_cities_counts_under_each():
    places = geo.places_of("Berlin", "Senior Software Engineer (d/f/m) - Internal AI", MEDWING_1028)
    assert places == ["Berlin", "Munich"]


def test_based_in_reads_only_the_list_right_after_it():
    text = "The role is based in London, working closely with our team in Berlin."
    assert geo.work_cities(text) == ["London"]


def test_a_company_based_in_a_city_is_not_a_place_of_the_role():
    text = "Acme is based in Munich and builds agents for banks."
    assert geo.places_of("Berlin", "AI Engineer", text) == ["Berlin"]


def test_3718_us_pay_lines_per_city_are_places_of_the_role():
    places = geo.places_of("New York, NY", "Director, Machine Learning Engineer", CAPITAL_ONE_3718)
    assert places == ["San Francisco", "New York", "San Jose"]


def test_3768_cambridge_ma_pay_line_is_boston():
    assert geo.pay_line_cities(CAPITAL_ONE_3768) == ["New York", "Boston", "San Jose"]


def test_a_pay_line_in_a_remote_posting_adds_no_city():
    text = "Remote (US). San Francisco, CA: $200,000 - $250,000."
    assert geo.places_of("Remote; United States", "AI Engineer", text) == []


# --- the stored-job repair ----------------------------------------------------------------


def _load_script():
    spec = importlib.util.spec_from_file_location("fix743", "scripts/fix_places_hir743.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _pay(cities):
    return "\n\n".join(f"{c}: $215,200 - $245,600 for AI Engineer 4" for c in cities)


# (id, title, text, places today)
JOBS = [
    (389, "Senior AI / ML Engineer (w/m/d)", PASSION_389, ["Berlin", R]),
    (2638, "AI Engineer (w/m/d)", BAFIN_2638, ["Frankfurt", R]),
    (875, "(Senior) AI Engineer", GRABARZ_875, ["Berlin", "Hamburg", R]),
    (695, "Director of Engineering, Artificial Intelligence (AI)", EGEN_695, [R]),
    (3782, "Software Engineer, Applied AI", CIRCUITHUB_3782, [R]),
    (1028, "Senior Software Engineer (d/f/m) - Internal AI", MEDWING_1028, ["Berlin"]),
    (3718, "Director, Machine Learning Engineer", CAPITAL_ONE_3718, ["New York"]),
    (3768, "AI Engineer 4", CAPITAL_ONE_3768, ["San Jose"]),
    (
        3612,
        "Sr. Staff AI Engineer",
        _pay(["Cambridge, MA", "McLean, VA", "New York, NY", "San Francisco, CA", "San Jose, CA"]),
        ["New York"],
    ),
    (
        3480,
        "AI Engineer 4",
        _pay(["Cambridge, MA", "McLean, VA", "New York, NY", "San Francisco, CA", "San Jose, CA"]),
        ["New York"],
    ),
    (
        3264,
        "Machine Learning Engineer 4",
        _pay(["New York, NY", "San Francisco, CA"]),
        ["San Francisco"],
    ),  # fmt: skip
    (
        2755,
        "Full Stack Engineer 5",
        _pay(["New York, NY", "San Francisco, CA", "San Jose, CA"]),
        ["San Francisco"],
    ),  # fmt: skip
    (
        972,
        "AI Engineer 5",
        _pay(["Cambridge, MA", "New York, NY", "San Francisco, CA", "San Jose, CA"]),
        ["San Francisco", "New York", "San Jose"],
    ),
]
AFTER = {
    389: {"Berlin"},
    2638: {"Frankfurt"},
    875: {"Berlin", "Hamburg"},
    695: set(),
    3782: set(),
    1028: {"Berlin", "Munich"},
    3718: {"New York", "San Francisco", "San Jose"},
    3768: {"San Jose", "Boston", "New York"},
    3612: {"New York", "Boston", "San Francisco", "San Jose"},
    3480: {"New York", "Boston", "San Francisco", "San Jose"},
    3264: {"San Francisco", "New York"},
    2755: {"San Francisco", "New York", "San Jose"},
    972: {"San Francisco", "New York", "San Jose", "Boston"},
}


def _places_of_job(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


def _add_job(conn, job_id, title, text, places):
    row = {
        "id": job_id,
        "company": "C",
        "title": title,
        "location_raw": places[0] if places else None,
        "description_text": text,
        "city": places[0] if places else None,
    }
    notnull = [
        r[1] for r in conn.execute("PRAGMA table_info(job)") if r[3] and r[4] is None and not r[5]
    ]
    row.update({c: f"{c}{job_id}" for c in notnull if c not in row})
    conn.execute(
        f"INSERT INTO job ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
        list(row.values()),
    )
    for p in places:
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, p))


@pytest.fixture
def repaired(tmp_path):
    fix = _load_script()
    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    for job in JOBS:
        _add_job(c, *job)
    c.commit()
    return fix, c


def test_repair_dry_run_writes_nothing(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=False)
    assert lines[-1] == "15 places added, 5 places taken off"
    assert all(_places_of_job(conn, j[0]) == set(j[3]) for j in JOBS)
    assert conn.execute("SELECT COUNT(*) FROM job_place_removed").fetchone()[0] == 0


@pytest.mark.parametrize("job", JOBS, ids=[str(j[0]) for j in JOBS])
def test_repair_leaves_each_job_with_its_own_places(repaired, job):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    job_id = job[0]
    after = AFTER[job_id]
    assert _places_of_job(conn, job_id) == after
    city = conn.execute("SELECT city FROM job WHERE id = ?", (job_id,)).fetchone()[0]
    assert (city in after) if after else city is None
    removed = {
        r[0]
        for r in conn.execute("SELECT place FROM job_place_removed WHERE job_id = ?", (job_id,))
    }
    assert removed == set(job[3]) - after


def test_repair_gives_the_evidence_on_every_line(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=False)[:-1]
    assert len(lines) == 20
    assert all(" — text:" in line for line in lines)


def test_repair_skips_a_job_today_s_reader_does_not_agree_with(repaired):
    fix, conn = repaired
    conn.execute("UPDATE job SET description_text = 'Remote across Europe.' WHERE id = 2638")
    conn.execute("UPDATE job SET description_text = 'Based in Berlin.' WHERE id = 1028")
    conn.commit()
    lines = fix.fix(conn, commit=True)
    assert "job 2638: skipped, today's reader does not agree" in lines
    assert "job 1028: skipped, today's reader does not agree" in lines
    assert _places_of_job(conn, 2638) == {"Frankfurt", R}
    assert _places_of_job(conn, 1028) == {"Berlin"}


def test_repair_never_removes_a_job(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == len(JOBS)


def test_repair_twice_changes_nothing_more(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert fix.fix(conn, commit=True) == ["0 places added, 0 places taken off"]


def test_a_later_sighting_does_not_add_remote_eu_back(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    _add_places(conn, 695, Posting("lever", "z", "u", "Egen", "t", "Remote", R))
    assert R not in _places_of_job(conn, 695)


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir743.py") is None
