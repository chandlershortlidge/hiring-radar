"""scripts/merge_pairs_hir1215.py (HIR-1215): Axon's summary 1542 and BaFin's blurb 2634 fold
into the full postings they repeat, leave every chart window, never reopen BaFin's closed
posting, and a pair that no longer reads like one opening is left alone."""

from datetime import datetime, timedelta, timezone

import pytest

from app import db, invariants, queries
from app.ingest import now_iso
from scripts import merge_pairs_hir1215 as script
from scripts import repair_guard

COPIES = {1542: 1386, 2634: 3989}
# Axon's other sensor-fusion job: same employer and city, a different opening.
PERCEPTION = 1382
BAFIN = "Bundesanstalt für Finanzdienstleistungsaufsicht"


def _stamp(days_ago):
    t = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


NOW = _stamp(0)

# Shortened from the stored texts the HIR-1184 check printed on 2026-12-19.
AXON_FULL = (
    "Join Axon and be a Force for Good. As an Senior Machine Learning Engineer II focused on"
    " Sensor Fusion & Tracking, you will research, design, and validate advanced estimation and"
    " probabilistic models. This role offers the opportunity to translate cutting-edge theory"
    " into deployed systems that support critical safety missions worldwide. Partner closely"
    " with software engineers. 8+ years of experience. Python, PyTorch, TensorFlow."
)
AXON_SUMMARY = (
    "Axon in Seattle seeks an Applied ML Scientist/Engineer focusing on sensor fusion and"
    " tracking to design and validate estimation models for real-time safety missions. You will"
    " translate theory into deployed systems, collaborating with software engineers. The role"
    " requires 8+ years in ML, strong Python and PyTorch/TensorFlow skills."
)
PERCEPTION_TEXT = (
    "Perception Engineer at Axon: sensor fusion for drones, translating research into deployed"
    " systems with the software team."
)
BAFIN_FULL = (
    "Als Bundesanstalt für Finanzdienstleistungsaufsicht (Bafin) setzen wir uns jeden Tag für"
    " ein stabiles Finanzsystem ein. Wir suchen eine*n AI Engineer (w/m/d) für den Bereich"
    " Künstliche Intelligenz. Sie konzipieren und entwickeln KI-gestützte Anwendungen von der"
    " fachlichen Anforderung bis zur technischen Umsetzung (Python, FastAPI)."
)
BAFIN_BLURB = (
    "AI Engineer (w/m/d) - Frankfurt at Bundesanstalt für Finanzdienstleistungsaufsicht (Bafin)"
    " in Frankfurt (DE). Tech stack: AI, API, CI/CD, FastAPI, Git, LLM, Python."
)


