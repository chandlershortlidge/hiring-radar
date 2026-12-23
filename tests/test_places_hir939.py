"""HIR-939: jobs under a city or Remote (EU) their posting does not give them. The wording is
the stored postings' own."""

import importlib.util

import pytest

from app import db, geo

R = geo.REMOTE_EU
ARBEITNOW = "https://www.arbeitnow.com/jobs/companies/"

ROCKSTAR = (
    "ML Engineer / MLOps – Kubernetes-Betrieb und ML-Modelle in Produktion, Python (m/w/d)",
    "Rockstardevelopers wurde 2015 in Mannheim gegründet und hat Büros in Stuttgart und München. "
    "Wir haben hunderte Projekte umgesetzt.\n\nFind more English Speaking Jobs in Germany on "
    "Arbeitnow",
    ARBEITNOW + "rockstardevelopers-gmbh/ml-engineer-mlops-kubernetes-betrieb-und-ml-modelle-in-"
    "produktion-python-stuttgart-135958",
)
CYBER = (
    "Working Student (m/w/d) – AI Developer",
    "Flexibility: hours that fit around your studies, with hybrid work from Leipzig\n\n"
    "Find Jobs in Germany on Arbeitnow",
    ARBEITNOW + "cyber-insight-gmbh/working-student-ai-developer-berlin-277420",
)
CODE_METAL = (
    "Senior AI Systems Solutions Engineer — Remote or Hybrid",
    "Code Metal is hiring a Solutions Engineer at Senior, Staff, or Principal level to turn "
    "customer opportunities into working technical systems.",
    "https://us.trabajo.org/job-2283-572e10aa7ae4c2a384b1d01b95d15705",
)
COMPASS = (
    "AI ML Engineer",
    "🧭 AI ML Engineer (m/f/d) - Hamburg\n\n📍 Hamburg | 💶 €80,000 - €120,000 | 🌍 Hamburg, "
    "Germany (Remote)\n\n• Relocation support for candidates moving to Hamburg.",
    "https://de.linkedin.com/jobs/view/ai-ml-engineer-at-code-compass-4499168663",
)
PEREGRINE = (
    "Staff Applied AI Engineer, AI Infrastructure",
    "What we look for\n\n• You're based in or near San Francisco, New York, or Washington, DC, "
    "and happy to work from the office.",
    "https://www.indeed.com/viewjob?jk=d2741af02b3ee9ed",
)
BRIDGING = (
    "Senior AI Engineer & Consultant – Agentic Product Development (w|m|d)",
    "Standort(e): Berlin, Frankfurt a.M., Hamburg, Karlsruhe, Köln, Mannheim, München, Nürnberg, "
    "Stuttgart\nArt: Festanstellung, Vollzeit, Teilzeit und mobiles Arbeiten\n\n"
    "- Bis zu 183 Tage aus dem europäischen Ausland arbeiten\n- Mobiles Arbeiten",
    "https://www.arbeitsagentur.de/jobsuche/jobdetail/15835-00090300614001-S",
)
TIDE = (
    "Staff Software Engineer, Agentic Platform",
    "We are hiring across multiple locations\n\nIndia: Hyderabad, Delhi NCR, Bengaluru\n"
    "Europe: London, Serbia, Sofia, Lithuania, Berlin\n\nABOUT THE ROLE",
    ARBEITNOW + "tide/staff-software-engineer-agentic-platform-berlin-386674",
)
FOUR = {"Berlin", "Hamburg", "Frankfurt", "Munich"}

# (id, posting, places stored, places after, places taken off)
JOBS = [
    (4334, ROCKSTAR, {"Berlin", R}, set(), {"Berlin", R}),
    (4326, CYBER, {"Berlin"}, set(), {"Berlin"}),
    (4302, CODE_METAL, {R}, set(), {R}),
    (4343, COMPASS, {R}, {"Hamburg"}, {R}),
    (4276, PEREGRINE, {"New York"}, {"San Francisco", "New York"}, set()),
    (1058, BRIDGING, FOUR | {R}, FOUR, {R}),
    (806, TIDE, {"Berlin"}, {"Berlin", "London"}, set()),
    (807, TIDE, {"Berlin"}, {"Berlin", "London"}, set()),
]


