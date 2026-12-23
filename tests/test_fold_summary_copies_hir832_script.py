"""scripts/fold_summary_copies_hir832.py (HIR-832): a job board's summary copy is folded into
the full posting we store, after the full-text lookup's strict match is checked again. Dry
run by default, --apply writes, no job is removed, the full posting is the one kept, and a
pair that is another role, or whose fold would hide an open job, is held untouched."""

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import db, invariants, posting_check
from app import full_text as ft
from app.queries import apply_url

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT / "scripts"))

import fold_summary_copies_hir832 as fold  # noqa: E402
import repair_guard  # noqa: E402

CASES = json.loads((ROOT / "tests" / "fixtures" / "full_text_cases.json").read_text())


# One instant for every row the tests write (HIR-1145): reading the clock per row let two
# stamps meant to be equal straddle a second.
CLOCK = datetime.now(timezone.utc)


def _stamp(days_ago: float) -> str:
    return (CLOCK - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


NOW, DAY, OLD = _stamp(0), _stamp(1), _stamp(40)


@pytest.fixture(autouse=True)
def rarity(monkeypatch):
    """The real word counts: a test database has too few postings to tell a rare word."""
    r = ft.Rarity([])
    r.n = CASES["postings"]
    r.df.update(CASES["df"])
    monkeypatch.setattr(ft, "Rarity", lambda texts: r)


def add(c, job_id, company, title, text, place, *, seen=NOW, skills=0, source="jsearch"):
    c.execute(
        "INSERT INTO job (id, company, title, title_key, city, description_text,"
        " first_seen, last_seen) VALUES (?,?,?,'x',?,?,?,?)",
        (job_id, company, title, place, text, seen, seen),
    )
    c.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?,?)", (job_id, place))
    c.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?,?,?,?,?,?)",
        (job_id, source, f"s-{job_id}", f"https://x/{job_id}", seen, seen),
    )
    for n in range(skills):
        c.execute(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
            " taxonomy_version, extractor_version) VALUES (?,?,'required','x',3,'v1')",
            (job_id, f"skill{n}"),
        )


def summary(c, job_id, key, seen=DAY):
    """A board's summary copy, last seen a day ago unless said otherwise."""
    t = CASES["thin"][key]
    add(c, job_id, t["company"], t["title"], t["text"], t["places"][0], seen=seen)


def full(c, job_id, key, place, **kw):
    p = CASES["posting"][key]
    add(c, job_id, p["company"], p["title"], p["text"], place, skills=9, **kw)


@pytest.fixture
def path(tmp_path, monkeypatch):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    # The Anthropic summary (stored under the board's "URise") and Anthropic's own posting,
    # stored first: the full one is kept although the summary has the higher id here.
    summary(c, 10, "4064")
    full(c, 20, "safeguards", "Seattle")
    # A summary paired with another employer's posting: never folded.
    summary(c, 11, "2672")
    full(c, 21, "self", "San Francisco")
    # The full job closed 40 days ago; the open summary copy brings it back.
    summary(c, 12, "4197", seen=NOW)
    full(c, 22, "self", "Austin", seen=OLD)
    c.commit()
    c.close()
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    monkeypatch.setattr(fold, "PAIRS", ((10, 20), (11, 21), (12, 22)))
    return p


def state(path):
    with sqlite3.connect(path) as c:
        return {
            "jobs": dict(c.execute("SELECT id, duplicate_of FROM job")),
            "sources": sorted(c.execute("SELECT job_id, source_job_id FROM job_source")),
            "skills": sorted({r[0] for r in c.execute("SELECT job_id FROM skill_mention")}),
        }


def run(capsys, *args) -> str:
    assert fold.main(list(args)) == 0
    return capsys.readouterr().out


def test_the_dry_run_names_each_pair_with_both_texts_and_writes_nothing(path, capsys):
    before = state(path)
    out = run(capsys)
    assert "#10 -> #20: FOLDED into the full job;" in out
    assert "#11 -> #21: HELD, the strict match no longer holds (another employer)" in out
    assert "#12 -> #22: FOLDED into the full job (the full job is open again)" in out
    assert CASES["thin"]["4064"]["text"].split()[0] in out  # the summary, printed
    assert "summary #10 URise" in out and "full    #20 Anthropic" in out
    assert "dry run: 2 of 3 summary copies would be folded, nothing written" in out
    assert state(path) == before


