"""scripts/merge_pairs_hir1259.py (HIR-1259): United Airlines' and Smartly.io's repeated listings
become one job each in every time window, the kept jobs keep their own Apply links, 166 stays its
own job, 165 is untouched, and any pair in doubt is skipped whole."""

from datetime import datetime, timedelta, timezone

import pytest

from app import db, invariants, queries
from app.ingest import now_iso
from scripts import merge_pairs_hir1259 as script
from scripts import repair_guard

UNITED, SMARTLY = script.PAIRS
COPIES = {1737: 1797, 918: 110}


def _stamp(days_ago):
    t = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _text(role, job_id, shared, phrase=""):
    """150 words: `shared` of the role's, the rest the job's own, then the phrase."""
    words = [f"{role}word{n}" for n in range(shared)]
    words += [f"job{job_id}own{n}" for n in range(150 - shared)]
    return " ".join([*words, phrase])


# id: company, title, text, places, source, url, first_days_ago, last_days_ago
JOBS = {
    1797: (
        "United Airlines",
        "Lead AI Process Engineer",
        _text("united", 1797, 110, UNITED.phrase),
        ("Chicago",),
        "jsearch",
        "https://careers.united.com/us/en/job/WHQ00027075/Lead-AI-Process-Engineer-Hybrid",
        30,
        18,
    ),
    1737: (
        "United Airlines",
        "Lead AI Process Engineer",
        _text("united", 1737, 110, UNITED.phrase),
        ("Chicago",),
        "jsearch",
        "https://www.jobleads.com/us/job/lead-ai-process-engineer-1737",
        31,
        29,
    ),
    110: (
        "Smartly.io",
        "Senior Machine Learning Engineer, AI Platform",
        _text("smartly", 110, 148, SMARTLY.phrase),
        ("Berlin",),
        "greenhouse",
        "https://job-boards.greenhouse.io/smartlyio/jobs/6020669004",
        65,
        0,
    ),
    918: (
        "Smartly.io",
        "Senior Machine Learning Engineer, AI Platform",
        _text("smartly", 918, 148, SMARTLY.phrase),
        ("Berlin",),
        "arbeitnow",
        "https://www.arbeitnow.com/jobs/companies/smartlyio/senior-ml-918",
        43,
        42,
    ),
    # Separate role on the same team — must stay its own job and never be touched.
    166: (
        "Smartly.io",
        "Senior Software Engineer - AI Platform",
        _text(
            "smartly",
            166,
            110,
            "We are looking for a Senior Software Engineer to join the AI Platform Team at Smartly!",
        ),
        ("Berlin",),
        "greenhouse",
        "https://job-boards.greenhouse.io/smartlyio/jobs/6126660004",
        65,
        0,
    ),
}


@pytest.fixture
def path(tmp_path, monkeypatch):
    path = tmp_path / "r.db"
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    c = db.connect(str(path))
    db.migrate(c)
    for job_id, (company, title, text, places, source, url, first_d, last_d) in JOBS.items():
        first, last = _stamp(first_d), _stamp(last_d)
        c.execute(
            "INSERT INTO job (id, company, title, title_key, description_text, first_seen,"
            " last_seen) VALUES (?, ?, ?, 'x', ?, ?, ?)",
            (job_id, company, title, text, first, last),
        )
        c.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (job_id, source, str(job_id), url, first, last),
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


def _in_window(path, window):
    rule, params = queries.job_set_clause(
        queries.Filters(window=window), now_iso(), include_legacy=True
    )
    return {r[0] for r in _sql(path, f"SELECT j.id FROM job j WHERE {rule}", *params)}


def _apply_link(path, job_id):
    cols = ("source", "url", "first_seen", "last_seen", "folded")
    rows = _sql(
        path, f"SELECT {', '.join(cols)} FROM job_source WHERE job_id = ? ORDER BY id", job_id
    )
    return queries.apply_url([dict(zip(cols, r, strict=True)) for r in rows])


