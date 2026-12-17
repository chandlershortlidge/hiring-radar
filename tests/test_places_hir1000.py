"""HIR-1000: Berlin jobs open to all of Europe that were missing from Remote (EU), and the
repair of six stored jobs. The wording is the stored postings' own."""

import importlib.util

import pytest

from app import db, geo
from app.ingest import _add_places
from app.sources import Posting

R = geo.REMOTE_EU

RECARE = (
    "Senior AI/ML Engineer (m/w/d)",
    "Location\n\nWe’re a remote team, and the role is fully remote within the European time zone. "
    "We’re hiring in Germany (including Berlin), Austria, Poland, France, Italy, Spain, and "
    "Portugal.\n\nFind more English Speaking Jobs in Germany on Arbeitnow",
    "https://www.arbeitnow.com/jobs/companies/recare-deutschland-gmbh/"
    "remote-senior-ai-ml-engineer-berlin-180648",
)
DOCUSKETCH = (
    "AI ML Engineer",
    "The position will be remote in any location of choice in Europe (outside Russia, Belarus, "
    "and Ukraine). Our headquarters are in Berlin, Germany, with major offices in Belgrade, "
    "Serbia, Lakeland, Florida, and in Canada.",
    "https://www.learn4good.com/jobs/berlin/deutschland/informationstechnik_and_it/5731500269/g/",
)
PRUDENTIA = (
    "Principal AI/ML Engineer",
    "We are open to exceptional talent that is fully remote in the U.S. but have strong "
    "preference towards someone who can come in our Boston, San Francisco or New York City "
    "office twice per week (Tues/Thurs).",
    "https://www.theladders.com/job/principal-ai-ml-engineer-prudentia-sciences-"
    "san-francisco-ca_90328052",
)
SVA = (
    "System Engineer – Data Science",
    "Gute Kommunikationsfähigkeiten sowie Reisebereitschaft innerhalb Deutschlands\n"
    "Flexibilität: Unsere Teams entscheiden sich je nach Aufgabengebiet, welche Aufteilung "
    "zwischen mobilem Arbeiten und Präsenz vor Ort sinnvoll ist.",
    "https://de.trabajo.org/stellenangebot-3289-054cf04c932dc092aa01d5f8e1b0643a",
)
NTT_DATA = (
    "Private AI Architect (w/m/x) - GenAI, LLM & AI Platform Engineering",
    "Deine Benefits\n• Home-Office Möglichkeit sowie Vereinbarung mit Vergütungszuschuss\n"
    "• Remote Work sowie mobiles Arbeiten im EU-Ausland möglich\n"
    "Du verfügst über Deutschkenntnisse auf mindestens C1-Niveau.",
    "https://www.xing.com/jobs/frankfurt-main-private-ai-architect-genai-llm-ai-platform-"
    "engineering-159375509",
)
FAIRPHONE = (
    "Android Full-stack AI Engineer",
    "Location: Amsterdam-based (hybrid) or fully remote within Europe\n\n•\n\n"
    "Hours: 32 to 40 hours per week\n\nHybrid working model: Remote-friendly (work up to 60% "
    "remotely) plus up to €250 toward your home office set-up.",
    "https://nl.indeed.com/viewjob?jk=89b31d0b6a036f35",
)

# (id, posting, places stored, places after, places taken off)
JOBS = [
    (4428, RECARE, {"Berlin"}, {"Berlin", R}, set()),
    (4442, DOCUSKETCH, {"Berlin"}, {"Berlin", R}, set()),
    (4376, PRUDENTIA, {"San Francisco", "Boston"}, {"San Francisco", "Boston", "New York"}, set()),
    (2631, SVA, {R}, set(), {R}),
    (2633, NTT_DATA, {R}, set(), {R}),  # Frankfurt is only in the XING link
    (2274, FAIRPHONE, {"Amsterdam"}, {"Amsterdam", R}, set()),
]


