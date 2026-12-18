"""scripts/merge_groups_hir1001.py (HIR-1001): five openings listed two to four times become
one job each, the kept job stays open with its own link first, and a pair that no longer reads
like one posting is left alone."""

import importlib.util
import sys
from datetime import datetime, timedelta, timezone

import pytest

from app import db, queries
from app.ingest import now_iso


def _load_script():
    spec = importlib.util.spec_from_file_location("merge1001", "scripts/merge_groups_hir1001.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["merge1001"] = mod  # dataclasses look their module up by name
    spec.loader.exec_module(mod)
    return mod


SCRIPT = _load_script()
KEPT = {p.keep for p in SCRIPT.PAIRS}
COPIES = {p.copy: p.keep for p in SCRIPT.PAIRS}


# One instant for every row the tests write (HIR-1145): reading the clock per row let a job
# and its own link straddle a second, so the link looked older than its job.
CLOCK = datetime.now(timezone.utc)


def _ago(days):
    t = CLOCK - timedelta(days=days)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _text(keep, role_words=150):
    """One role's text: words no other role here uses."""
    unit = "Künstliche Intelligenz,\nDatenbanken und -analyse " if keep == 3989 else ""
    return unit + " ".join(f"role{keep}word{n}" for n in range(role_words))


def _add(c, job_id, company, text, first=10, last=1, places=("London",), **fields):
    cols = {
        "id": job_id,
        "company": company,
        "title": f"Title {job_id}",
        "title_key": f"title {job_id}",
        "description_text": text,
        "first_seen": _ago(first),
        "last_seen": _ago(last),
        **fields,
    }
    c.execute(
        f"INSERT INTO job ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
        list(cols.values()),
    )
    c.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, 'jsearch', ?, ?, ?, ?)",
        (job_id, str(job_id), f"https://x/{job_id}", _ago(first), _ago(last)),
    )
    for p in places:
        c.execute("INSERT INTO job_place (job_id, place) VALUES (?, ?)", (job_id, p))


def _build(p, monkeypatch, without=()):
    """A database with every named job but `without`, and two jobs no pair names."""
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    c = db.connect(str(p))
    db.migrate(c)
    for pair in SCRIPT.PAIRS:
        if not c.execute("SELECT 1 FROM job WHERE id = ?", (pair.keep,)).fetchone():
            _add(c, pair.keep, pair.keep_company, _text(pair.keep) + " an intro of its own")
        if pair.copy in without:
            continue
        # Every copy was found before the job that is kept: the harder order for the link.
        _add(c, pair.copy, pair.copy_company, _text(pair.keep), first=20, last=15)
    # Artefact's Senior and Junior: two real jobs no pair names.
    _add(c, 4418, "Artefact", _text(1))
    _add(c, 4419, "Artefact", _text(1))
    c.commit()
    c.close()
    return p


@pytest.fixture
def path(tmp_path, monkeypatch):
    return _build(tmp_path / "r.db", monkeypatch)


def _sql(path, sql, *args):
    c = db.connect(str(path))
    rows = [tuple(r) for r in c.execute(sql, args)]
    c.commit()
    c.close()
    return rows


def _dump(path):
    tables = ("job", "job_source", "job_place", "job_place_removed", "posting_check")
    return {t: _sql(path, f"SELECT * FROM {t} ORDER BY 1, 2") for t in tables}


def _open_ids(path):
    rule, params = queries.open_clause(now_iso())
    return {r[0] for r in _sql(path, f"SELECT j.id FROM job j WHERE {rule}", *params)}


def _links(path, job_id):
    """The job's links in the order the job list and the daily link check read them."""
    sql = "SELECT url FROM job_source WHERE job_id = ? ORDER BY first_seen, id"
    return [r[0] for r in _sql(path, sql, job_id)]


def test_dry_run_writes_nothing(path, capsys):
    before = _dump(path)
    SCRIPT.main([])
    assert "dry run: 8 of 8 copies would be folded, nothing written" in capsys.readouterr().out
    assert _dump(path) == before


def test_apply_leaves_one_open_job_per_opening_and_no_row_is_lost(path, capsys):
    jobs = len(_sql(path, "SELECT id FROM job"))
    SCRIPT.main(["--apply"])
    assert "applied: 8 of 8 copies folded" in capsys.readouterr().out
    assert _open_ids(path) == KEPT | {4418, 4419}
    assert len(_sql(path, "SELECT id FROM job")) == jobs
    retired = _sql(path, "SELECT id, duplicate_of FROM job WHERE duplicate_of IS NOT NULL")
    assert dict(retired) == COPIES


