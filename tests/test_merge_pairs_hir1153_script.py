"""scripts/merge_pairs_hir1153.py (HIR-1153): Epic Games' and SambaNova's repeated listings
become one open job each, the kept SambaNova job shows San Jose and Austin, the Epic job keeps
its text, skills and London, and a pair in doubt is left alone."""

from datetime import datetime, timedelta, timezone

import pytest

from app import db, invariants, queries
from app.ingest import now_iso
from scripts import merge_pairs_hir1153 as script
from scripts import repair_guard

COPIES = {p.copy: p.keep for p in script.PAIRS}
EPIC, SAMBA = script.PAIRS
# Another opening of each employer, worded alike: never touched.
APART = {4001: ("Epic Games", "Machine Learning Engineer, Animation"), 4002: ("SambaNova", "x")}
HUBS = "onsite at our global hubs (San Jose, Austin, Bangalore, Stockholm)"


def _stamp(days_ago):
    t = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


NOW, OLDER = _stamp(0), _stamp(9)
TITLES = {
    3705: "Machine Learning Engineer, Memory",
    3232: "Machine Learning Engineer - Memory",
    3192: "ML Engineer Intern",
    2578: "Machine Learning Engineer Intern",
}


def _text(pair, job_id, shared=150):
    """150 words: `shared` of the pair's role, the rest the job's own, and its phrase."""
    words = [f"role{pair.keep}word{n}" for n in range(shared)]
    words += [f"job{job_id}own{n}" for n in range(150 - shared)]
    extra = HUBS if job_id == 2578 else ""
    return " ".join([*words, pair.phrase or "", extra])


def _add(c, job_id, company, title, text, first, last, places):
    c.execute(
        "INSERT INTO job (id, company, title, title_key, description_text, first_seen, last_seen)"
        " VALUES (?, ?, ?, 'x', ?, ?, ?)",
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
        "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text, taxonomy_version,"
        " extractor_version) VALUES (?, ?, 'required', 'x', 3, 'v1')",
        (job_id, f"skill{job_id}"),
    )


def _build(tmp_path, monkeypatch, copy_places=((), ())):
    path = tmp_path / "r.db"
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    c = db.connect(str(path))
    db.migrate(c)
    _add(c, 3705, "Epic Games", TITLES[3705], _text(EPIC, 3705), _stamp(12), OLDER, ("London",))
    # As live: London was taken off the summary 3232 on 2026-12-08 (HIR-700), and 3705 keeps it.
    _add(c, 3232, "Epic Games", TITLES[3232], _text(EPIC, 3232, 40), _stamp(1), NOW, ())
    c.execute("INSERT INTO job_place_removed VALUES (3232, 'London', '2026-12-08T13:04:34Z', 'x')")
    _add(c, 3192, "SambaNova", TITLES[3192], _text(SAMBA, 3192, 40), _stamp(12), OLDER, ())
    _add(c, 2578, "SambaNova Systems", TITLES[2578], _text(SAMBA, 2578, 40), _stamp(1), NOW, ())
    for job_id, place in zip((3232, 2578), copy_places, strict=True):
        for p in place:
            c.execute("INSERT INTO job_place (job_id, place) VALUES (?, ?)", (job_id, p))
    for job_id, (company, title) in APART.items():
        _add(c, job_id, company, title, _text(EPIC, job_id), OLDER, NOW, ("London",))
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


def _places(path, job_id):
    return [p for (p,) in _sql(path, "SELECT place FROM job_place WHERE job_id = ?", job_id)]


def test_the_pairs_are_the_tickets():
    assert COPIES == {3232: 3705, 2578: 3192}


def test_dry_run_writes_nothing(path, capsys):
    before = _all(path)
    script.main([])
    out = capsys.readouterr().out
    assert "dry run: 2 of 2 copies would be folded, nothing written" in out
    assert "texts share" in out
    assert _all(path) == before


def test_apply_leaves_one_open_job_per_opening_and_no_row_is_lost(path, capsys):
    jobs, apart = _sql(path, "SELECT count(*) FROM job"), _rows_of(path, list(APART))
    script.main(["--apply"])
    assert "applied: 2 of 2 copies folded" in capsys.readouterr().out
    assert _open_ids(path) == {3705, 3192, *APART}
    assert _sql(path, "SELECT count(*) FROM job") == jobs
    retired = _sql(path, "SELECT id, duplicate_of FROM job WHERE duplicate_of IS NOT NULL")
    assert dict(retired) == COPIES
    assert _rows_of(path, list(APART)) == apart
    for keep in COPIES.values():
        assert _apply_link(path, keep) == f"https://x/{keep}"
    assert invariants.window_misses_sightings(db.connect(str(path))) == []