@pytest.mark.parametrize(
    "posting, location, places",
    [
        (ROCKSTAR, "Berlin", set()),
        (ROCKSTAR, "Remote (Germany)", set()),
        (CYBER, "Berlin", set()),
        (CODE_METAL, "Remote", set()),
        (COMPASS, "Germany (Remote)", {"Hamburg"}),
        (PEREGRINE, "New York, NY", {"San Francisco", "New York"}),
        (BRIDGING, "Remote (Germany)", FOUR),
        (TIDE, "Berlin", {"Berlin", "London"}),
    ],
)
def test_a_new_sighting_of_each_job_is_placed_as_its_posting_says(posting, location, places):
    assert set(geo.places_of(location, *posting)) == places


@pytest.mark.parametrize(
    "location, title, text, url, places",
    [
        # The link's town is elsewhere, but the posting names the stored city itself.
        ("Berlin", "AI Engineer", "Arbeite in Berlin.", ROCKSTAR[2], ["Berlin"]),
        # A job in Stuttgart that its own text calls remote is still remote.
        ("Remote (Germany)", "AI Engineer", "Remote in Europe.", ROCKSTAR[2], [R]),
        # A tracked city, or a town name in the middle of the link, says nothing.
        ("Berlin", "AI Engineer", "Python.", ARBEITNOW + "a/ai-engineer-munich-1", ["Berlin"]),
        ("Berlin", "AI Engineer", "Python.", ARBEITNOW + "a/bonn-ai-engineer-berlin-1", ["Berlin"]),
        # Another board's link is not read.
        ("Berlin", "AI Engineer", "Python.", "https://x.de/ai-engineer-stuttgart-1", ["Berlin"]),
        # Hybrid work from the stored city, or from Leipzig beside it.
        ("Berlin", "AI Engineer", "Hybrid work from Berlin.", None, ["Berlin"]),
        ("Berlin", "AI Engineer", "Hybrid work from Leipzig or Berlin.", None, ["Berlin"]),
        # Trabajo's German site is not a US one, and a US city there stays.
        ("Remote", "AI Engineer", "Python.", "https://de.trabajo.org/stellenangebot-1", [R]),
        ("Boston", "AI Engineer", "Python.", "https://us.trabajo.org/job-1", ["Boston"]),
        # A pin before a sentence, or one naming no city of ours, is not the job's city.
        ("Remote", "AI Engineer", "📍 Germany | Remote", None, [R]),
        (
            "Remote, Europe",
            "AI Engineer",
            "📍 We hire remotely across Europe, and meet in Berlin twice a year",
            None,
            [R],
        ),
        # The plural label may be the company's offices.
        ("Remote, Europe", "AI Engineer", "Standorte: Berlin, Hamburg", None, [R]),
        # A condition ("if you are based in …"), not where the hire must live.
        (
            "New York",
            "AI Engineer",
            "If you are based in Boston or San Francisco, CA, the base salary differs.",
            None,
            ["New York"],
        ),
        # HIR-1078 wording 1: Germany-wide remote text on an Arbeitnow untracked-city link
        # gives the four German cities, while bare "mobiles Arbeiten" or no remote wording drops.
        (
            "Remote",
            "AI Engineer",
            "100% mobiles Arbeiten innerhalb Deutschlands.",
            ROCKSTAR[2],
            list(geo.GERMAN_CITIES),
        ),
        (
            "Remote (Germany)",
            "AI Engineer",
            "100% mobiles Arbeiten innerhalb Deutschlands.",
            ROCKSTAR[2],
            list(geo.GERMAN_CITIES),
        ),
        (
            "Remote (Germany)",
            "AI Engineer",
            "Du kannst überall in Deutschland arbeiten.",
            ROCKSTAR[2],
            list(geo.GERMAN_CITIES),
        ),
        (
            "Remote (Germany)",
            "AI Engineer",
            "Wir bieten flexibles Arbeiten und mobiles Arbeiten.",
            ROCKSTAR[2],
            [],
        ),
        (
            "Remote (Germany)",
            "AI Engineer (Germany)",
            "Büros in Stuttgart und München.",
            ROCKSTAR[2],
            [],
        ),
        (
            "Remote (Germany)",
            "AI Engineer (Europe)",
            "100% mobiles Arbeiten innerhalb Deutschlands.",
            ROCKSTAR[2],
            [],
        ),
        (
            "Remote (Germany)",
            "AI Engineer",
            "Dein Wohnsitz muss in Deutschland liegen. Unser Büro ist in Stuttgart.",
            ROCKSTAR[2],
            [],
        ),
        (
            "Remote (Germany)",
            "AI Engineer",
            "We welcome applicants from Germany. Office in Stuttgart.",
            ROCKSTAR[2],
            [],
        ),
        (
            "Remote (Germany)",
            "AI Engineer",
            "We only hire in Germany. Work at our Stuttgart site.",
            ROCKSTAR[2],
            [],
        ),
        (
            "Remote (Germany)",
            "AI Engineer",
            "Wir bieten mobiles Arbeiten innerhalb Deutschlands möglich. Büro in Stuttgart.",
            ROCKSTAR[2],
            [],
        ),
        # HIR-1078 wording 2: conditional "if/whether/when you're based in or near X" adds no city.
        (
            "London",
            "AI Engineer",
            "If you're based in or near San Francisco or New York, you can use our offices.",
            None,
            ["London"],
        ),
        (
            "New York",
            "AI Engineer",
            "If you're based in or near San Francisco, you can work from our office.",
            None,
            ["New York"],
        ),
        (
            "London",
            "AI Engineer",
            "Whether you're based in or near San Francisco or New York, you're welcome to visit.",
            None,
            ["London"],
        ),
        (
            "London",
            "AI Engineer",
            "When you are based in or near San Francisco, you can drop by our hub.",
            None,
            ["London"],
        ),
        # HIR-1078 wording 3: head office beside Remote in pin / Standort: / Location: lines
        # stays Remote (EU), while real workplace cities still match.
        (
            "Remote (Europe)",
            "AI Engineer",
            "📍 Remote (Europe), HQ in Berlin",
            None,
            [R],
        ),
        (
            "Remote (Europe)",
            "AI Engineer",
            "📍 Remote (Europe), HQ in Berlin, Germany",
            None,
            [R],
        ),
        (
            "Remote (Europe)",
            "AI Engineer",
            "Standort: Remote (Europe), Firmensitz in Berlin",
            None,
            [R],
        ),
        (
            "Remote (Europe)",
            "AI Engineer",
            "Location: Remote (Europe), HQ in Berlin",
            None,
            [R],
        ),
        (
            "Remote (Europe)",
            "AI Engineer",
            "Location: Remote (Europe), Hauptsitz in Berlin",
            None,
            [R],
        ),
        (
            "Remote (Europe)",
            "AI Engineer",
            "Location: Remote (Europe) (Headquartered in Berlin)",
            None,
            [R],
        ),
        (
            "London",
            "AI Engineer",
            "Location: Remote (Europe), HQ in Berlin",
            None,
            [R],
        ),
        (
            "London",
            "AI Engineer",
            "Location: HQ in Berlin, Remote (Europe)",
            None,
            [R],
        ),
        (
            "London",
            "AI Engineer",
            "Location: HQ in Berlin (Remote)",
            None,
            [R],
        ),
        (
            "Remote",
            "AI Engineer",
            "Location: HQ in Berlin, Munich",
            None,
            ["Munich"],
        ),
        (
            "Remote",
            "AI Engineer",
            "Standort: Firmensitz Berlin, Hamburg, München",
            None,
            ["Hamburg", "Munich"],
        ),
        (
            "Remote",
            "AI Engineer",
            "Location: Berlin (HQ)",
            None,
            ["Berlin"],
        ),
    ],
)
def test_what_stays(location, title, text, url, places):
    assert geo.places_of(location, title, text, url) == places