def test_apply_keeps_the_full_posting_and_retires_the_summary_copy(path, capsys):
    out = run(capsys, "--apply")
    assert "applied: 2 of 3 summary copies folded into the full job" in out
    s = state(path)
    assert s["jobs"] == {10: 20, 20: None, 11: None, 21: None, 12: 22, 22: None}
    assert (20, "s-10") in s["sources"] and (22, "s-12") in s["sources"]
    assert (11, "s-11") in s["sources"]  # the held pair is untouched
    assert 20 in s["skills"] and 22 in s["skills"]  # the full posting's reading is kept
    with sqlite3.connect(path) as c:
        assert c.execute("SELECT count(*) FROM job").fetchone()[0] == 6  # no job removed


def test_a_fold_that_would_leave_the_job_closed_is_held_and_undone(path, capsys):
    with sqlite3.connect(path) as c:
        c.execute(
            # Found dead now, at its last sighting: a link counts as dead only from the
            # moment it was found dead (HIR-881), so a date in the future closes nothing.
            "INSERT INTO posting_check (job_id, url, checked_at, outcome, dead_at)"
            " VALUES (22, 'https://x/22', ?, 'gone', ?)",
            (NOW, NOW),
        )
    out = run(capsys, "--apply")
    assert (
        "#12 -> #22: HELD, the fold would leave the job closed though one of the two was open"
        in out
    )
    s = state(path)
    assert s["jobs"][12] is None and (12, "s-12") in s["sources"]
    assert s["jobs"][10] == 20  # the pair before it still folded


def test_a_pair_left_alone_after_reading_is_held(path, capsys, monkeypatch):
    monkeypatch.setattr(fold, "LEAVE_ALONE", frozenset({10}))
    out = run(capsys, "--apply")
    assert "#10 -> #20: HELD, left alone after reading both texts" in out
    assert state(path)["jobs"][10] is None


def test_a_second_run_reports_each_folded_pair_as_one_job(path, capsys):
    run(capsys, "--apply")
    out = run(capsys, "--apply")
    assert "#10 -> #20: already one job (#10 is retired into #20)" in out
    assert "applied: 0 of 3" in out


def test_a_missing_job_is_held(path, capsys, monkeypatch):
    monkeypatch.setattr(fold, "PAIRS", ((10, 99),))
    out = run(capsys)
    assert "#10 -> #99: HELD, job #99 is not in the database" in out


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("fold_summary_copies_hir832.py") is None


# HIR-968: the two faults found after HIR-832 merged.


def _pair(tmp_path, monkeypatch, *, copy_seen, full_seen, copy_source="jsearch"):
    """One pair, the Anthropic summary #10 and the full posting #20, with each job's
    (first, last) sighting given."""
    p = tmp_path / "pair.db"
    c = db.connect(p)
    db.migrate(c)
    summary(c, 10, "4064")
    full(c, 20, "safeguards", "Seattle")
    for job_id, (first, last), source in ((10, copy_seen, copy_source), (20, full_seen, "jsearch")):
        c.execute("UPDATE job SET first_seen=?, last_seen=? WHERE id=?", (first, last, job_id))
        c.execute(
            "UPDATE job_source SET source=?, first_seen=?, last_seen=? WHERE job_id=?",
            (source, first, last, job_id),
        )
    c.commit()
    c.close()
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    monkeypatch.setattr(fold, "PAIRS", ((10, 20),))
    return p


def _apply_link(path, job_id):
    with db.connect(path) as c:
        rows = c.execute(
            "SELECT source, url, first_seen, last_seen, folded FROM job_source WHERE job_id=?"
            " ORDER BY first_seen, id",
            (job_id,),
        ).fetchall()
        return apply_url([dict(r) for r in rows])


def _dates_broken(path) -> list:
    with db.connect(path) as c:
        return invariants.seen_backwards(c) + invariants.window_misses_sightings(c)