def test_cfo_insights_and_hrtechx_stay_one_job_each(path):
    SCRIPT.main(["--apply"])
    assert {4421, 4426} <= _open_ids(path)


def test_the_kept_jobs_own_link_stays_first_though_every_copy_was_found_earlier(path):
    SCRIPT.main(["--apply"])
    for keep in KEPT:
        links = _links(path, keep)
        assert links[0] == f"https://x/{keep}"
        assert set(links[1:]) == {f"https://x/{c}" for c, k in COPIES.items() if k == keep}
    assert not _sql(path, "SELECT id FROM job_source WHERE first_seen > last_seen")


def test_links_found_in_the_same_second_still_leave_the_kept_one_first(path):
    """The copy's link has the lower row id here, so a tie alone would put it first."""
    _sql(path, "UPDATE job_source SET first_seen = ?", _ago(20))
    _sql(path, "UPDATE job_source SET id = id + 1000 WHERE job_id = 3989")
    SCRIPT.main(["--apply"])
    assert _links(path, 3989)[0] == "https://x/3989"


@pytest.mark.parametrize("same_second", [False, True])
def test_each_kept_jobs_seen_window_still_covers_its_links(path, same_second):
    """Moving the kept link back one second moves the job's first date with it (HIR-1083)."""
    from app import invariants

    if same_second:
        stamp = _ago(20)
        _sql(path, "UPDATE job_source SET first_seen = ?", stamp)
        _sql(path, "UPDATE job SET first_seen = ?", stamp)
    SCRIPT.main(["--apply"])
    c = db.connect(str(path))
    assert invariants.window_misses_sightings(c) == []
    c.close()


def test_the_setup_dates_a_job_and_its_link_alike_though_the_clock_ticks(tmp_path, monkeypatch):
    """Regression (HIR-1145): a clock that moves a second on every read during the setup
    must not leave any made-up link dated apart from its own job."""

    class Ticking(datetime):
        n = 0

        @classmethod
        def now(cls, tz=None):
            cls.n += 1
            return CLOCK + timedelta(seconds=cls.n)

    monkeypatch.setitem(globals(), "datetime", Ticking)
    p = _build(tmp_path / "r.db", monkeypatch)
    apart = _sql(
        p,
        "SELECT j.id FROM job j JOIN job_source s ON s.job_id = j.id"
        " WHERE s.first_seen != j.first_seen OR s.last_seen != j.last_seen",
    )
    assert apart == []


def test_a_second_run_changes_nothing(path, capsys):
    SCRIPT.main(["--apply"])
    before = _dump(path)
    capsys.readouterr()
    SCRIPT.main(["--apply"])
    out = capsys.readouterr().out
    assert "already one job (#2636 is retired into #3989)" in out
    assert "applied: 0 of 8" in out
    assert _dump(path) == before


def test_the_kept_job_gains_the_copys_places(path):
    _sql(path, "INSERT INTO job_place (job_id, place) VALUES (3363, 'Amsterdam')")
    SCRIPT.main(["--apply"])
    places = _sql(path, "SELECT place FROM job_place WHERE job_id = 1220 ORDER BY place")
    assert places == [("Amsterdam",), ("London",)]


GERMAN = "SELECT german, german_basis, german_signal FROM job WHERE id = 3989"
SET_GERMAN = "UPDATE job SET german = ?, german_basis = 'stated', german_signal = ? WHERE id = ?"


def test_a_german_requirement_only_the_copy_recorded_is_kept(path):
    _sql(path, SET_GERMAN, "required", "Niveau C1", 2636)
    SCRIPT.main(["--apply"])
    assert _sql(path, GERMAN) == [("required", "stated", "Niveau C1")]


def test_a_german_requirement_the_kept_job_has_is_not_overwritten(path):
    _sql(path, SET_GERMAN, "required", "Niveau C1", 2636)
    _sql(path, SET_GERMAN, "nice_to_have", "von Vorteil", 3989)
    SCRIPT.main(["--apply"])
    assert _sql(path, GERMAN) == [("nice_to_have", "stated", "von Vorteil")]


