"""scripts/merge_pairs_hir1132.py (HIR-1132): seven repeated listings become one open job each,
the kept job's own link stays the Apply link, and a pair that no longer reads like one posting
is left alone."""

from datetime import datetime, timedelta, timezone

import pytest

from app import db, invariants, queries
from app.ingest import now_iso
from scripts import merge_pairs_hir1132 as script
from scripts import repair_guard

COPIES = {p.copy: p.keep for p in script.PAIRS}
# The ticket's different jobs that look alike, and another opening of the same recruiter.
APART = (4418, 4419, 4519, 3345, 4514, 1890, 4494, 2769, 4531, 377, 2108)


def _stamp(days_ago):
    t = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


NOW, OLDER = _stamp(0), _stamp(9)


def _text(pair, shared=150):
    """150 words: `shared` of the pair's role, the rest the copy's own, and its phrase."""
    words = [f"role{pair.keep}word{n}" for n in range(shared)]
    words += [f"copy{pair.copy}own{n}" for n in range(150 - shared)]
    return " ".join([*words, pair.phrase or ""])


def _add(c, job_id, company, text, first, last, places):
    c.execute(
        "INSERT INTO job (id, company, title, title_key, description_text, first_seen, last_seen)"
        " VALUES (?, ?, ?, 'x', ?, ?, ?)",
        (job_id, company, f"Title {job_id}", text, first, last),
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


def _build(tmp_path, monkeypatch, without=()):
    path = tmp_path / "r.db"
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    c = db.connect(str(path))
    db.migrate(c)
    for p in script.PAIRS:
        _add(c, p.keep, p.keep_names[0], _text(p), _stamp(12), OLDER, ("Amsterdam",))
        if p.copy not in without:
            # As Kimchi's: found later and seen since, so its link would win Apply.
            places = () if p.kept_place else ("Amsterdam",)
            _add(c, p.copy, p.copy_names[0], _text(p), _stamp(1), NOW, places)
    c.execute(
        "INSERT INTO job_place_removed VALUES (1922, 'Amsterdam', '2026-12-08T13:04:34Z', 'x')"
    )
    for job_id in APART:
        _add(c, job_id, "Reveille Technologies,Inc", _text(script.PAIRS[5]), OLDER, NOW, ())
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


def test_the_pairs_are_the_tickets():
    assert COPIES == {
        2846: 2944,
        4545: 1767,
        1922: 2274,
        4489: 4487,
        4522: 4521,
        3871: 2111,
        3843: 3640,
    }


def test_dry_run_writes_nothing(path, capsys):
    before = _all(path)
    script.main([])
    assert "dry run: 7 of 7 copies would be folded, nothing written" in capsys.readouterr().out
    assert _all(path) == before


def test_apply_leaves_one_open_job_per_opening_and_no_row_is_lost(path, capsys):
    jobs, apart = _sql(path, "SELECT count(*) FROM job"), _rows_of(path, APART)
    script.main(["--apply"])
    assert "applied: 7 of 7 copies folded" in capsys.readouterr().out
    assert _open_ids(path) == set(COPIES.values()) | set(APART)
    assert _sql(path, "SELECT count(*) FROM job") == jobs
    retired = _sql(path, "SELECT id, duplicate_of FROM job WHERE duplicate_of IS NOT NULL")
    assert dict(retired) == COPIES
    assert _rows_of(path, APART) == apart
    for keep in COPIES.values():  # the kept job's own reading, whole
        skills = _sql(path, "SELECT skill_id FROM skill_mention WHERE job_id = ?", keep)
        assert skills == [(f"skill{keep}",)]


@pytest.mark.parametrize(
    "keep_seen, copy_seen",
    [
        ((OLDER, OLDER), (NOW, NOW)),  # the copy found later and seen since
        ((_stamp(5), _stamp(5)), (OLDER, _stamp(8))),  # the copy found first
        ((OLDER, NOW), (_stamp(11), NOW)),  # both last seen together, the copy found first
        ((NOW, NOW), (NOW, NOW)),  # one poll found both
    ],
)
@pytest.mark.parametrize("copy_has_lower_row", [False, True])
def test_the_kept_jobs_own_link_stays_the_apply_link(
    path, keep_seen, copy_seen, copy_has_lower_row
):
    for copy, keep in COPIES.items():
        for job_id, seen in ((keep, keep_seen), (copy, copy_seen)):
            for table, col in (("job", "id"), ("job_source", "job_id")):
                sql = f"UPDATE {table} SET first_seen = ?, last_seen = ? WHERE {col} = ?"
                _sql(path, sql, *seen, job_id)
        if copy_has_lower_row:
            _sql(path, "UPDATE job_source SET id = id + 1000 WHERE job_id = ?", keep)
    script.main(["--apply"])
    for copy, keep in COPIES.items():
        assert _apply_link(path, keep) == f"https://x/{keep}"
        links = _sql(path, "SELECT url FROM job_source WHERE job_id = ?", keep)
        assert {u for (u,) in links} == {f"https://x/{keep}", f"https://x/{copy}"}
    assert not _sql(path, "SELECT id FROM job_source WHERE first_seen > last_seen")
    c = db.connect(str(path))
    assert invariants.window_misses_sightings(c) == []
    c.close()


def test_a_second_run_changes_nothing(path, capsys):
    script.main(["--apply"])
    before = _all(path)
    capsys.readouterr()
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "already one job (#1922 is retired into #2274)" in out
    assert "applied: 0 of 7" in out
    assert _all(path) == before


def test_the_kept_job_gains_the_copys_places(path):
    _sql(path, "INSERT INTO job_place (job_id, place) VALUES (2846, 'Remote (EU)')")
    script.main(["--apply"])
    places = _sql(path, "SELECT place FROM job_place WHERE job_id = 2944 ORDER BY place")
    assert places == [("Amsterdam",), ("Remote (EU)",)]


def test_fairphone_keeps_amsterdam_and_the_note_stays_with_the_copy(path):
    script.main(["--apply"])
    assert _sql(path, "SELECT place FROM job_place WHERE job_id = 2274") == [("Amsterdam",)]
    assert _sql(path, "SELECT job_id, place FROM job_place_removed") == [(1922, "Amsterdam")]


def test_both_names_are_accepted_for_the_jobs_the_employer_repair_renames(path, capsys):
    """HIR-1128 may run before this repair or after it."""
    for p in script.PAIRS:
        for job_id, names in ((p.keep, p.keep_names), (p.copy, p.copy_names)):
            _sql(path, "UPDATE job SET company = ? WHERE id = ?", names[-1], job_id)
    script.main(["--apply"])
    assert "applied: 7 of 7 copies folded" in capsys.readouterr().out


DEAD = "INSERT INTO posting_check VALUES (?, 'https://x/d', ?, 'gone', 'status 404', ?)"
REMOVED = "INSERT INTO job_place_removed VALUES (?, 'Amsterdam', '2026-12-16T00:00:00Z', 'x')"


@pytest.mark.parametrize(
    "change, args, reason",
    [
        (
            "UPDATE job SET description_text = ? WHERE id = 2846",
            (_text(script.PAIRS[6]),),
            "the texts no longer match (0% shared, 90% needed)",
        ),
        ("UPDATE job SET description_text = 'x y z' WHERE id = 2846", (), "too short to compare"),
        ("UPDATE job SET company = 'Acme' WHERE id = 2846", (), "#2846 is now listed under Acme"),
        ("UPDATE job SET company = 'Acme' WHERE id = 2944", (), "#2944 is now listed under Acme"),
        ("UPDATE job SET duplicate_of = 4418 WHERE id = 2944", (), "already retired into #4418"),
        ("UPDATE job_source SET url = NULL WHERE job_id = 2944", (), "#2944 has no link"),
        (REMOVED, (2944,), "['Amsterdam'] was taken off #2944 but is still on #2846"),
        (REMOVED, (2846,), "['Amsterdam'] was taken off #2846 but is still on #2944"),
        # The copy's link is dead: folding would hand that verdict to the kept job.
        (DEAD, (2846, NOW, NOW), "#2944 would not be open afterwards"),
        # A company board lists every live posting, so its link always wins Apply.
        (
            "UPDATE job_source SET source = 'greenhouse' WHERE job_id = 2846",
            (),
            "#2846's link would become the Apply link",
        ),
    ],
)
def test_a_pair_in_doubt_is_skipped_whole_and_the_others_still_fold(
    path, capsys, change, args, reason
):
    _sql(path, change, *args)
    before = _rows_of(path, (2846, 2944))
    script.main(["--apply"])
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if x.startswith("#2846"))
    assert "skipped" in line and reason in line
    assert _rows_of(path, (2846, 2944)) == before
    assert "applied: 6 of 7 copies folded" in out


def test_a_job_missing_from_the_database_is_skipped(tmp_path, monkeypatch, capsys):
    _build(tmp_path, monkeypatch, without=(2846,))
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "#2846 -> #2944: skipped, job #2846 is not in the database" in out
    assert "applied: 6 of 7 copies folded" in out


REWRITES = [p for p in script.PAIRS if p.phrase]


@pytest.mark.parametrize("pair", REWRITES, ids=lambda p: str(p.copy))
def test_a_boards_short_rewrite_folds_only_while_it_holds_the_phrase(path, capsys, pair):
    """The three rewrites share 9%, 12% and 37% of their wording with the full posting."""
    text = _text(pair, shared=60)
    _sql(path, "UPDATE job SET description_text = ? WHERE id = ?", text, pair.copy)
    script.main([])
    assert f"#{pair.copy} -> #{pair.keep}: {pair.copy_names[0]}" in capsys.readouterr().out
    without = text.replace(pair.phrase, "another team")
    _sql(path, "UPDATE job SET description_text = ? WHERE id = ?", without, pair.copy)
    script.main([])
    assert f"the texts do not both say '{pair.phrase}'" in capsys.readouterr().out


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("merge_pairs_hir1132.py") is None
