"""scripts/merge_cloover_hir581.py (HIR-581): Cloover's posting, stored as the full English text
(231), a shorter English extract (76) and a German translation (206), becomes one job; the
check uses the real stored texts, and nothing changes when the rows no longer read as one."""

import importlib.util
import json
import pathlib
from datetime import datetime, timedelta, timezone

import pytest

from app import db, queries
from app.ingest import now_iso
from tests.test_dedup import CLOOVER_DE, CLOOVER_DE_TITLE

REAL = json.loads(
    (pathlib.Path(__file__).parent / "fixtures" / "dedup" / "real_cases.json").read_text(
        encoding="utf-8"
    )
)
FULL, EXTRACT = REAL["cloover_full"], REAL["cloover_snippet"]


def _load_script():
    spec = importlib.util.spec_from_file_location("merge581", "scripts/merge_cloover_hir581.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SCRIPT = _load_script()


# One instant for every row the tests write (HIR-1145): reading the clock per row let a job
# and its own link straddle a second, so the link looked older than its job.
CLOCK = datetime.now(timezone.utc)


def _ago(days):
    t = CLOCK - timedelta(days=days)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _add(c, job_id, title, text, first, last, places=("Berlin",), company="Cloover"):
    c.execute(
        "INSERT INTO job (id, company, title, title_key, description_text, first_seen, last_seen)"
        " VALUES (?,?,?,?,?,?,?)",
        (job_id, company, title, title.lower(), text, _ago(first), _ago(last)),
    )
    c.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, 'jsearch', ?, ?, ?, ?)",
        (job_id, str(job_id), f"https://x/{job_id}", _ago(first), _ago(last)),
    )
    for p in places:
        c.execute("INSERT INTO job_place (job_id, place) VALUES (?, ?)", (job_id, p))


@pytest.fixture
def path(tmp_path, monkeypatch):
    p = tmp_path / "r.db"
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    c = db.connect(str(p))
    db.migrate(c)
    # Both copies were found before the full text: the harder order for the link.
    _add(c, 231, FULL["title"], FULL["description_text"], first=10, last=1)
    _add(c, 76, EXTRACT["title"], EXTRACT["description_text"], first=30, last=2, places=("Wien",))
    _add(c, 206, CLOOVER_DE_TITLE, CLOOVER_DE, first=20, last=3)
    _add(c, 500, "AI Engineer", FULL["description_text"], first=5, last=1, company="Other GmbH")
    for job_id in (231, 76, 206):
        c.execute(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
            " taxonomy_version, extractor_version) VALUES (?, 'python', 'required', 'Python', 1, 'v1')",
            (job_id,),
        )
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
    tables = ("job", "job_source", "job_place", "job_place_removed", "skill_mention")
    return {t: _sql(path, f"SELECT * FROM {t} ORDER BY 1, 2") for t in tables}


def _open_ids(path):
    rule, params = queries.open_clause(now_iso())
    return {r[0] for r in _sql(path, f"SELECT j.id FROM job j WHERE {rule}", *params)}


def test_dry_run_writes_nothing(path, capsys):
    before = _dump(path)
    SCRIPT.main([])
    out = capsys.readouterr().out
    assert "#76, #206 -> #231: merged into Cloover" in out
    assert "dry run: 2 of 2 copies would be folded into #231, nothing written" in out
    assert _dump(path) == before


def test_apply_leaves_one_open_cloover_job_and_deletes_no_row(path, capsys):
    jobs = len(_sql(path, "SELECT id FROM job"))
    SCRIPT.main(["--apply"])
    assert "applied: 2 of 2 copies folded into #231" in capsys.readouterr().out
    assert _open_ids(path) == {231, 500}
    assert len(_sql(path, "SELECT id FROM job")) == jobs
    retired = _sql(path, "SELECT id, duplicate_of FROM job WHERE duplicate_of IS NOT NULL")
    assert dict(retired) == {76: 231, 206: 231}


def test_the_kept_job_keeps_the_longer_text_takes_the_links_and_places(path):
    SCRIPT.main(["--apply"])
    assert _sql(path, "SELECT description_text FROM job WHERE id = 231") == [
        (FULL["description_text"],)
    ]
    links = [
        r[0]
        for r in _sql(path, "SELECT url FROM job_source WHERE job_id = 231 ORDER BY first_seen, id")
    ]
    assert links[0] == "https://x/231"
    assert set(links[1:]) == {"https://x/76", "https://x/206"}
    assert not _sql(path, "SELECT id FROM job_source WHERE first_seen > last_seen")
    places = _sql(path, "SELECT place FROM job_place WHERE job_id = 231 ORDER BY place")
    assert places == [("Berlin",), ("Wien",)]


def test_the_kept_jobs_seen_window_still_covers_its_links(path):
    """Moving the kept link back one second moves the job's first date with it (HIR-1083)."""
    from app import invariants

    SCRIPT.main(["--apply"])
    c = db.connect(str(path))
    assert invariants.window_misses_sightings(c) == []
    c.close()


def test_the_copies_skills_are_dropped(path):
    SCRIPT.main(["--apply"])
    assert _sql(path, "SELECT job_id FROM skill_mention") == [(231,)]


def test_a_second_run_changes_nothing(path, capsys):
    SCRIPT.main(["--apply"])
    before = _dump(path)
    capsys.readouterr()
    SCRIPT.main(["--apply"])
    out = capsys.readouterr().out
    assert "already one job" in out
    assert "applied: 0 of 2" in out
    assert _dump(path) == before


