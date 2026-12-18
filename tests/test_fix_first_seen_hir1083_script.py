"""scripts/fix_first_seen_hir1083.py (HIR-1083): the five jobs the HIR-1001 fold kept start no
later than their earliest link again, and nothing else moves."""

import importlib.util

import pytest

from app import db, invariants


def _load_script():
    spec = importlib.util.spec_from_file_location("fix1083", "scripts/fix_first_seen_hir1083.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SCRIPT = _load_script()
JOB = "2026-12-01T10:00:05Z"
LINK = "2026-12-01T10:00:04Z"  # one second earlier, as the fold left it


def _add(c, job_id, job_first, link_firsts, **fields):
    cols = {
        "id": job_id,
        "company": f"Co {job_id}",
        "title": f"Title {job_id}",
        "title_key": f"title {job_id}",
        "description_text": "",
        "first_seen": job_first,
        "last_seen": "2026-12-17T00:00:00Z",
        **fields,
    }
    c.execute(
        f"INSERT INTO job ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
        list(cols.values()),
    )
    for n, first in enumerate(link_firsts):
        c.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, 'jsearch', ?, ?, ?, '2026-12-17T00:00:00Z')",
            (job_id, f"{job_id}-{n}", f"https://x/{job_id}/{n}", first),
        )


@pytest.fixture
def path(tmp_path, monkeypatch):
    p = tmp_path / "r.db"
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    c = db.connect(str(p))
    db.migrate(c)
    for job_id in SCRIPT.JOBS:
        _add(c, job_id, JOB, [LINK, JOB])
    _add(c, 77, JOB, [LINK])  # the same gap on a job the ticket does not name
    c.commit()
    c.close()
    return p


def _sql(path, sql, *args):
    c = db.connect(str(path))
    rows = [tuple(r) for r in c.execute(sql, args)]
    c.commit()
    c.close()
    return rows


def _dump(path):
    return {t: _sql(path, f"SELECT * FROM {t} ORDER BY 1") for t in ("job", "job_source")}


def _misses(path):
    c = db.connect(str(path))
    ids = invariants.window_misses_sightings(c)
    c.close()
    return ids


def test_dry_run_writes_nothing(path, capsys):
    before = _dump(path)
    SCRIPT.main([])
    assert "dry run: 5 of 5 jobs' first dates would move back, nothing written" in (
        capsys.readouterr().out
    )
    assert _dump(path) == before


def test_apply_moves_each_named_job_back_to_its_earliest_link_and_nothing_else(path, capsys):
    links = _sql(path, "SELECT * FROM job_source ORDER BY 1")
    SCRIPT.main(["--apply"])
    out = capsys.readouterr().out
    assert "applied: 5 of 5" in out
    assert f"job 3989: first seen {JOB}, earliest link {LINK}; first seen {JOB} -> {LINK}" in out
    firsts = dict(_sql(path, "SELECT id, first_seen FROM job"))
    assert {i: firsts[i] for i in SCRIPT.JOBS} == {i: LINK for i in SCRIPT.JOBS}
    assert firsts[77] == JOB
    assert _misses(path) == [77]
    assert _sql(path, "SELECT * FROM job_source ORDER BY 1") == links


def test_a_second_run_changes_nothing(path, capsys):
    SCRIPT.main(["--apply"])
    before = _dump(path)
    capsys.readouterr()
    SCRIPT.main(["--apply"])
    out = capsys.readouterr().out
    assert "applied: 0 of 5" in out and out.count("already right") == 5
    assert _dump(path) == before


@pytest.mark.parametrize(
    "change, reason",
    [
        ("UPDATE job_source SET job_id = 77 WHERE job_id = 1220", "skipped, it has no link"),
        ("UPDATE job SET duplicate_of = 77 WHERE id = 1220", "retired copy of job 77"),
        ("UPDATE job SET first_seen = '2026-12-01T10:00:04Z' WHERE id = 1220", "already right"),
        ("UPDATE job SET first_seen = '2026-12-01T10:05:00Z' WHERE id = 1220", "not the fold's"),
        ("UPDATE job SET id = 9999 WHERE id = 1220", "skipped, not found"),
    ],
)
def test_a_job_that_does_not_show_the_one_second_gap_is_left_alone(path, capsys, change, reason):
    c = db.connect(str(path))
    c.execute("PRAGMA foreign_keys = OFF")
    c.execute(change)
    c.commit()
    c.close()
    before = _sql(path, "SELECT first_seen FROM job WHERE id IN (1220, 9999)")
    SCRIPT.main(["--apply"])
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("job 1220"))
    assert reason in line
    assert _sql(path, "SELECT first_seen FROM job WHERE id IN (1220, 9999)") == before
    assert _sql(path, "SELECT first_seen FROM job WHERE id = 3989") == [(LINK,)]


def test_the_repair_workflow_accepts_the_script():
    from scripts import repair_guard

    assert repair_guard.check("fix_first_seen_hir1083.py") is None
