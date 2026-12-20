"""HIR-1072: job 2631 (SVA) back under Hamburg, which its StudySmarter link names."""

import importlib.util

import pytest

from app import db, geo
from app.ingest import _add_places
from app.sources import Posting

R = geo.REMOTE_EU
TRABAJO = "https://de.trabajo.org/stellenangebot-3289-054cf04c932dc092aa01d5f8e1b0643a"
STUDYSMARTER = (
    "https://talents.studysmarter.de/companies/sva-system-vertrieb-alexander-gmbh/hamburg/"
    "system-engineer-data-science-m-w-d-51170185/"
)
TITLE = "System Engineer – Data Science"
TEXT = (
    "Gute Kommunikationsfähigkeiten sowie Reisebereitschaft innerhalb Deutschlands\n"
    "Flexibilität: Unsere Teams entscheiden sich je nach Aufgabengebiet, welche Aufteilung "
    "zwischen mobilem Arbeiten und Präsenz vor Ort sinnvoll ist."
)
LOCATION = "Hamburg     •  über Trabajo.org"


def _load_script():
    spec = importlib.util.spec_from_file_location("fix1072", "scripts/fix_places_hir1072.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _places(conn, job_id, table="job_place"):
    return {r[0] for r in conn.execute(f"SELECT place FROM {table} WHERE job_id=?", (job_id,))}


def _job(c, job_id, links):
    c.execute(
        "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
        " first_seen, last_seen) VALUES (?,'SVA',?,'x',NULL,?,?,'2026-12-01','2026-12-17')",
        (job_id, TITLE, LOCATION, TEXT),
    )
    for url in links:
        c.execute(
            "INSERT INTO job_source (job_id, source, url, first_seen, last_seen)"
            " VALUES (?,'jsearch',?,'2026-12-01','2026-12-17')",
            (job_id, url),
        )
    # As live on 18 Dec: no place left, Hamburg (8 Dec) and Remote (EU) (17 Dec) taken off.
    for place, why in (("Hamburg", "HIR-700 never named"), (R, "HIR-1000 text")):
        c.execute(
            "INSERT INTO job_place_removed (job_id, place, removed_at, reason)"
            " VALUES (?,?,'2026-12-08T00:00:00Z',?)",
            (job_id, place, why),
        )


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    _job(c, 2631, [TRABAJO, STUDYSMARTER])
    _job(c, 9000, [TRABAJO, STUDYSMARTER])  # reads like 2631 but is not named
    c.commit()
    return c


def test_the_studysmarter_link_names_hamburg_and_the_trabajo_link_does_not():
    assert geo.unnamed_cities(["Hamburg"], TITLE, TEXT, [STUDYSMARTER]) == []
    assert geo.unnamed_cities(["Hamburg"], TITLE, TEXT, [TRABAJO]) == ["Hamburg"]


def test_dry_run_changes_nothing(conn):
    lines = _load_script().fix(conn, commit=False)
    assert lines[-1] == "1 places added"
    assert _places(conn, 2631) == set()
    assert conn.execute("SELECT city FROM job WHERE id=2631").fetchone()[0] is None


def test_apply_puts_2631_under_hamburg_only(conn):
    lines = _load_script().fix(conn, commit=True)
    assert any("does not name Hamburg" in line and "trabajo" in line for line in lines)
    named = "job 2631: 'Hamburg' named by its link https://talents."
    assert any(line.startswith(named) for line in lines)
    assert _places(conn, 2631) == {"Hamburg"}
    assert conn.execute("SELECT city FROM job WHERE id=2631").fetchone()[0] == "Hamburg"
    assert _places(conn, 9000) == set()
    assert _load_script().fix(conn, commit=True)[-1] == "0 places added"


def test_the_next_collection_keeps_hamburg_and_does_not_bring_remote_back(conn):
    _load_script().fix(conn, commit=True)
    for url in (TRABAJO, STUDYSMARTER):
        _add_places(
            conn,
            2631,
            Posting(
                source="jsearch",
                source_job_id=None,
                company="SVA",
                title=TITLE,
                url=url,
                location_raw=LOCATION,
                description_text=TEXT + " Remote möglich in ganz Europa.",
            ),
        )
    assert _places(conn, 2631) == {"Hamburg"}


def test_a_job_with_no_link_naming_hamburg_is_skipped(tmp_path):
    conn = db.connect(str(tmp_path / "t.db"))
    db.migrate(conn)
    _job(conn, 2631, [TRABAJO])
    conn.commit()
    lines = _load_script().fix(conn, commit=True)
    assert "job 2631: skipped, none of its links names Hamburg" in lines
    assert _places(conn, 2631) == set()


def test_a_job_already_under_another_city_keeps_it_as_its_city(conn):
    conn.execute("UPDATE job SET city='Berlin' WHERE id=2631")
    conn.commit()
    _load_script().fix(conn, commit=True)
    assert _places(conn, 2631) == {"Berlin", "Hamburg"}
    assert conn.execute("SELECT city FROM job WHERE id=2631").fetchone()[0] == "Berlin"


def test_the_repair_workflow_accepts_the_script():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir1072.py") is None