def _load_script():
    spec = importlib.util.spec_from_file_location("fix939", "scripts/fix_places_hir939.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _places(conn, job_id, table="job_place"):
    return {r[0] for r in conn.execute(f"SELECT place FROM {table} WHERE job_id=?", (job_id,))}


def _add(conn, job_id, posting, places, location):
    title, text, url = posting
    city = next((c for c in geo.CITIES if c in places), R)
    conn.execute(
        "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
        " first_seen, last_seen) VALUES (?,'Acme',?,'x',?,?,?,'2026-12-16','2026-12-16')",
        (job_id, title, city, location, text),
    )
    conn.execute(
        "INSERT INTO job_source (job_id, source, url, first_seen, last_seen)"
        " VALUES (?,'url',?,'2026-12-16','2026-12-16')",
        (job_id, url),
    )
    for p in places:
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?,?)", (job_id, p))


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    for job_id, posting, before, _, _ in JOBS:
        # A location that says the opposite: the posting's text decides, not the rules.
        _add(c, job_id, posting, before, "; ".join(sorted(before)) + "; Remote, Europe")
    _add(c, 9000, CYBER, {"Berlin"}, "Berlin")  # reads like 4326 but is not named
    c.commit()
    return c


def test_dry_run_changes_nothing(conn):
    lines = _load_script().fix(conn, commit=False)
    assert lines[-1] == "4 places added, 6 places taken off"
    assert not any("skipped" in line for line in lines)
    assert any(line.startswith("found: job 4334 link url " + ARBEITNOW) for line in lines)
    assert all(_places(conn, j[0]) == j[2] for j in JOBS)
    assert conn.execute("SELECT count(*) FROM job_place_removed").fetchone()[0] == 0