def test_epic_keeps_its_full_text_its_skills_and_london(path):
    text = _sql(path, "SELECT description_text, title FROM job WHERE id = 3705")
    script.main(["--apply"])
    assert _sql(path, "SELECT description_text, title FROM job WHERE id = 3705") == text
    assert _sql(path, "SELECT skill_id FROM skill_mention WHERE job_id = 3705") == [("skill3705",)]
    assert _places(path, 3705) == ["London"]
    # The note that London was taken off stays with the retired summary (HIR-1185).
    assert _sql(path, "SELECT job_id, place FROM job_place_removed") == [(3232, "London")]


def test_another_place_taken_off_the_summary_still_stops_the_epic_fold(path, capsys):
    _sql(path, "INSERT INTO job_place VALUES (3705, 'Paris')")
    _sql(path, "INSERT INTO job_place_removed VALUES (3232, 'Paris', ?, 'x')", NOW)
    before = _rows_of(path, (3232, 3705))
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert (
        "#3232 -> #3705: skipped, ['London', 'Paris'] was taken off #3232 but is still on #3705"
        in out
    )
    assert _rows_of(path, (3232, 3705)) == before


def test_sambanova_shows_san_jose_and_austin(path, capsys):
    script.main(["--apply"])
    assert sorted(_places(path, 3192)) == ["Austin", "San Jose"]
    assert "San Jose added, Austin added" in capsys.readouterr().out


def test_places_the_copy_already_had_arrive_with_the_fold_not_twice(tmp_path, monkeypatch):
    _build(tmp_path, monkeypatch, copy_places=((), ("San Jose", "Austin")))
    script.main(["--apply"])
    assert sorted(_places(tmp_path / "r.db", 3192)) == ["Austin", "San Jose"]


def test_a_place_an_earlier_repair_took_off_is_not_added_back(path, capsys):
    _sql(path, "INSERT INTO job_place_removed VALUES (2578, 'Austin', ?, 'x')", NOW)
    script.main(["--apply"])
    assert _places(path, 3192) == ["San Jose"]
    assert "Austin not added: an earlier repair took it off" in capsys.readouterr().out


def test_a_place_the_copy_does_not_name_is_not_added(path, capsys):
    text = _text(SAMBA, 2578, 40).replace("Austin, ", "")
    _sql(path, "UPDATE job SET description_text = ? WHERE id = 2578", text)
    script.main(["--apply"])
    assert _places(path, 3192) == ["San Jose"]
    assert "Austin not added: #2578's text does not name it" in capsys.readouterr().out


def test_a_second_run_changes_nothing(path, capsys):
    script.main(["--apply"])
    before = _all(path)
    capsys.readouterr()
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "already one job (#2578 is retired into #3192)" in out
    assert "applied: 0 of 2" in out
    assert _all(path) == before


@pytest.mark.parametrize(
    "change, reason",
    [
        (
            "UPDATE job SET title = 'Machine Learning Engineer, Animation' WHERE id = 3232",
            "#3232's title 'Machine Learning Engineer, Animation' does not say 'Memory'",
        ),
        ("UPDATE job SET company = 'Acme' WHERE id = 3232", "#3232 is now listed under Acme"),
        ("UPDATE job SET description_text = 'x y z' WHERE id = 3232", "too short to compare"),
        ("UPDATE job SET duplicate_of = 4001 WHERE id = 3705", "already retired into #4001"),
    ],
)
def test_a_pair_in_doubt_is_skipped_whole_and_the_other_still_folds(path, capsys, change, reason):
    _sql(path, change)
    before = _rows_of(path, (3232, 3705))
    script.main(["--apply"])
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if x.startswith("#3232"))
    assert "skipped" in line and reason in line
    assert _rows_of(path, (3232, 3705)) == before
    assert "applied: 1 of 2 copies folded" in out


def test_sambanova_folds_only_while_both_texts_hold_the_phrase(path, capsys):
    text = _text(SAMBA, 2578, 40).replace(SAMBA.phrase, "another team")
    _sql(path, "UPDATE job SET description_text = ? WHERE id = 2578", text)
    before = _rows_of(path, (2578, 3192))
    script.main(["--apply"])
    assert f"the texts do not both say '{SAMBA.phrase}'" in capsys.readouterr().out
    assert _rows_of(path, (2578, 3192)) == before


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("merge_pairs_hir1153.py") is None