@pytest.mark.parametrize(
    "copy_seen, full_seen",
    [
        # The ticket's case: the copy found 12 days ago, the full job 9, both seen since,
        # the copy more recently.
        ((_stamp(12), NOW), (_stamp(9), _stamp(1))),
        # Seen as recently as each other, the copy first.
        ((_stamp(12), _stamp(1)), (_stamp(9), _stamp(1))),
        # The full job seen once, nine days ago; the copy again today.
        ((_stamp(12), NOW), (_stamp(9), _stamp(9))),
    ],
)
def test_after_a_fold_the_employers_link_stays_the_apply_link(
    tmp_path, monkeypatch, capsys, copy_seen, full_seen
):
    path = _pair(tmp_path, monkeypatch, copy_seen=copy_seen, full_seen=full_seen)
    out = run(capsys, "--apply")
    assert "#10 -> #20: FOLDED" in out
    assert state(path)["jobs"][10] == 20
    assert _apply_link(path, 20) == "https://x/20"
    with db.connect(path) as c:
        assert posting_check.due(c, NOW) == [(20, "https://x/20")]  # the link check too
        # The job's own window still spans both sightings, so it is as open as before.
        assert tuple(c.execute("SELECT first_seen, last_seen FROM job WHERE id=20").fetchone()) == (
            min(copy_seen[0], full_seen[0]),
            max(copy_seen[1], full_seen[1]),
        )
    assert _dates_broken(path) == []


def test_a_copy_whose_link_cannot_be_put_second_is_held(tmp_path, monkeypatch, capsys):
    # A copy from a complete feed outranks any search link: the fold is held, not made.
    path = _pair(
        tmp_path,
        monkeypatch,
        copy_seen=(DAY, DAY),
        full_seen=(_stamp(9), DAY),
        copy_source="greenhouse",
    )
    before = state(path)
    out = run(capsys, "--apply")
    assert "#10 -> #20: HELD, the summary copy's link would become the Apply link" in out
    assert state(path) == before


def test_a_closed_copy_never_closes_the_open_full_job(tmp_path, monkeypatch, capsys):
    # The copy's link was found dead; the full job is open and was never checked.
    path = _pair(tmp_path, monkeypatch, copy_seen=(_stamp(12), DAY), full_seen=(_stamp(9), NOW))
    with sqlite3.connect(path) as c:
        c.execute(
            "INSERT INTO posting_check (job_id, url, checked_at, outcome, dead_at)"
            " VALUES (10, 'https://x/10', ?, 'gone', ?)",
            (NOW, NOW),
        )
    before = state(path)
    out = run(capsys, "--apply")
    assert (
        "#10 -> #20: HELD, the fold would leave the job closed though one of the two was open"
        in out
    )
    assert state(path) == before
    with db.connect(path) as c:
        assert fold._is_open(c, 20, NOW)


def test_resighting_a_folded_copy_never_reclaims_the_apply_or_check_link(
    tmp_path, monkeypatch, capsys
):
    """HIR-1111: after folding a summary copy into the full posting, re-sighting the
    copy's link later refreshes its last_seen without letting it outrank the kept job's
    own link in job_detail, list_jobs, or posting_check.due."""
    from app import ingest, queries
    from app.sources import Posting

    path = _pair(
        tmp_path,
        monkeypatch,
        copy_seen=(_stamp(12), _stamp(2)),
        full_seen=(_stamp(9), _stamp(1)),
    )
    out = run(capsys, "--apply")
    assert "#10 -> #20: FOLDED" in out

    later = (CLOCK + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db.connect(path) as c:
        t = CASES["thin"]["4064"]
        resighted = ingest.ingest_one(
            c,
            Posting(
                source="jsearch",
                source_job_id="s-10",
                url="https://x/10",
                company=t["company"],
                title=t["title"],
                location_raw=t["places"][0],
                description_text=t["text"],
            ),
            when=later,
        )
        assert resighted.kind == ingest.STILL_LISTED and resighted.job_id == 20
        moved = c.execute(
            "SELECT last_seen, folded FROM job_source WHERE source_job_id = 's-10'"
        ).fetchone()
        assert moved["last_seen"] == later and moved["folded"] == 1
        assert _apply_link(path, 20) == "https://x/20"
        detail = queries.job_detail(c, 20, later, include_incubating=True)
        assert detail["apply_url"] == "https://x/20"
        assert all("folded" not in s for s in detail["sources"])
        listed = queries.list_jobs(c, queries.Filters(), later, include_incubating=True)["jobs"]
        row = next(j for j in listed if j["id"] == 20)
        assert row["apply_url"] == "https://x/20"
        assert all("folded" not in s for s in row["sources"])
        assert posting_check.due(c, later) == [(20, "https://x/20")]