def _job(c, job_id, company, title, text, place, links):
    """links: (source, url, first days ago, last days ago); the job's window covers them."""
    first = min(_stamp(f) for _, _, f, _ in links)
    last = max(_stamp(seen) for _, _, _, seen in links)
    c.execute(
        "INSERT INTO job (id, company, title, title_key, description_text, first_seen, last_seen)"
        " VALUES (?, ?, ?, 'x', ?, ?, ?)",
        (job_id, company, title, text, first, last),
    )
    for n, (source, url, f, seen) in enumerate(links):
        c.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (job_id, source, f"{job_id}-{n}", url, _stamp(f), _stamp(seen)),
        )
    c.execute("INSERT INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place))
    c.execute(
        "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text, taxonomy_version,"
        " extractor_version) VALUES (?, ?, 'required', 'x', 3, 'v1')",
        (job_id, f"skill{job_id}"),
    )


def _build(tmp_path, monkeypatch, without=()):
    path = tmp_path / "r.db"
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    c = db.connect(str(path))
    db.migrate(c)
    jobs = [
        (
            1386,
            "Axon",
            "Sr Machine Learning Engineer II",
            AXON_FULL,
            "Seattle",
            [
                ("greenhouse", "https://gh/axon/1386", 29, 0),
                ("jsearch", "https://jobleads/sr-ml-engineer-ii", 28, 21),
                ("jsearch", "https://jobleads/senior-ml-engineer-tracking-sensor-fusion", 5, 5),
            ],
        ),
        (
            1542,
            "Axon",
            "Senior ML Engineer: Sensor Fusion & Tracking",
            AXON_SUMMARY,
            "Seattle",
            [("jsearch", "https://jobleads/senior-ml-engineer-sensor-fusion-tracking", 29, 29)],
        ),
        (
            PERCEPTION,
            "Axon",
            "Perception Engineer",
            PERCEPTION_TEXT,
            "Seattle",
            [("greenhouse", "https://gh/axon/1382", 29, 0)],
        ),
        (
            3989,
            BAFIN,
            "AI Engineer (w/m/d) für den Bereich Künstliche Intelligenz",
            BAFIN_FULL,
            "Frankfurt",
            [
                ("arbeitsagentur", "https://arbeitsagentur/14089-01521568-S", 20, 3),
                ("jsearch", "https://jobvector/ai-engineer", 18, 16),
            ],
        ),
        (
            2634,
            f"{BAFIN} (Bafin)",
            "AI Engineer (w/m/d)",
            BAFIN_BLURB,
            "Frankfurt",
            [("jsearch", "https://visaspaths/ai-engineer-w-m-d-fran", 20, 19)],
        ),
    ]
    for job in jobs:
        if job[0] not in without:
            _job(c, *job)
    # The daily link check found BaFin's posting gone after its last sighting: closed.
    if 3989 not in without:
        c.execute(
            "INSERT INTO posting_check VALUES (3989, 'https://arbeitsagentur/x', ?, 'gone',"
            " 'status 404', ?)",
            (_stamp(2), _stamp(2)),
        )
    c.commit()
    c.close()
    return path


@pytest.fixture
def path(tmp_path, monkeypatch):
    return _build(tmp_path, monkeypatch)


def _sql(path, sql, *args):
    c = db.connect(str(path))
    rows = [tuple(r) for r in c.execute(sql, args)]
    c.commit()
    c.close()
    return rows


def _rows_of(path, ids):
    marks = ",".join("?" * len(ids))
    tables = ("job_source", "job_place", "job_place_removed", "posting_check", "skill_mention")
    return [_sql(path, f"SELECT * FROM job WHERE id IN ({marks}) ORDER BY id", *ids)] + [
        _sql(path, f"SELECT * FROM {t} WHERE job_id IN ({marks}) ORDER BY 1, 2", *ids)
        for t in tables
    ]


def _all(path):
    return _rows_of(path, [r[0] for r in _sql(path, "SELECT id FROM job")])


def _open_ids(path):
    rule, params = queries.open_clause(now_iso())
    return {r[0] for r in _sql(path, f"SELECT j.id FROM job j WHERE {rule}", *params)}


def _in_window(path, window):
    rule, params = queries.job_set_clause(
        queries.Filters(window=window), now_iso(), include_legacy=True
    )
    return {r[0] for r in _sql(path, f"SELECT j.id FROM job j WHERE {rule}", *params)}


def _apply_link(path, job_id):
    rows = _sql(
        path,
        "SELECT source, url, first_seen, last_seen, folded FROM job_source WHERE job_id = ? ORDER BY id",
        job_id,
    )
    return queries.apply_url(
        [
            dict(zip(("source", "url", "first_seen", "last_seen", "folded"), r, strict=True))
            for r in rows
        ]
    )


def test_the_pairs_are_the_tickets():
    assert {p.copy: p.keep for p in script.PAIRS} == COPIES


def test_the_fixture_starts_as_the_live_site_did(path):
    """Both copies open, Axon's full posting open, BaFin's closed by the link check."""
    assert _open_ids(path) == {1386, 1542, PERCEPTION, 2634}


def test_dry_run_writes_nothing(path, capsys):
    before = _all(path)
    script.main([])
    assert "dry run: 2 of 2 copies would be folded, nothing written" in capsys.readouterr().out
    assert _all(path) == before


def test_apply_folds_both_copies_and_no_row_is_lost(path, capsys):
    jobs = _sql(path, "SELECT count(*) FROM job")
    perception = _rows_of(path, (PERCEPTION,))
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "applied: 2 of 2 copies folded" in out
    assert "#1386 open before, open after" in out
    assert "#3989 closed before, closed after" in out
    assert "open jobs: 4 before, 2 after" in out
    assert _sql(path, "SELECT count(*) FROM job") == jobs
    retired = _sql(path, "SELECT id, duplicate_of FROM job WHERE duplicate_of IS NOT NULL")
    assert dict(retired) == COPIES
    assert _rows_of(path, (PERCEPTION,)) == perception
    for keep in COPIES.values():  # the kept job's own reading, whole
        skills = _sql(path, "SELECT skill_id FROM skill_mention WHERE job_id = ?", keep)
        assert skills == [(f"skill{keep}",)]


@pytest.mark.parametrize("window", queries.WINDOWS)
def test_neither_copy_counts_in_any_window_afterwards(path, window):
    before = _in_window(path, window)
    script.main(["--apply"])
    after = _in_window(path, window)
    assert not set(COPIES) & after
    assert after == before - set(COPIES)
    if window == "all":
        assert set(COPIES) <= before  # so the window really held them first


def test_bafins_closed_posting_stays_closed_and_axons_stays_open(path):
    script.main(["--apply"])
    assert _open_ids(path) == {1386, PERCEPTION}


def test_the_kept_jobs_own_link_stays_the_apply_link(path):
    script.main(["--apply"])
    assert _apply_link(path, 1386) == "https://gh/axon/1386"
    assert _apply_link(path, 3989) == "https://arbeitsagentur/14089-01521568-S"
    c = db.connect(str(path))
    assert invariants.window_misses_sightings(c) == []
    c.close()


def test_a_second_run_changes_nothing(path, capsys):
    script.main(["--apply"])
    before = _all(path)
    capsys.readouterr()
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "already one job (#2634 is retired into #3989)" in out
    assert "applied: 0 of 2" in out
    assert _all(path) == before


def test_a_copy_seen_after_the_dead_link_would_reopen_bafin_so_it_is_skipped(path, capsys):
    """The fold widens the kept job's seen window; past the link check's verdict, that reopens
    it. The pair is then left whole and Axon still folds."""
    _sql(path, "UPDATE job SET last_seen = ? WHERE id = 2634", NOW)
    _sql(path, "UPDATE job_source SET last_seen = ? WHERE job_id = 2634", NOW)
    before = _rows_of(path, (2634, 3989))
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "#2634 -> #3989: skipped, #3989 is closed and would be open again afterwards" in out
    assert "applied: 1 of 2 copies folded" in out
    assert _rows_of(path, (2634, 3989)) == before


def test_a_dead_link_on_the_copy_would_close_axon_so_it_is_skipped(path, capsys):
    """The link check's verdict on the copy moves over with it; dated after Axon's last
    sighting, it would close Axon's open posting. The pair is then left whole and BaFin still
    folds."""
    _sql(
        path,
        "INSERT INTO posting_check VALUES (1542, 'https://jobleads/x', ?, 'gone', 'status 404', ?)",
        _stamp(0),
        _stamp(0),
    )
    before = _rows_of(path, (1542, 1386))
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "#1542 -> #1386: skipped, #1386 is open and would be closed afterwards" in out
    assert "applied: 1 of 2 copies folded" in out
    assert _rows_of(path, (1542, 1386)) == before
    assert _sql(path, "SELECT duplicate_of FROM job WHERE id = 2634") == [(3989,)]


REMOVED = "INSERT INTO job_place_removed VALUES (?, 'Seattle', '2026-12-16T00:00:00Z', 'x')"


@pytest.mark.parametrize(
    "change, args, reason",
    [
        ("UPDATE job SET company = 'Acme' WHERE id = 1542", (), "#1542 is now listed under Acme"),
        ("UPDATE job SET company = 'Acme' WHERE id = 1386", (), "#1386 is now listed under Acme"),
        (
            "UPDATE job_place SET place = 'Berlin' WHERE job_id = 1542",
            (),
            "#1542 is not posted for Seattle",
        ),
        (
            "UPDATE job_place SET place = 'Berlin' WHERE job_id = 1386",
            (),
            "#1386 is not posted for Seattle",
        ),
        (
            "UPDATE job SET title = 'Senior ML Engineer' WHERE id = 1542",
            (),
            "#1542's title 'Senior ML Engineer' does not say 'Sensor Fusion'",
        ),
        (
            "UPDATE job SET description_text = ? WHERE id = 1386",
            (AXON_FULL.replace("Sensor Fusion", "Perception"),),
            "#1386 does not say 'Sensor Fusion' in its title or text",
        ),
        (
            "UPDATE job SET description_text = ? WHERE id = 1542",
            (AXON_SUMMARY.replace("deployed systems", "products"),),
            "#1542's text does not say 'deployed systems'",
        ),
        ("UPDATE job SET duplicate_of = 1382 WHERE id = 1386", (), "already retired into #1382"),
        ("UPDATE job_source SET url = NULL WHERE job_id = 1386", (), "#1386 has no link"),
        (REMOVED, (1386,), "['Seattle'] was taken off #1386 but is still on #1542"),
        (REMOVED, (1542,), "['Seattle'] was taken off #1542 but is still on #1386"),
    ],
)
def test_a_pair_in_doubt_is_skipped_whole_and_the_other_still_folds(
    path, capsys, change, args, reason
):
    _sql(path, change, *args)
    before = _rows_of(path, (1542, 1386))
    script.main(["--apply"])
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if x.startswith("#1542"))
    assert "skipped" in line and reason in line
    assert _rows_of(path, (1542, 1386)) == before
    assert "applied: 1 of 2 copies folded" in out


def test_the_bafin_blurb_must_name_fastapi(path, capsys):
    _sql(path, "UPDATE job SET description_text = 'AI Engineer in Frankfurt.' WHERE id = 2634")
    script.main([])
    assert "#2634 -> #3989: skipped, #2634's text does not say 'FastAPI'" in capsys.readouterr().out


def test_a_job_missing_from_the_database_is_skipped(tmp_path, monkeypatch, capsys):
    _build(tmp_path, monkeypatch, without=(1542,))
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "#1542 -> #1386: skipped, job #1542 is not in the database" in out
    assert "applied: 1 of 2 copies folded" in out


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("merge_pairs_hir1215.py") is None
