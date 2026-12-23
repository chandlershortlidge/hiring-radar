"""scripts/merge_pairs_hir1228.py (HIR-1228): Capgemini's and United's repeated listings become
one open job each, the Capgemini job shows all four cities, a pair in doubt is left alone, and
Woven by Toyota's two levels stay two jobs."""

from datetime import datetime, timedelta, timezone

import pytest

from app import db, queries
from app.ingest import now_iso
from scripts import merge_pairs_hir1228 as script
from scripts import repair_guard

CAP, UNITED = script.PAIRS
COPIES = {4340: 1089, 4316: 1874}
CITIES = ["Berlin", "Frankfurt", "Hamburg", "Munich"]


def _stamp(days_ago):
    t = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _text(role, job_id, shared, phrase=""):
    """150 words: `shared` of the role's, the rest the job's own, then the phrase."""
    words = [f"{role}word{n}" for n in range(shared)]
    words += [f"job{job_id}own{n}" for n in range(150 - shared)]
    return " ".join([*words, phrase])


# id: company, title, text, places, days since last seen
JOBS = {
    1089: (
        "Capgemini",
        "AI Platform Engineer (w/m/d)",
        _text("cap", 1089, 120, CAP.phrase),
        ("Hamburg", "Frankfurt", "Munich"),
        0,
    ),
    4340: (
        "Capgemini",
        "AI Platform Engineer (w/m/d)",
        _text("cap", 4340, 120, CAP.phrase),
        ("Berlin",),
        0,
    ),
    1874: (
        "United",
        "Forward-Deployed AI Engineer",
        _text("united", 1874, 60, UNITED.phrase),
        ("Chicago",),
        9,
    ),
    4316: (
        "United",
        "Forward Deployed AI Engineer",
        _text("united", 4316, 60, UNITED.phrase),
        ("Chicago",),
        1,
    ),
    # 5+ and 3+ years, nearly the same text: two jobs, never touched.
    3197: ("Woven by Toyota", "ML Engineer", _text("woven", 3197, 148), ("London",), 0),
    4640: ("Woven by Toyota", "ML Engineer", _text("woven", 4640, 148), ("London",), 0),
}


@pytest.fixture
def path(tmp_path, monkeypatch):
    path = tmp_path / "r.db"
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    c = db.connect(str(path))
    db.migrate(c)
    for job_id, (company, title, text, places, seen) in JOBS.items():
        first, last = _stamp(12), _stamp(seen)
        c.execute(
            "INSERT INTO job (id, company, title, title_key, description_text, first_seen,"
            " last_seen) VALUES (?, ?, ?, 'x', ?, ?, ?)",
            (job_id, company, title, text, first, last),
        )
        c.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, 'jsearch', ?, ?, ?, ?)",
            (job_id, str(job_id), f"https://x/{job_id}", first, last),
        )
        for p in places:
            c.execute("INSERT INTO job_place (job_id, place) VALUES (?, ?)", (job_id, p))
        c.execute(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
            " taxonomy_version, extractor_version) VALUES (?, ?, 'required', 'x', 3, 'v1')",
            (job_id, f"skill{job_id}"),
        )
    c.commit()
    c.close()
    return path


def _sql(path, sql, *args):
    c = db.connect(str(path))
    rows = [tuple(r) for r in c.execute(sql, args)]
    c.commit()
    c.close()
    return rows


def _rows_of(path, *ids):
    marks = ",".join("?" * len(ids))
    return [_sql(path, f"SELECT * FROM job WHERE id IN ({marks}) ORDER BY id", *ids)] + [
        _sql(path, f"SELECT * FROM {t} WHERE job_id IN ({marks}) ORDER BY 1, 2", *ids)
        for t in ("job_source", "job_place", "job_place_removed", "skill_mention")
    ]


def _open_ids(path):
    rule, params = queries.open_clause(now_iso())
    return {r[0] for r in _sql(path, f"SELECT j.id FROM job j WHERE {rule}", *params)}


