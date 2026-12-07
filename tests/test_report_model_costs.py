"""The read-only cost report (HIR-674)."""

import importlib.util
from pathlib import Path

from app.run_cost import Run

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "report_model_costs", ROOT / "scripts" / "report_model_costs.py"
)
rmc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rmc)


def run(kind, day, eur, read):
    return Run(1, kind, "claude-haiku-5-5", f"{day}T05:00:00", read, eur)


def test_summary_totals_by_kind_and_prices_the_daily_collection_per_posting():
    rows = [
        run("poll", "2026-12-01", 0.20, 40),
        run("poll", "2026-12-02", 0.30, 60),
        run("re-read", "2026-12-02", 3.0, 500),
    ]
    lines, poll_eur, polls = rmc.summary(rows, 7)
    text = "\n".join(lines)
    assert "€3.50 in 3 model runs" in text
    assert "2 runs on 2 days, €0.250 a run" in text
    assert "100 postings read, €0.0050 a posting" in text
    assert poll_eur == 0.5 and len(polls) == 2


def test_the_report_passes_the_repair_guard_and_writes_nothing():
    src = (ROOT / "scripts" / "report_model_costs.py").read_text()
    assert "--apply" in src
    for word in ("INSERT", "UPDATE", "DELETE", "commit("):
        assert word not in src
