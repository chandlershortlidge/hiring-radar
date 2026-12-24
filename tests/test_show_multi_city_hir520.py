"""Tests for scripts/show_multi_city_hir520.py (HIR-520): read-only live inspection."""

import hashlib
from datetime import datetime, timedelta, timezone

from app import db
from scripts import merge_reviewed, repair_guard
from scripts import show_multi_city_hir520 as script


def _ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _insert_job(
    conn,
    *,
    job_id: int,
    company: str,
    title: str,
    city: str | None,
    location_raw: str | None,
    text: str,
    days: int = 1,
    source: str | None = "jsearch",
    url: str | None = None,
    extra_places: tuple[str, ...] = (),
    removed_places: tuple[tuple[str, str], ...] = (),
    duplicate_of: int | None = None,
):
    conn.execute(
        "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
        " first_seen, last_seen, extracted_version, duplicate_of)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'v-test', ?)",
        (
            job_id,
            company,
            title,
            title.lower(),
            city,
            location_raw,
            text,
            _ago(days + 2),
            _ago(days),
            duplicate_of,
        ),
    )
    for place in extra_places:
        conn.execute(
            "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place)
        )
    for place, reason in removed_places:
        conn.execute(
            "INSERT INTO job_place_removed (job_id, place, removed_at, reason) VALUES (?, ?, ?, ?)",
            (job_id, place, _ago(days), reason),
        )
    if source is not None:
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                job_id,
                source,
                f"src-{job_id}",
                url,
                _ago(days + 2),
                _ago(days),
            ),
        )


def _build(tmp_path, monkeypatch):
    p = tmp_path / "db.sqlite"
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    c = db.connect(str(p))
    db.migrate(c)
    _insert_job(
        c,
        job_id=1026,
        company="Machine Learning Reply",
        title="GenAI Engineer",
        city="Munich",
        location_raw="Munich, Germany",
        text=(
            "Join our AI team to build production GenAI systems.\n"
            + ("We partner with enterprise clients on LLM delivery. " * 12)
            + "\nLocation: Munich or Berlin!\n"
        ),
        days=2,
        source="arbeitnow",
        url="https://www.arbeitnow.com/jobs/ml-reply-1026",
        removed_places=(("Berlin", "manual test note"),),
    )
    _insert_job(
        c,
        job_id=96,
        company="Avanade",
        title="AI Engineer Germany",
        city="Berlin",
        location_raw="Berlin, Germany",
        text="Build AI platforms across Germany.",
        days=90,
        source="jsearch",
        url=None,
    )
    _insert_job(
        c,
        job_id=3216,
        company="REPLY",
        title="Data AI Engineer",
        city="Berlin",
        location_raw="Berlin",
        text="BERLIN, HAMBURG, COLOGNE, MUNICH\n\nWork on data and AI pipelines.",
        days=1,
        source="jsearch",
        url="https://example.com/reply-3216",
    )
    _insert_job(
        c,
        job_id=4001,
        company="Concept Reply",
        title="ML Engineer",
        city="Berlin",
        location_raw="Berlin",
        text="Standorte: Berlin, Munich",
        days=1,
        source="jsearch",
        url="https://example.com/reply-4001",
    )
    _insert_job(
        c,
        job_id=4002,
        company="Avanade GmbH",
        title="Closed AI Role",
        city="Munich",
        location_raw="Munich",
        text="Munich only.",
        days=90,
        source="jsearch",
        url="https://example.com/avanade-4002",
    )
    _insert_job(
        c,
        job_id=4003,
        company="Unrelated Corp",
        title="Engineer",
        city="Berlin",
        location_raw="Berlin",
        text="Not Reply or Avanade.",
        days=1,
        source="jsearch",
        url="https://example.com/unrelated-4003",
    )
    c.commit()
    c.close()
    return p


def test_reports_target_jobs_and_matching_open_jobs_readonly(tmp_path, monkeypatch, capsys):
    p = _build(tmp_path, monkeypatch)
    before = hashlib.sha256(p.read_bytes()).hexdigest()

    assert script.main([]) == 0
    out = capsys.readouterr().out

    assert "== #1026: Machine Learning Reply · GenAI Engineer [open]" in out
    assert "job_place_removed: Berlin" in out
    assert "job_source: arbeitnow id='src-1026'" in out
    assert "url=https://www.arbeitnow.com/jobs/ml-reply-1026" in out
    assert "location/city lines:" in out
    assert "Location: Munich or Berlin!" in out
    assert "geo.places_of(url=https://www.arbeitnow.com/jobs/ml-reply-1026):" in out

    assert "== #96: Avanade · AI Engineer Germany [closed]" in out
    assert "geo.places_of(no url): ['Berlin']" in out
    assert "full: Build AI platforms across Germany." in out

    assert "== #3216: REPLY · Data AI Engineer [open]" in out
    assert "geo.work_cities(text): ['Berlin', 'Hamburg', 'Munich']" in out
    assert (
        "geo.places_of(url=https://example.com/reply-3216): ['Berlin', 'Hamburg', 'Munich']" in out
    )

    assert "matching open Reply/Avanade jobs (excluding targets): 1 shown of 1" in out
    assert "- #4001 [open] Concept Reply · ML Engineer" in out
    assert "#4002" not in out
    assert "#4003" not in out

    assert script.main(["--apply"]) == 0
    assert "nothing to apply" in capsys.readouterr().out
    assert hashlib.sha256(p.read_bytes()).hexdigest() == before


def test_missing_target_and_retired_state(tmp_path, monkeypatch, capsys):
    p = tmp_path / "db.sqlite"
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    c = db.connect(str(p))
    db.migrate(c)
    _insert_job(
        c,
        job_id=96,
        company="Avanade",
        title="AI Engineer Germany",
        city="Berlin",
        location_raw="Berlin",
        text="",
        source=None,
        duplicate_of=50,
    )
    c.commit()
    c.close()

    assert script.main([]) == 0
    out = capsys.readouterr().out
    assert "== #1026: not in the database" in out
    assert "== #3216: not in the database" in out
    assert "== #96: Avanade · AI Engineer Germany [retired into #50]" in out
    assert "job_source: (none)" in out
    assert "text: (empty)" in out


def test_missing_db_exits_2(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HIRING_RADAR_DB", str(tmp_path / "missing.sqlite"))
    assert script.main([]) == 2
    assert "no database" in capsys.readouterr().out


def test_repair_guard_and_path_stops_accept_it():
    assert repair_guard.check("show_multi_city_hir520.py") is None
    assert (
        merge_reviewed.path_stops(
            ["scripts/show_multi_city_hir520.py", "tests/test_show_multi_city_hir520.py"]
        )
        == []
    )