@pytest.mark.parametrize("posting", [RECARE, DOCUSKETCH])
def test_a_role_remote_across_europe_filed_under_berlin_is_remote_eu_too(posting):
    assert geo.places_of("Berlin", *posting) == ["Berlin", R]


def test_2274_a_location_line_offering_the_city_or_remote_in_europe_is_both():
    assert geo.places_of("Amsterdam", *FAIRPHONE) == ["Amsterdam", R]


@pytest.mark.parametrize(
    "text",
    [
        "We are a fully remote company in Europe.",
        "In this role you join our team, fully remote across Europe.",
        "The role is not fully remote within Europe.",
        "The role is fully remote within Germany.",
        "The role is hybrid. Our customers are in Europe.",
        "This position sells remote monitoring in any location in Europe.",
        "The role is fully remote within Europe, with 2 days per week in the office.",
    ],
)
def test_wording_that_does_not_open_the_role_to_europe_keeps_the_city_only(text):
    assert geo.places_of("London", "ML Engineer", text) == ["London"]


def _load_script():
    spec = importlib.util.spec_from_file_location("fix1000", "scripts/fix_places_hir1000.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _places(conn, job_id, table="job_place"):
    return {r[0] for r in conn.execute(f"SELECT place FROM {table} WHERE job_id=?", (job_id,))}


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    rows = [(j, p, before) for j, p, before, _, _ in JOBS]
    rows.append((9000, SVA, {R}))  # reads like 2631 but is not named
    for job_id, (title, text, url), places in rows:
        city = next((x for x in geo.CITIES if x in places), R)
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " first_seen, last_seen) VALUES (?,'Acme',?,'x',?,?,?,'2026-12-17','2026-12-17')",
            (job_id, title, city, "; ".join(sorted(places)), text),
        )
        c.execute(
            "INSERT INTO job_source (job_id, source, url, first_seen, last_seen)"
            " VALUES (?,'url',?,'2026-12-17','2026-12-17')",
            (job_id, url),
        )
        for p in places:
            c.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?,?)", (job_id, p))
    c.commit()
    return c


def test_dry_run_changes_nothing(conn):
    lines = _load_script().fix(conn, commit=False)
    assert lines[-1] == "4 places added, 2 places taken off"
    assert not any("skipped" in line for line in lines)
    assert all(_places(conn, j[0]) == j[2] for j in JOBS)
    assert conn.execute("SELECT count(*) FROM job_place_removed").fetchone()[0] == 0


def test_apply_gives_each_job_its_postings_places_and_leaves_the_rest(conn):
    _load_script().fix(conn, commit=True)
    for job_id, _, _, after, off in JOBS:
        assert _places(conn, job_id) == after, job_id
        assert _places(conn, job_id, "job_place_removed") == off, job_id
    assert _places(conn, 9000) == {R}
    assert conn.execute("SELECT city FROM job WHERE id=2631").fetchone()[0] is None
    for (reason,) in conn.execute("SELECT reason FROM job_place_removed").fetchall():
        assert "HIR-1000" in reason and "HIR-939" not in reason
    assert _load_script().fix(conn, commit=True)[-1] == "0 places added, 0 places taken off"


def test_the_next_collection_does_not_undo_the_repair(conn):
    _load_script().fix(conn, commit=True)
    for job_id, (title, text, url), before, after, _ in JOBS:
        location = "Remote" if before == {R} else "; ".join(sorted(before))
        _add_places(
            conn,
            job_id,
            Posting(
                source="url",
                source_job_id=None,
                company="Acme",
                title=title,
                url=url,
                location_raw=location,
                description_text=text,
            ),
        )
        assert _places(conn, job_id) == after, job_id


def test_a_job_whose_text_changed_is_skipped(conn):
    conn.execute("UPDATE job SET description_text='Work in Berlin.' WHERE id=4428")
    conn.commit()
    lines = _load_script().fix(conn, commit=True)
    assert any(line.startswith("job 4428: skipped, its stored text") for line in lines)
    assert _places(conn, 4428) == {"Berlin"}


def test_the_repair_workflow_accepts_the_script():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir1000.py") is None
