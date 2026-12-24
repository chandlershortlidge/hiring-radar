"""Tests for scripts/fix_places_hir655.py (HIR-655 additive live place repair)."""

import importlib.util
from pathlib import Path

from app import db, geo
from scripts import repair_guard

ROOT = Path(__file__).resolve().parent.parent

PTA_URL = (
    "https://www.stepstone.de/stellenangebote--"
    "Software-Engineer-AI-driven-Development-Agentic-Coding-m-w-d-"
    "Berlin-Dresden-Duesseldorf-Frankfurt-Hamburg-Karlsruhe-Kassel-"
    "Koeln-Mannheim-Muenchen-u-a-PTA-GmbH--14670162-inline.html"
)
DIDA_URL = (
    "https://www.stepstone.de/stellenangebote--"
    "Solutions-Engineer-Machine-Learning-all-genders-Hybrid-"
    "Berlin-Frankfurt-10827-Berlin-dida-Datenschmiede-GmbH--14768775-inline.html"
)
MAKERSITE_TEXT = "Location: EU\n(Remote)\nBerlin office."


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "fix_places_hir655", ROOT / "scripts" / "fix_places_hir655.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SCRIPT = _load_script()


def _make_db(tmp_path):
    conn = db.connect(str(tmp_path / "r.db"))
    db.migrate(conn)
    return conn


def _insert_job(
    conn,
    job_id,
    company,
    title,
    description_text,
    location_raw="Berlin",
    city="Berlin",
    duplicate_of=None,
    sources=(),
    extra_places=(),
    removed_places=(),
):
    conn.execute(
        "INSERT INTO job (id, company, title, title_key, description_text, location_raw,"
        " city, duplicate_of, first_seen, last_seen)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, '2026-12-01T00:00:00Z', '2026-12-24T00:00:00Z')",
        (
            job_id,
            company,
            title,
            title.lower(),
            description_text,
            location_raw,
            city,
            duplicate_of,
        ),
    )
    for place in extra_places:
        conn.execute(
            "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place)
        )
    for place in removed_places:
        conn.execute(
            "INSERT INTO job_place_removed (job_id, place, removed_at, reason)"
            " VALUES (?, ?, '2026-12-10T00:00:00Z', 'test removal')",
            (job_id, place),
        )
    for idx, (source, url) in enumerate(sources):
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, ?, ?, ?, '2026-12-01T00:00:00Z', '2026-12-24T00:00:00Z')",
            (job_id, source, f"{job_id}-{idx}", url),
        )
    conn.commit()


def _places_of_job(conn, job_id):
    return [
        r[0]
        for r in conn.execute(
            "SELECT place FROM job_place WHERE job_id = ? ORDER BY place", (job_id,)
        )
    ]


def _job_count(conn):
    return conn.execute("SELECT COUNT(*) FROM job").fetchone()[0]


def _seed_all(conn, makersite_already_remote=True):
    _insert_job(
        conn,
        204,
        "PTA",
        "Software Engineer AI-driven Development / Agentic Coding (m/w/d)",
        "Join PTA in Berlin.",
        sources=[("jsearch", PTA_URL)],
    )
    _insert_job(
        conn,
        1118,
        "dida Datenschmiede GmbH",
        "Solutions Engineer – Machine Learning (all genders) – Hybrid, Berlin/Frankfurt",
        "Join dida in Berlin.",
        sources=[("jsearch", DIDA_URL)],
    )
    _insert_job(
        conn,
        1753,
        "Makersite GmbH",
        "Machine Learning Engineer",
        MAKERSITE_TEXT,
        extra_places=[geo.REMOTE_EU] if makersite_already_remote else (),
    )


def test_repair_guard_accepts_script():
    assert repair_guard.check("fix_places_hir655.py") is None


def test_geo_places_of_already_includes_stepstone_and_title_helpers():
    assert geo.stepstone_link_cities(PTA_URL) == ["Berlin", "Hamburg", "Frankfurt", "Munich"]
    assert geo.places_of("Berlin", "Software Engineer (m/w/d)", "Join PTA.", PTA_URL) == [
        "Berlin",
        "Hamburg",
        "Frankfurt",
        "Munich",
    ]
    dida_title = "Solutions Engineer – Machine Learning (all genders) – Hybrid, Berlin/Frankfurt"
    assert geo.title_work_cities(dida_title) == ["Berlin", "Frankfurt"]
    assert geo.stepstone_link_cities(DIDA_URL) == ["Berlin", "Frankfurt"]
    assert geo.places_of("Berlin", dida_title, "Join dida.", DIDA_URL) == ["Berlin", "Frankfurt"]
    assert geo.places_of("Berlin", "ML Engineer", MAKERSITE_TEXT, None) == [
        "Berlin",
        geo.REMOTE_EU,
    ]


