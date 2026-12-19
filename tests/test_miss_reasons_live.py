"""scripts/miss_reasons_live.py (HIR-295): the missed-job reasons on the live database,
with "other" split into job board or recruiter copies and the rest; read-only."""

import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest

from app import db
from app.check import JOB_BOARD, NOT_IN_SOURCES, OTHER

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "miss_reasons_live", ROOT / "scripts" / "miss_reasons_live.py"
)
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)


def _row(c, url, at, reason, system, detail=""):
    c.execute(
        "INSERT INTO url_check (url, checked_at, verdict, feed_had_it, reason, reason_detail,"
        " careers_system) VALUES (?, ?, 'not_found', 0, ?, ?, ?)",
        (url, at, reason, detail, system),
    )


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "live.db"
    c = db.connect(p)
    db.migrate(c)
    _row(c, "https://www.get-in-it.de/jobs/1", "2026-11-20T08:00:00Z", OTHER, JOB_BOARD)
    _row(c, "https://www.get-in-it.de/jobs/2", "2026-11-21T08:00:00Z", OTHER, JOB_BOARD)
    _row(c, "https://www.michaelpage.de/job/3", "2026-12-01T08:00:00Z", OTHER, JOB_BOARD)
    _row(
        c,
        "https://boards.greenhouse.io/acme/jobs/4",
        "2026-12-02T08:00:00Z",
        OTHER,
        "greenhouse",
        "closed or re-posted under a new id on board greenhouse:acme",
    )
    _row(c, "https://jobs.ashbyhq.com/zeta/5", "2026-12-03T08:00:00Z", NOT_IN_SOURCES, "ashby")
    # Before the four weeks: not counted.
    _row(c, "https://www.thryvetalent.com/job/6", "2026-11-01T08:00:00Z", OTHER, JOB_BOARD)
    c.commit()
    c.close()
    return p


def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


@pytest.mark.parametrize("args", [[], ["--apply"]])
def test_it_splits_other_since_the_day_and_writes_nothing(path, monkeypatch, capsys, args):
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    before = digest(path)
    assert live.main(args) == 0
    out = capsys.readouterr().out
    assert out.strip().splitlines()[-1] == "OTHER-SPLIT: since=2026-11-13 other=4 job_board=3"
    assert "- www.get-in-it.de: 2" in out
    assert "- www.michaelpage.de: 1" in out
    assert "closed or re-posted under a new id on board greenhouse:acme: 1" in out
    assert "thryvetalent" not in out
    assert "5 checked URLs from 2026-11-13" in out  # the miss-reasons report comes first
    assert digest(path) == before


def test_since_can_be_moved_back(path, monkeypatch, capsys):
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    assert live.main(["--since", "2026-10-01"]) == 0
    assert capsys.readouterr().out.strip().endswith("other=5 job_board=4")


def test_no_database_counts_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HIRING_RADAR_DB", str(tmp_path / "none.db"))
    assert live.main([]) == 2
    assert "nothing counted" in capsys.readouterr().out


def test_the_repair_workflow_accepts_it():
    assert repair_guard.check("miss_reasons_live.py") is None


def _miss(url, detail):
    from app import misses

    return misses.Miss(
        url, "2026-12-01T08:00:00Z", None, None, JOB_BOARD, OTHER, detail, False, "inbox", ""
    )


def test_an_indeed_alert_with_its_own_detail_is_not_counted_as_a_board_copy():
    """HIR-1186: every Indeed alert's job is saved under an Indeed address, so the site
    alone would count a job "closed or re-posted" on its company's board as a copy."""
    board, rest = live.other_split(
        [
            _miss("https://de.indeed.com/viewjob?jk=1", "no company link found"),
            _miss("https://de.indeed.com/viewjob?jk=2", ""),
            _miss(
                "https://www.get-in-it.de/jobs/3",
                "posted on a job board or recruiter site (www.get-in-it.de)",
            ),
            _miss(
                "https://de.indeed.com/viewjob?jk=4",
                "closed or re-posted under a new id on board greenhouse:acme",
            ),
        ]
    )
    assert [m.url[-1] for m in board] == ["1", "2", "3"]
    assert [m.url[-1] for m in rest] == ["4"]
