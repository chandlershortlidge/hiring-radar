"""scripts/reread_cost_live.py (HIR-1003): the live re-read cost, measured through the repair
workflow, read-only, ending in the one line the lead agent's picker reads."""

import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest

from app import db
from app.ingest import ingest_one
from app.sources import Posting

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import lead_pick  # noqa: E402
import repair_guard  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "reread_cost_live", ROOT / "scripts" / "reread_cost_live.py"
)
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "live.db"
    c = db.connect(p)
    db.migrate(c)
    for i in range(3):
        ingest_one(
            conn=c,
            p=Posting("arbeitnow", f"a{i}", "", f"Co{i}", "AI Engineer", "Berlin", f"Python {i}"),
        )
    c.commit()
    c.close()
    return p


def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


@pytest.mark.parametrize("args", [[], ["--apply"]])
def test_it_prints_the_report_and_the_pickers_line_and_writes_nothing(
    path, monkeypatch, capsys, args
):
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    before = digest(path)
    assert live.main(args) == 0
    out = capsys.readouterr().out
    assert "would re-read 3 jobs" in out
    found = lead_pick.MEASURED_LINE.findall(out)
    assert len(found) == 1 and found[0][1] == "3"
    # Too few paid readings in a fresh database: a guess, which the picker does not use.
    assert found[0][2] == "no"
    assert digest(path) == before


def test_no_database_measures_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HIRING_RADAR_DB", str(tmp_path / "missing.db"))
    assert live.main([]) == 2
    out = capsys.readouterr().out
    assert "nothing measured" in out and not lead_pick.MEASURED_LINE.findall(out)


def test_the_repair_workflow_accepts_it():
    assert repair_guard.check("reread_cost_live.py") is None