def test_apply_adds_missing_places_and_is_idempotent(tmp_path):
    conn = _make_db(tmp_path)
    _seed_all(conn, makersite_already_remote=True)
    jobs_before = _job_count(conn)
    cities_before = {r[0]: r[1] for r in conn.execute("SELECT id, city FROM job ORDER BY id")}

    out1 = SCRIPT.fix(conn, commit=True)
    assert any(line.startswith("found: job 204 ") for line in out1)
    assert any(line.startswith("found: job 1118 ") for line in out1)
    assert any(line.startswith("found: job 1753 ") for line in out1)
    assert "4 places added" in out1

    assert _places_of_job(conn, 204) == ["Berlin", "Frankfurt", "Hamburg", "Munich"]
    assert _places_of_job(conn, 1118) == ["Berlin", "Frankfurt"]
    assert _places_of_job(conn, 1753) == ["Berlin", geo.REMOTE_EU]
    assert _job_count(conn) == jobs_before
    assert {r[0]: r[1] for r in conn.execute("SELECT id, city FROM job ORDER BY id")} == (
        cities_before
    )

    # Second run changes nothing and duplicates nothing.
    out2 = SCRIPT.fix(conn, commit=True)
    assert "0 places added" in out2
    assert _places_of_job(conn, 204) == ["Berlin", "Frankfurt", "Hamburg", "Munich"]
    assert _places_of_job(conn, 1118) == ["Berlin", "Frankfurt"]
    assert _places_of_job(conn, 1753) == ["Berlin", geo.REMOTE_EU]


def test_makersite_gets_remote_eu_when_missing(tmp_path):
    conn = _make_db(tmp_path)
    _seed_all(conn, makersite_already_remote=False)

    out = SCRIPT.fix(conn, commit=True)
    assert "5 places added" in out
    assert _places_of_job(conn, 1753) == ["Berlin", geo.REMOTE_EU]


def test_respects_job_place_removed(tmp_path):
    conn = _make_db(tmp_path)
    _insert_job(
        conn,
        204,
        "PTA",
        "Software Engineer (m/w/d)",
        "Join PTA in Berlin.",
        sources=[("jsearch", PTA_URL)],
        removed_places=["Munich"],
    )
    _insert_job(
        conn,
        1118,
        "dida Datenschmiede GmbH",
        "Solutions Engineer",
        "Join dida.",
        sources=[("jsearch", DIDA_URL)],
        removed_places=["Frankfurt"],
    )
    _insert_job(
        conn,
        1753,
        "Makersite GmbH",
        "ML Engineer",
        MAKERSITE_TEXT,
        removed_places=[geo.REMOTE_EU],
    )

    out = SCRIPT.fix(conn, commit=True)
    assert "2 places added" in out
    assert any("removed on purpose before" in line and "Munich" in line for line in out)
    assert any("removed on purpose before" in line and "Frankfurt" in line for line in out)
    assert any("removed on purpose before" in line and geo.REMOTE_EU in line for line in out)
    assert _places_of_job(conn, 204) == ["Berlin", "Frankfurt", "Hamburg"]
    assert _places_of_job(conn, 1118) == ["Berlin"]
    assert _places_of_job(conn, 1753) == ["Berlin"]


def test_skips_missing_and_retired_duplicates(tmp_path):
    conn = _make_db(tmp_path)
    _insert_job(conn, 999, "Keeper", "Keeper Role", "Keeper text.")
    _insert_job(
        conn,
        204,
        "PTA",
        "Software Engineer (m/w/d)",
        "Join PTA.",
        duplicate_of=999,
        sources=[("jsearch", PTA_URL)],
    )
    # 1118 and 1753 intentionally omitted (missing).

    out = SCRIPT.fix(conn, commit=True)
    assert any("job 204: skipped, it is a retired copy of job 999" in line for line in out)
    assert "job 1118: skipped, not found" in out
    assert "job 1753: skipped, not found" in out
    assert "0 places added" in out
    assert _places_of_job(conn, 204) == ["Berlin"]
    assert _job_count(conn) == 2


def test_dry_run_does_not_persist(tmp_path):
    conn = _make_db(tmp_path)
    _seed_all(conn, makersite_already_remote=False)

    out = SCRIPT.fix(conn, commit=False)
    assert "5 places added" in out
    assert _places_of_job(conn, 204) == ["Berlin"]
    assert _places_of_job(conn, 1118) == ["Berlin"]
    assert _places_of_job(conn, 1753) == ["Berlin"]
    assert _job_count(conn) == 3


def test_does_not_remove_existing_extra_place(tmp_path):
    conn = _make_db(tmp_path)
    _insert_job(
        conn,
        1118,
        "dida Datenschmiede GmbH",
        "Solutions Engineer",
        "Join dida.",
        sources=[("jsearch", DIDA_URL)],
        extra_places=["Amsterdam"],
    )

    out = SCRIPT.fix(conn, commit=True)
    assert "1 places added" in out
    assert _places_of_job(conn, 1118) == ["Amsterdam", "Berlin", "Frankfurt"]


def test_main_cli_dry_run_and_apply(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "cli.db"
    conn = db.connect(str(db_path))
    db.migrate(conn)
    _seed_all(conn, makersite_already_remote=True)
    conn.close()

    monkeypatch.setenv("HIRING_RADAR_DB", str(db_path))
    monkeypatch.setattr("sys.argv", ["fix_places_hir655.py"])
    SCRIPT.main()
    dry_out = capsys.readouterr().out
    assert "[dry run] 4 places added" in dry_out

    check = db.connect(str(db_path))
    assert _places_of_job(check, 204) == ["Berlin"]
    check.close()

    monkeypatch.setattr("sys.argv", ["fix_places_hir655.py", "--apply"])
    SCRIPT.main()
    apply_out = capsys.readouterr().out
    assert "4 places added" in apply_out
    assert "[dry run]" not in apply_out

    check = db.connect(str(db_path))
    assert _places_of_job(check, 204) == ["Berlin", "Frankfurt", "Hamburg", "Munich"]
    assert _places_of_job(check, 1118) == ["Berlin", "Frankfurt"]
    assert _places_of_job(check, 1753) == ["Berlin", geo.REMOTE_EU]
    check.close()