def test_apply_gives_each_job_the_tickets_places_and_records_what_it_took_off(conn):
    _load_script().fix(conn, commit=True)
    for job_id, _, _, after, off in JOBS:
        assert _places(conn, job_id) == after, job_id
        assert _places(conn, job_id, "job_place_removed") == off, job_id
        city = conn.execute("SELECT city FROM job WHERE id=?", (job_id,)).fetchone()[0]
        assert city in after or (city is None and not after), job_id
    assert _places(conn, 9000) == {"Berlin"}
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == len(JOBS) + 1
    assert _load_script().fix(conn, commit=True)[-1] == "0 places added, 0 places taken off"


def test_a_job_that_changed_since_is_skipped_with_the_reason(conn):
    conn.execute("UPDATE job SET description_text='Work in Berlin.' WHERE id=4326")
    conn.execute("UPDATE job SET duplicate_of=9000 WHERE id=4343")
    conn.execute("INSERT INTO job_place_removed VALUES (4276,'San Francisco','2026-12-01','x')")
    conn.commit()
    lines = _load_script().fix(conn, commit=True)
    assert "job 4326: skipped, its stored text no longer says 'hybrid work from Leipzig'" in lines
    assert "job 4343: skipped, it is a retired copy of job 9000" in lines
    assert "job 4276: 'San Francisco' not added, an earlier repair took it off" in lines
    assert _places(conn, 4326) == {"Berlin"}
    assert _places(conn, 4343) == {R}
    assert _places(conn, 4276) == {"New York"}


def test_the_repair_workflow_accepts_the_script():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir939.py") is None