DEAD = "INSERT INTO posting_check VALUES (?, 'https://x/d', ?, 'gone', 'status 404', ?)"


@pytest.mark.parametrize(
    "change, args, reason",
    [
        (
            "UPDATE job SET description_text = ? WHERE id = 2636",
            (_text(99),),
            "the texts no longer match (0% shared",
        ),
        ("UPDATE job SET description_text = 'x y z' WHERE id = 2636", (), "too short to compare"),
        ("UPDATE job SET company = 'Acme' WHERE id = 2636", (), "#2636 is now listed under Acme"),
        ("UPDATE job SET company = 'Acme' WHERE id = 3989", (), "#3989 is now listed under Acme"),
        ("UPDATE job SET duplicate_of = 4418 WHERE id = 3989", (), "already retired into #4418"),
        ("UPDATE job_source SET url = NULL WHERE job_id = 3989", (), "#3989 has no link"),
        (
            "INSERT INTO job_place_removed VALUES (3989, 'London', '2026-12-16', 'x')",
            (),
            "['London'] was taken off #3989 but is still on #2636",
        ),
        (
            "INSERT INTO job_place_removed VALUES (2636, 'London', '2026-12-16', 'x')",
            (),
            "['London'] was taken off #2636 but is still on #3989",
        ),
        # The copy's link is dead: folding would hand that verdict to the kept job.
        (DEAD, (2636, _ago(0), _ago(0)), "#3989 would not be open afterwards"),
        (DEAD, (3989, _ago(0), _ago(0)), "#3989 would not be open afterwards"),
    ],
)
def test_a_pair_in_doubt_is_skipped_whole_and_the_others_still_fold(
    tmp_path, monkeypatch, capsys, change, args, reason
):
    # Without the two other copies of 3989, so nothing else may change it.
    path = _build(tmp_path / "r.db", monkeypatch, without=(3448, 3991))
    _sql(path, change, *args)

    def bafin():
        ids = "(2636, 3989)"
        return [
            _sql(path, f"SELECT * FROM job WHERE id IN {ids}"),
            *(
                _sql(path, f"SELECT * FROM {t} WHERE job_id IN {ids} ORDER BY 1, 2")
                for t in ("job_source", "job_place", "job_place_removed", "posting_check")
            ),
        ]

    before = bafin()
    SCRIPT.main(["--apply"])
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if x.startswith("#2636"))
    assert "skipped" in line and reason in line
    assert bafin() == before
    assert "applied: 5 of 8 copies folded" in out


def test_a_job_missing_from_the_database_is_skipped(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "r.db", monkeypatch, without=(2636,))
    SCRIPT.main(["--apply"])
    out = capsys.readouterr().out
    assert "#2636 -> #3989: skipped, job #2636 is not in the database" in out
    assert "applied: 7 of 8 copies folded" in out


def _share(shared):
    """A text holding `shared` of the 150 words of 3989's role and as many others of its own."""
    return " ".join([_text(3989, shared), *(f"own{n}" for n in range(150 - shared))])


@pytest.mark.parametrize("copy", [3448, 3991])
def test_a_boards_rewrite_of_the_bafin_posting_is_folded(path, copy):
    """Their boards reworded them: they share 37-39% with 3989, and name the same unit."""
    _sql(path, "UPDATE job SET description_text = ? WHERE id = ?", _share(60), copy)
    SCRIPT.main(["--apply"])
    assert _sql(path, "SELECT duplicate_of FROM job WHERE id = ?", copy) == [(3989,)]


@pytest.mark.parametrize("copy", [3448, 3991])
@pytest.mark.parametrize(
    "text, reason",
    [
        # Alike, but for another unit: BaFin ads share their requirements and benefits.
        (_share(60).replace("Datenbanken", "Netze"), "the texts do not both say"),
        (_share(30), "the texts no longer match"),
    ],
)
def test_a_bafin_rewrite_that_changed_is_left_alone(path, capsys, copy, text, reason):
    _sql(path, "UPDATE job SET description_text = ? WHERE id = ?", text, copy)
    SCRIPT.main(["--apply"])
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith(f"#{copy}"))
    assert "skipped" in line and reason in line
    assert _sql(path, "SELECT duplicate_of FROM job WHERE id = ?", copy) == [(None,)]


def test_the_repair_workflow_accepts_the_script():
    from scripts import repair_guard

    assert repair_guard.check("merge_groups_hir1001.py") is None
