"""HIR-878: job 2040 (Databricks EMEA forward deployed engineer) keeps only its own places.

Runs scripts/fix_places_hir878.py on a scratch database, with the board's fetch replaced by
a fixed list, so no network is used. The job is built as on the live site: its own London
posting, a closed folded-in posting the board no longer lists, and the Berlin, Munich and
Amsterdam places other roles added."""

import importlib.util
import sys
from pathlib import Path

import pytest

from app import db
from app.ingest import ingest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from test_split_folded_roles_hir621 import (  # noqa: E402
    CLOSED,
    EMEA,
    STAFF_BERLIN,
    _fold,
    _gh,
    _places,
)


def _script():
    spec = importlib.util.spec_from_file_location(
        "fix878", ROOT / "scripts" / "fix_places_hir878.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


@pytest.fixture
def job(conn):
    """Job 2040 after the split: London posting, one closed sighting, four places."""
    ingest(conn, [EMEA], when="2026-11-26T06:00:00Z")
    job_id = conn.execute("SELECT id FROM job").fetchone()[0]
    _fold(conn, job_id, _gh(CLOSED, "Gone", "Berlin"), places=["Berlin", "Munich", "Amsterdam"])
    return job_id


def _run(conn, job_id, listed, commit=True):
    return _script().fix(conn, fetch=lambda feed: list(listed), job_id=job_id, commit=commit)


def _removed(conn, job_id):
    return {
        r[0]
        for r in conn.execute("SELECT place FROM job_place_removed WHERE job_id = ?", (job_id,))
    }


def test_the_places_only_other_roles_named_are_taken_off(conn, job):
    assert _places(conn, job) == {"London", "Berlin", "Munich", "Amsterdam"}
    lines = _run(conn, job, [EMEA])
    assert _places(conn, job) == {"London"}
    assert _removed(conn, job) == {"Berlin", "Munich", "Amsterdam"}
    assert lines[-1] == "3 places taken off"


def test_a_later_sighting_naming_a_removed_place_does_not_put_it_back(conn, job):
    _run(conn, job, [EMEA])
    ingest(
        conn, [_gh(EMEA.source_job_id, EMEA.title, "London; Berlin")], when="2026-12-19T06:00:00Z"
    )
    assert "Berlin" not in _places(conn, job)


def test_the_dry_run_changes_nothing(conn, job):
    lines = _run(conn, job, [EMEA], commit=False)
    assert _places(conn, job) == {"London", "Berlin", "Munich", "Amsterdam"}
    assert _removed(conn, job) == set()
    assert "place Berlin taken off" in " ".join(lines)


def test_nothing_changes_while_another_role_is_still_on_the_job(conn, job):
    _fold(conn, job, STAFF_BERLIN)
    lines = _run(conn, job, [EMEA, STAFF_BERLIN])
    assert _places(conn, job) == {"London", "Berlin", "Munich", "Amsterdam"}
    assert any("apply the split repair first" in line for line in lines)


def test_nothing_changes_when_its_own_posting_is_not_listed(conn, job):
    lines = _run(conn, job, [])
    assert len(_places(conn, job)) == 4
    assert any("own posting is not listed" in line for line in lines)


def test_nothing_changes_when_the_board_fails_to_fetch(conn, job):
    def boom(feed):
        raise OSError("down")

    lines = _script().fix(conn, fetch=boom, job_id=job, commit=True)
    assert len(_places(conn, job)) == 4
    assert any("fetch failed" in line for line in lines)


def test_another_job_is_left_alone(conn, job):
    ingest(conn, [STAFF_BERLIN], when="2026-11-26T06:00:00Z")
    other = conn.execute("SELECT id FROM job WHERE id != ?", (job,)).fetchone()[0]
    lines = _run(conn, other, [EMEA, STAFF_BERLIN])
    assert _places(conn, other) == {"Berlin"}
    assert any("its title is not" in line for line in lines)


def test_running_it_twice_changes_nothing_the_second_time(conn, job):
    _run(conn, job, [EMEA])
    assert _run(conn, job, [EMEA])[-1] == "0 places taken off"


def test_the_repair_workflow_accepts_it():
    sys.path.insert(0, str(ROOT / "scripts"))
    import repair_guard

    assert repair_guard.check("fix_places_hir878.py") is None
