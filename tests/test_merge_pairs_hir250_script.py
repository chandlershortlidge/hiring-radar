"""scripts/merge_pairs_hir250.py (HIR-250): the five authorized duplicate pairs fold into their
kept jobs by retiring each copy, aggregator job 289 stays untouched, closed jobs stay closed and
open jobs stay open, and any pair in doubt is skipped whole."""

from datetime import datetime, timedelta, timezone

import pytest

from app import db, invariants, queries
from app.ingest import now_iso
from scripts import merge_pairs_hir250 as script
from scripts import repair_guard

COPIES = {357: 167, 908: 813, 799: 378, 293: 228, 1884: 75}
AGGREGATOR = 289  # Caspar Health copy under "Aimlroles" — explicitly out of scope.


def _stamp(days_ago):
    t = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


NOW = _stamp(0)


def _job(c, job_id, company, title, text, place, links):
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
            167,
            "Zeta Global",
            "Senior Data Scientist, Data Cloud Acceleration",
            "Senior Data Scientist at Zeta Global building data cloud models in Python.",
            "Berlin",
            [("greenhouse", "https://gh/zeta/167", 40, 1)],
        ),
        (
            357,
            "zetaglobal",
            "Senior Data Scientist, Data Cloud Acceleration",
            "Senior Data Scientist at Zeta Global building data cloud models in Python.",
            "Berlin",
            [("jsearch", "https://jsearch/zeta/357", 38, 10)],
        ),
        (
            813,
            "Control Risks",
            "AI Engineer",
            "Control Risks is hiring an AI Engineer to build LLM systems in Python.",
            "Berlin",
            [("arbeitsagentur", "https://arbeitsagentur/controlrisks/813", 35, 3)],
        ),
        (
            908,
            "Control Risks Group Holdings Ltd",
            "AI Engineer",
            "Control Risks is hiring an AI Engineer to build LLM systems in Python.",
            "Berlin",
            [("jsearch", "https://jsearch/controlrisks/908", 34, 15)],
        ),
        (
            378,
            "Botgenossen",
            "KI Entwickler / AI Engineer (m/w/d) deutschlandweit remote",
            "Botgenossen sucht einen KI Entwickler / AI Engineer fuer Remote-Projekte.",
            "Remote (EU)",
            [("arbeitnow", "https://arbeitnow/botgenossen/378", 35, 1)],
        ),
        (
            799,
            "Botgenossen GmbH",
            "KI Entwickler / AI Engineer deutschlandweit remote",
            "Botgenossen sucht einen KI Entwickler / AI Engineer fuer Remote-Projekte.",
            "Remote (EU)",
            [("arbeitsagentur", "https://aa/botgenossen/799", 30, 5)],
        ),
        (
            228,
            "Caspar Health",
            "Senior Backend AI Engineer",
            "Caspar Health is looking for a Senior Backend AI Engineer in Berlin.",
            "Berlin",
            [("join", "https://join/caspar/228", 40, 2)],
        ),
        (
            293,
            "Caspar Health GmbH",
            "Senior Backend AI Engineer (m/w/d)",
            "Caspar Health is looking for a Senior Backend AI Engineer in Berlin.",
            "Berlin",
            [("arbeitnow", "https://arbeitnow/caspar/293", 36, 4)],
        ),
        (
            AGGREGATOR,
            "Aimlroles",
            "Senior Backend AI Engineer",
            "Aggregator copy of Caspar Health Senior Backend AI Engineer in Berlin.",
            "Berlin",
            [("jsearch", "https://aimlroles/caspar/289", 36, 2)],
        ),
        (
            75,
            "almedia",
            "Junior Engineer (Typescript / Python / DevOps / AI)",
            "Almedia is hiring a Junior Engineer in Berlin working across Python and AI.",
            "Berlin",
            [("ashby", "https://ashby/almedia/75", 45, 0)],
        ),
        (
            1884,
            "Almedia",
            "Junior Engineer (Typescript / Python / DevOps / AI / Data)",
            "Almedia is hiring a Junior Engineer in Berlin working across Python, AI and Data.",
            "Berlin",
            [("arbeitnow", "https://arbeitnow/almedia/1884", 25, 2)],
        ),
    ]
    for job in jobs:
        if job[0] not in without:
            _job(c, *job)
    # Mark Control Risks 813 closed via link check so we also verify closed-stays-closed.
    if 813 not in without:
        c.execute(
            "INSERT INTO posting_check VALUES (813, 'https://lever/controlrisks/813', ?, 'gone',"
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
    assert AGGREGATOR not in COPIES and AGGREGATOR not in COPIES.values()


def test_dry_run_writes_nothing(path, capsys):
    before = _all(path)
    script.main([])
    assert "dry run: 5 of 5 copies would be folded, nothing written" in capsys.readouterr().out
    assert _all(path) == before


def test_apply_folds_all_five_pairs_leaves_aggregator_alone_and_drops_no_job_rows(path, capsys):
    jobs = _sql(path, "SELECT count(*) FROM job")
    agg_before = _rows_of(path, (AGGREGATOR,))
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "applied: 5 of 5 copies folded" in out
    assert "#167 open before, open after" in out
    assert "#813 closed before, closed after" in out
    assert "#75 open before, open after" in out
    assert _sql(path, "SELECT count(*) FROM job") == jobs
    retired = _sql(path, "SELECT id, duplicate_of FROM job WHERE duplicate_of IS NOT NULL")
    assert dict(retired) == COPIES
    assert _rows_of(path, (AGGREGATOR,)) == agg_before
    for keep in COPIES.values():
        skills = _sql(path, "SELECT skill_id FROM skill_mention WHERE job_id = ?", keep)
        assert skills == [(f"skill{keep}",)]
    c = db.connect(str(path))
    assert invariants.window_misses_sightings(c) == []
    c.close()


@pytest.mark.parametrize("window", queries.WINDOWS)
def test_no_retired_copy_counts_in_any_window_afterwards(path, window):
    before = _in_window(path, window)
    script.main(["--apply"])
    after = _in_window(path, window)
    assert not set(COPIES) & after
    assert after == before - set(COPIES)


def test_kept_jobs_keep_their_own_apply_links(path):
    script.main(["--apply"])
    assert _apply_link(path, 167) == "https://gh/zeta/167"
    assert _apply_link(path, 813) == "https://arbeitsagentur/controlrisks/813"
    assert _apply_link(path, 378) == "https://arbeitnow/botgenossen/378"
    assert _apply_link(path, 228) == "https://join/caspar/228"
    assert _apply_link(path, 75) == "https://ashby/almedia/75"


def test_a_second_run_changes_nothing(path, capsys):
    script.main(["--apply"])
    before = _all(path)
    capsys.readouterr()
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "already one job (#357 is retired into #167)" in out
    assert "already one job (#1884 is retired into #75)" in out
    assert "applied: 0 of 5" in out
    assert _all(path) == before


def test_a_pair_already_retired_in_reverse_direction_is_skipped_cleanly(path, capsys):
    _sql(path, "UPDATE job SET duplicate_of = 357 WHERE id = 167")
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "#357 -> #167: skipped, already one job (#167 is retired into #357)" in out
    assert "applied: 4 of 5 copies folded" in out


def test_a_copy_seen_after_dead_link_would_reopen_closed_job_so_it_is_skipped(path, capsys):
    _sql(path, "UPDATE job SET last_seen = ? WHERE id = 908", NOW)
    _sql(path, "UPDATE job_source SET last_seen = ? WHERE job_id = 908", NOW)
    before = _rows_of(path, (908, 813))
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "#908 -> #813: skipped, #813 is closed and would be open again afterwards" in out
    assert "applied: 4 of 5 copies folded" in out
    assert _rows_of(path, (908, 813)) == before


def test_a_dead_link_on_copy_would_close_open_job_so_it_is_skipped(path, capsys):
    _sql(
        path,
        "INSERT INTO posting_check VALUES (357, 'https://jsearch/zeta/357', ?, 'gone',"
        " 'status 404', ?)",
        _stamp(0),
        _stamp(0),
    )
    before = _rows_of(path, (357, 167))
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "#357 -> #167: skipped, #167 is open and would be closed afterwards" in out
    assert "applied: 4 of 5 copies folded" in out
    assert _rows_of(path, (357, 167)) == before


REMOVED = "INSERT INTO job_place_removed VALUES (?, 'Berlin', '2026-12-16T00:00:00Z', 'x')"


@pytest.mark.parametrize(
    "change, args, reason",
    [
        ("UPDATE job SET company = 'Acme' WHERE id = 357", (), "#357 is now listed under Acme"),
        ("UPDATE job SET company = 'Acme' WHERE id = 167", (), "#167 is now listed under Acme"),
        (
            "UPDATE job SET title = 'Product Manager' WHERE id = 357",
            (),
            "#357's title 'Product Manager' does not say 'Data Scientist'",
        ),
        (
            "UPDATE job SET title = 'Product Manager' WHERE id = 167",
            (),
            "#167's title 'Product Manager' does not say 'Data Scientist'",
        ),
        ("UPDATE job SET duplicate_of = 289 WHERE id = 167", (), "already retired into #289"),
        ("UPDATE job_source SET url = NULL WHERE job_id = 167", (), "#167 has no link"),
        (REMOVED, (167,), "['Berlin'] was taken off #167 but is still on #357"),
        (REMOVED, (357,), "['Berlin'] was taken off #357 but is still on #167"),
    ],
)
def test_a_pair_in_doubt_is_skipped_whole_and_the_rest_still_fold(
    path, capsys, change, args, reason
):
    _sql(path, change, *args)
    before = _rows_of(path, (357, 167))
    script.main(["--apply"])
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if x.startswith("#357"))
    assert "skipped" in line and reason in line
    assert _rows_of(path, (357, 167)) == before
    assert "applied: 4 of 5 copies folded" in out


def test_a_job_missing_from_the_database_is_skipped(tmp_path, monkeypatch, capsys):
    _build(tmp_path, monkeypatch, without=(1884,))
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "#1884 -> #75: skipped, job #1884 is not in the database" in out
    assert "applied: 4 of 5 copies folded" in out


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("merge_pairs_hir250.py") is None