def test_the_pairs_are_the_tickets():
    assert {p.copy: p.keep for p in script.PAIRS} == COPIES
    assert 166 not in COPIES and 166 not in COPIES.values()
    assert 165 not in COPIES and 165 not in COPIES.values()


def test_dry_run_writes_nothing(path, capsys):
    before = _rows_of(path, *JOBS)
    script.main([])
    assert "dry run: 2 of 2 copies would be folded, nothing written" in capsys.readouterr().out
    assert _rows_of(path, *JOBS) == before


def test_apply_leaves_one_job_per_opening_keeps_links_and_drops_no_row(path, capsys):
    script.main(["--apply"])
    assert "applied: 2 of 2 copies folded" in capsys.readouterr().out
    assert _open_ids(path) == {1797, 110, 166}
    assert _sql(path, "SELECT count(*) FROM job") == [(len(JOBS),)]
    retired = _sql(path, "SELECT id, duplicate_of FROM job WHERE duplicate_of IS NOT NULL")
    assert dict(retired) == COPIES
    assert _apply_link(path, 1797) == JOBS[1797][5]
    assert _apply_link(path, 110) == JOBS[110][5]
    # Moved source rows are marked folded = 1 so kept links stay ahead even if re-sighted.
    folded_flags = _sql(
        path, "SELECT url, folded FROM job_source WHERE job_id = 1797 ORDER BY folded, id"
    )
    assert folded_flags == [(JOBS[1797][5], 0), (JOBS[1737][5], 1)]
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


def test_kept_link_stays_first_even_when_summary_copy_was_seen_more_recently(path):
    _sql(path, "UPDATE job SET last_seen = ? WHERE id = 1737", _stamp(1))
    _sql(path, "UPDATE job_source SET last_seen = ? WHERE job_id = 1737", _stamp(1))
    script.main(["--apply"])
    assert _sql(path, "SELECT duplicate_of FROM job WHERE id = 1737") == [(1797,)]
    assert _apply_link(path, 1797) == JOBS[1797][5]


def test_smartly_166_stays_its_own_job_and_is_untouched(path):
    before = _rows_of(path, 166)
    script.main(["--apply"])
    assert _rows_of(path, 166) == before
    assert 166 in _open_ids(path)


def test_job_165_is_noted_read_only_and_never_modified(path, capsys):
    _sql(
        path,
        "INSERT INTO job (id, company, title, title_key, description_text, first_seen, last_seen,"
        " duplicate_of) VALUES (165, 'Smartly.io', 'Senior Machine Learning Engineer, AI Platform',"
        " 'x', 'retired', ?, ?, 110)",
        _stamp(65),
        _stamp(65),
    )
    before_165 = _rows_of(path, 165)
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert (
        "note: #165 (Smartly.io · Senior Machine Learning Engineer, AI Platform) is already retired into #110"
        in out
    )
    assert _rows_of(path, 165) == before_165


@pytest.mark.parametrize("renamed", [(1797,), (1737,), (1797, 1737)])
def test_united_folds_under_united_or_united_airlines(path, renamed):
    for job_id in renamed:
        _sql(path, "UPDATE job SET company = 'United' WHERE id = ?", job_id)
    script.main(["--apply"])
    assert _sql(path, "SELECT duplicate_of FROM job WHERE id = 1737") == [(1797,)]


def test_a_second_run_changes_nothing(path, capsys):
    script.main(["--apply"])
    before = _rows_of(path, *JOBS)
    capsys.readouterr()
    script.main(["--apply"])
    out = capsys.readouterr().out
    assert "already one job (#1737 is retired into #1797)" in out
    assert "already one job (#918 is retired into #110)" in out
    assert "applied: 0 of 2" in out
    assert _rows_of(path, *JOBS) == before


@pytest.mark.parametrize("pair, other", [(UNITED, SMARTLY), (SMARTLY, UNITED)])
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
    if value is None:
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
    assert repair_guard.check("merge_pairs_hir1259.py") is None