def _apply_link(path, job_id):
    cols = ("source", "url", "first_seen", "last_seen", "folded")
    rows = _sql(
        path, f"SELECT {', '.join(cols)} FROM job_source WHERE job_id = ? ORDER BY id", job_id
    )
    return queries.apply_url([dict(zip(cols, r, strict=True)) for r in rows])


def test_the_pairs_are_the_tickets():
    assert {p.copy: p.keep for p in script.PAIRS} == COPIES


def test_dry_run_writes_nothing(path, capsys):
    before = _rows_of(path, *JOBS)
    script.main([])
    assert "dry run: 2 of 2 copies would be folded, nothing written" in capsys.readouterr().out
    assert _rows_of(path, *JOBS) == before


def test_apply_leaves_one_open_job_per_opening_and_no_row_is_lost(path, capsys):
    script.main(["--apply"])
    assert "applied: 2 of 2 copies folded" in capsys.readouterr().out
    assert _open_ids(path) == {1089, 1874, 3197, 4640}
    assert _sql(path, "SELECT count(*) FROM job") == [(len(JOBS),)]
    retired = _sql(path, "SELECT id, duplicate_of FROM job WHERE duplicate_of IS NOT NULL")
    assert dict(retired) == COPIES
    for keep in COPIES.values():
        assert _apply_link(path, keep) == f"https://x/{keep}"
        skills = _sql(path, "SELECT skill_id FROM skill_mention WHERE job_id = ?", keep)
        assert skills == [(f"skill{keep}",)]


def test_capgemini_shows_all_four_cities(path):
    script.main(["--apply"])
    places = _sql(path, "SELECT place FROM job_place WHERE job_id = 1089 ORDER BY place")
    assert [p for (p,) in places] == CITIES


def test_woven_by_toyotas_two_levels_stay_two_jobs(path):
    before = _rows_of(path, 3197, 4640)
    script.main(["--apply"])
    assert _rows_of(path, 3197, 4640) == before


@pytest.mark.parametrize("renamed", [(1874,), (4316,), (1874, 4316)])
def test_united_folds_under_either_name(path, renamed):
    for job_id in renamed:
        _sql(path, "UPDATE job SET company = 'United Airlines' WHERE id = ?", job_id)
    script.main(["--apply"])
    assert _sql(path, "SELECT duplicate_of FROM job WHERE id = 4316") == [(1874,)]


def test_a_second_run_changes_nothing(path, capsys):
    script.main(["--apply"])
    before = _rows_of(path, *JOBS)
    capsys.readouterr()
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "already one job (#4340 is retired into #1089)" in out
    assert "applied: 0 of 2" in out
    assert _rows_of(path, *JOBS) == before


@pytest.mark.parametrize("pair, other", [(CAP, UNITED), (UNITED, CAP)])
@pytest.mark.parametrize(
    "column, value, reason",
    [
        ("company", "Acme", "is now listed under Acme"),
        ("title", "Data Analyst", "'Data Analyst' does not say"),
        ("description_text", _text("other", 1, 150), "the texts no longer match"),
        ("description_text", None, "the texts do not both say"),
    ],
)
def test_a_pair_in_doubt_is_skipped_whole_and_the_other_still_folds(
    path, capsys, pair, other, column, value, reason
):
    if value is None:  # the same text without the pair's phrase
        value = JOBS[pair.copy][2].replace(pair.phrase, "")
    _sql(path, f"UPDATE job SET {column} = ? WHERE id = ?", value, pair.copy)
    before = _rows_of(path, pair.keep, pair.copy)
    script.main(["--apply"])
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if x.startswith(f"#{pair.copy}"))
    assert "skipped" in line and reason in line
    assert _rows_of(path, pair.keep, pair.copy) == before
    assert _sql(path, "SELECT duplicate_of FROM job WHERE id = ?", other.copy) == [(other.keep,)]


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("merge_pairs_hir1228.py") is None