@pytest.mark.parametrize(
    "change, reason",
    [
        ("DELETE FROM job WHERE id = 206", "job #206 is not in the database"),
        ("UPDATE job SET company = 'Acme' WHERE id = 76", "#76 is now listed under Acme"),
        ("UPDATE job SET duplicate_of = 500 WHERE id = 206", "#206 is already retired into #500"),
        (
            "UPDATE job SET description_text = description_text || description_text WHERE id = 76",
            "#76 now has the longest text, not #231",
        ),
        (
            "UPDATE job SET title = 'Head of Finance (vor Ort)' WHERE id = 206",
            "#206 and #76 no longer read as one posting",
        ),
        (
            "UPDATE job SET description_text = 'Ihre Rolle ' || ? WHERE id = 76",
            "#76 and #231 no longer read as one posting",
        ),
        (
            "INSERT INTO job_place_removed VALUES (231, 'Wien', '2026-12-16', 'x')",
            "['Wien'] was taken off #231 but is still on #76",
        ),
    ],
)
def test_nothing_changes_when_the_rows_no_longer_read_as_one(path, capsys, change, reason):
    args = (" ".join(f"unrelated{n}" for n in range(200)),) if "?" in change else ()
    _sql(path, change, *args)
    before = _dump(path)
    SCRIPT.main(["--apply"])
    out = capsys.readouterr().out
    assert reason in out
    assert "applied: 0 of 2" in out
    assert _dump(path) == before


# --- HIR-1068: the live German copy is the longest text; open copies are never hidden ------


def test_a_german_copy_longer_than_the_kept_text_still_folds(path, capsys):
    # On the live site the German translation (6,686 characters) is longer than the full
    # English text (6,199): only the other English copy can be a longer version of 231.
    long_de = " ".join([CLOOVER_DE] * 10)
    _sql(path, "UPDATE job SET description_text = ? WHERE id = 206", long_de)
    assert len(long_de) > len(FULL["description_text"])
    SCRIPT.main(["--apply"])
    assert "applied: 2 of 2 copies folded into #231" in capsys.readouterr().out
    retired = _sql(path, "SELECT id, duplicate_of FROM job WHERE duplicate_of IS NOT NULL")
    assert dict(retired) == {76: 231, 206: 231}


def _seen(path, job_id, days):
    """Last seen `days` ago, on the row and its link; first seen no later than that."""
    for table, key in (("job", "id"), ("job_source", "job_id")):
        _sql(
            path,
            f"UPDATE {table} SET last_seen = ?1, first_seen = min(first_seen, ?1) WHERE {key} = ?2",
            _ago(days),
            job_id,
        )


def _dead(path, job_id):
    _sql(
        path,
        "INSERT INTO posting_check (job_id, url, checked_at, outcome, dead_at)"
        " VALUES (?, ?, ?, 'gone', ?)",
        job_id,
        f"https://x/{job_id}",
        _ago(0),
        _ago(0),
    )


def test_an_open_copy_is_not_hidden_behind_a_dead_kept_job(path, capsys):
    # 231's link was found dead after every sighting; 76 and 206 are still listed.
    for i in (231, 76, 206):
        _seen(path, i, 1)
    _dead(path, 231)
    assert {76, 206} <= _open_ids(path) and 231 not in _open_ids(path)
    before = _dump(path)
    SCRIPT.main(["--apply"])
    out = capsys.readouterr().out
    assert "the role is open now and #231 would not be afterwards" in out
    assert "applied: 0 of 2" in out
    assert _dump(path) == before


def test_three_closed_copies_fold_into_one_closed_job(path, capsys):
    # The live case: all three closed, so the fold has no open listing to lose.
    for i in (231, 76, 206):
        _seen(path, i, 60)
    assert not {231, 76, 206} & _open_ids(path)
    SCRIPT.main(["--apply"])
    assert "applied: 2 of 2 copies folded into #231" in capsys.readouterr().out
    assert not {231, 76, 206} & _open_ids(path)


def _relist(path, title, text, source_job_id="relisted-1"):
    """The posting found again under a new id: the job it is stored on."""
    from app.ingest import ingest_one
    from app.sources import Posting

    c = db.connect(str(path))
    out = ingest_one(
        c,
        Posting(
            "jsearch", source_job_id, f"https://x/{source_job_id}", "Cloover", title, "Berlin", text
        ),
        when=now_iso(),
        require_city=False,
    )
    c.commit()
    c.close()
    return out.job_id


def test_a_relisted_german_posting_joins_the_kept_job(path):
    # Before HIR-1068 a retired copy was matched by nothing, and the German posting's title
    # agrees only with the retired German and short English copies: it came back as a new job.
    SCRIPT.main(["--apply"])
    jobs = len(_sql(path, "SELECT id FROM job"))
    assert _relist(path, CLOOVER_DE_TITLE, CLOOVER_DE) == 231
    assert len(_sql(path, "SELECT id FROM job")) == jobs
    assert _sql(path, "SELECT job_id FROM job_source WHERE source_job_id = 'relisted-1'") == [
        (231,)
    ]


def test_a_relisted_english_extract_still_joins_the_kept_job(path):
    SCRIPT.main(["--apply"])
    assert _relist(path, EXTRACT["title"], EXTRACT["description_text"]) == 231
