"""The made-up demo database (scripts/seed_demo.py) is what before/after screenshots use when
no live site is reachable. Its dates used to be fixed to 17 October 2026; two months on,
every demo job counted as closed and the pictures showed empty lists (HIR-1229). These
guard that the demo's dates follow the day it is made."""

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import db
from app import queries as q
from app.ingest import now_iso

ROOT = Path(__file__).resolve().parent.parent


def _seed_module():
    spec = importlib.util.spec_from_file_location("seed_demo", ROOT / "scripts/seed_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    path = tmp_path_factory.mktemp("demo") / "demo.db"
    mp = pytest.MonkeyPatch()
    mp.setenv("HIRING_RADAR_DB", str(path))
    try:
        _seed_module().main()
    finally:
        mp.undo()
    conn = db.connect(path)
    yield conn
    conn.close()


@pytest.mark.parametrize("city", ["Berlin", "San Francisco"])
def test_a_demo_made_today_lists_open_jobs_in_each_city(demo, city):
    page = q.list_jobs(demo, q.Filters(cities=(city,)), now_iso())
    assert page["total"] > 0, f"no open demo jobs in {city}"


def test_the_demo_dates_count_back_from_today_not_a_fixed_day(demo):
    newest = demo.execute("SELECT max(first_seen) FROM job").fetchone()[0]
    newest = datetime.strptime(newest, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    assert datetime.now(timezone.utc) - newest < timedelta(days=2)


def test_the_demo_day_moves_with_the_calendar():
    """A year on, the demo still dates its jobs from that day, and within one day it is the
    same moment, so two demos made the same day match."""
    later = datetime(2027, 12, 19, 15, 42, 7, tzinfo=timezone.utc)
    assert _seed_module().demo_now(later) == datetime(2027, 12, 19, tzinfo=timezone.utc)
    assert _seed_module().demo_now(later.replace(hour=1)) == _seed_module().demo_now(later)
