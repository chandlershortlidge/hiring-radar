"""HIR-965: the read-only report of every same-title pair on a recruiter's own board.

Runs scripts/recruiter_pairs_hir965.py on a scratch database and a fixed board, so no
network is used, and checks that it writes nothing and that the repair workflow accepts it."""

import importlib.util
import sys
from pathlib import Path

import pytest

from app import db
from app.ingest import ingest_one
from app.sources import Posting
from tests.test_dedup_hir965 import OTHER_CLIENT, POSTED, REPOST, TITLE

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

CLERA = {"type": "ashby", "enabled": True, "token": "clera", "company": "Clera"}
ACME = {"type": "ashby", "enabled": True, "token": "acme", "company": "Acme"}


def _script():
    spec = importlib.util.spec_from_file_location(
        "pairs965", ROOT / "scripts" / "recruiter_pairs_hir965.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _p(sid, text, company="Clera", title=TITLE):
    return Posting(
        "ashby", sid, f"https://jobs.ashbyhq.com/x/{sid}", company, title, "San Francisco", text
    )


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "t.db"
    c = db.connect(p)
    db.migrate(c)
    ingest_one(c, _p("a1", POSTED))
    ingest_one(c, _p("c3", OTHER_CLIENT))
    ingest_one(c, _p("x1", POSTED, company="Acme"))  # not a recruiter: left out
    c.close()
    return p


def test_the_report_lists_each_pair_with_its_figures_and_verdict(path):
    mod = _script()
    board = [
        _p("a1", POSTED),
        _p("b2", REPOST),
        _p("c3", OTHER_CLIENT),
        _p("d4", POSTED, title="Other"),
    ]
    fetched = []

    def fetch(feed):
        fetched.append(feed["token"])
        return board

    conn = db.connect_readonly(path)
    lines = mod.measure(conn, [CLERA, ACME], "2099-01-01T00:00:00Z", fetch=fetch)
    conn.close()
    text = "\n".join(lines)
    assert fetched == ["clera"]  # only a recruiter's own board is fetched
    board_part = text.split("board ashby:clera")[1]
    assert "3 same-title pairs" in board_part
    assert board_part.count(" · one job · ") == 1  # the repost
    assert board_part.count(" · two jobs · ") == 2  # the other client, against each
    assert "least alike counted as one: 0.35" in board_part
    assert "most alike kept apart: 0.014" in board_part


def test_open_stored_jobs_are_paired_too(path):
    mod = _script()
    conn = db.connect_readonly(path)
    now = conn.execute("SELECT max(last_seen) FROM job").fetchone()[0]
    found = mod.pairs(mod.stored(conn, now))
    conn.close()
    assert len(found) == 1 and not found[0]["one_job"]


def test_a_board_that_fails_to_fetch_is_reported(path):
    mod = _script()

    def fetch(feed):
        raise TimeoutError

    conn = db.connect_readonly(path)
    lines = mod.measure(conn, [CLERA], "2099-01-01T00:00:00Z", fetch=fetch)
    conn.close()
    assert lines[-1] == "board ashby:clera (Clera): fetch failed (TimeoutError)"


def test_it_writes_nothing_and_the_repair_workflow_accepts_it(path, monkeypatch, capsys):
    mod = _script()
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    monkeypatch.setattr(mod.poll, "load_feeds", lambda: [])
    before = path.read_bytes()
    assert mod.main(["--apply"]) == 0
    assert path.read_bytes() == before
    assert "open stored jobs" in capsys.readouterr().out
    assert repair_guard.check("recruiter_pairs_hir965.py") is None


def test_no_database_measures_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HIRING_RADAR_DB", str(tmp_path / "none.db"))
    assert _script().main([]) == 2
    assert "nothing measured" in capsys.readouterr().out
