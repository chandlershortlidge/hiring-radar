"""Build the bench's database: every bench posting through the real daily collection.

    uv run python -m testbench.build --db /tmp/bench/bench.db --manifest /tmp/bench/manifest.json

Does: start from an empty database, then run the same command the server runs every
morning (`python -m app poll`), twice, with three things swapped out: the list of feeds
(the bench's fake boards instead of config/feeds.json), the boards' answers
(testbench/fake_board.py) and the model (testbench/fake_model.py, recorded answers). The
first collection runs on a clock set COLLECTION_GAP_DAYS back, as if it were an earlier
morning's; the second runs now. A posting whose case `closes` is on its board only the
first time, so the second collection leaves it unseen for longer than the site's open
rule allows (app/queries.py FEED_OPEN_DAYS), and the site counts it closed: closed by the
real collection and the real open rule, as on the live site (HIR-1240). Then writes a
manifest: for each case, which stored job its posting became, if any. The browser suite
reads the manifest to know which job page to open.
Does NOT: use the real database, a real board, a real model or any key. It refuses to
build onto a file named like the real database, and makes any attempt to build the real
Anthropic client an error for the rest of the process.

Invariants: the second collection stores nothing new and reads nothing again (the
collection's own "safe to run twice" rule); every model answer came from a recording.
"""

import argparse
import json
import os
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from testbench import fake_board
from testbench.cases import Case, load_cases
from testbench.fake_model import FakeModel

NOT_A_KEY = "bench-not-a-real-key"
# How long before the second collection the first one runs: longer than the site keeps a job
# open after its board last listed it (app/queries.py FEED_OPEN_DAYS, 2), and well inside
# "This week", the 30-day window and every other age the pages show.
COLLECTION_GAP_DAYS = 3


class BenchBuildError(RuntimeError):
    pass


def _refuse_real_client(*_a, **_k):
    raise BenchBuildError("the bench makes no model calls: the real client must never be built")


def _prepare_environment(db_path: Path) -> None:
    """Before the app is imported: it reads its database path and `.env` at import, and a
    variable that is already set is never replaced by `.env` (app/env.py)."""
    if db_path.name == "hiring-radar.db":
        raise BenchBuildError("refusing to build the bench onto the real database's file name")
    os.environ["HIRING_RADAR_DB"] = str(db_path)
    os.environ["ANTHROPIC_API_KEY"] = NOT_A_KEY
    os.environ["LANGSMITH_API_KEY"] = ""  # no tracing: nothing leaves this machine
    os.environ.pop("HIRING_RADAR_FACTS", None)  # the facts reading is part of what is tested


@contextmanager
def _clock_set_back(days: int):
    """Every part of the app that stamps a time through `ingest.now_iso` reads a clock set
    `days` back while this is open: the collection, the reading, the stored sightings."""
    from app import ingest

    real = ingest.now_iso

    def earlier() -> str:
        when = datetime.now(timezone.utc) - timedelta(days=days)
        return when.strftime("%Y-%m-%dT%H:%M:%SZ")

    def holding(clock):
        return [
            m
            for name, m in list(sys.modules.items())
            if (name == "app" or name.startswith("app.")) and getattr(m, "now_iso", None) is clock
        ]

    for m in holding(real):
        m.now_iso = earlier
    try:
        yield
    finally:
        # A module first imported inside took the set-back clock from `ingest`: it goes too.
        for m in holding(earlier):
            m.now_iso = real


def _collect(cases: list[Case], db_path: Path, log=print) -> FakeModel:
    _prepare_environment(db_path)
    import anthropic

    import app.__main__ as cli
    from app import extract, job_facts, pipeline, sources
    from app.sources import ashby, greenhouse, lever

    model = FakeModel(cases)
    bench_feeds = fake_board.feeds(cases)

    anthropic.Anthropic = _refuse_real_client
    for module in (extract, pipeline, job_facts, cli):
        module.make_client = lambda: model
    cli.load_feeds = lambda: bench_feeds
    cli.DB_PATH = db_path

    for run in (1, 2):
        fetch_json = fake_board.fetch_json_for(cases, collection=run)
        for module in (sources, greenhouse, ashby, lever):
            module.fetch_json = fetch_json
        sources.fetch_text = fetch_json
        before = model.calls
        log(f"--- collection {run} ---")
        if run == 1:
            with _clock_set_back(COLLECTION_GAP_DAYS):
                cli.main(["poll"])
        else:
            cli.main(["poll"])
        if run == 2 and model.calls != before:
            raise BenchBuildError(
                f"the second collection asked the model {model.calls - before} more time(s);"
                " a collection must be safe to run twice"
            )
    return model


def manifest(conn: sqlite3.Connection, cases: list[Case]) -> dict:
    """case id -> the stored job(s) its posting became. `job_ids` is empty when the posting
    was turned away; it holds more than one id only when copies were not folded together."""
    out = {}
    for c in cases:
        rows = conn.execute(
            "SELECT DISTINCT job_id FROM job_source WHERE source = ? AND source_job_id = ?"
            " ORDER BY job_id",
            (c.system, c.id),
        ).fetchall()
        out[c.id] = {
            "job_ids": [r[0] for r in rows],
            "visitor_sees": c.visitor_sees,
            "expect": c.expect,
            "bug": c.bug,
            "expected_to_fail": c.expected_to_fail,
            "wrong_today": list(c.wrong_today),
            "closes": c.closes,
        }
    return out


def build(db_path: Path, manifest_path: Path, cases: list[Case] | None = None, log=print) -> dict:
    cases = load_cases() if cases is None else cases
    db_path.parent.mkdir(parents=True, exist_ok=True)
    for leftover in (db_path, Path(f"{db_path}-wal"), Path(f"{db_path}-shm")):
        leftover.unlink(missing_ok=True)
    model = _collect(cases, db_path, log)
    conn = sqlite3.connect(db_path)
    try:
        found = manifest(conn, cases)
        jobs = conn.execute("SELECT count(*) FROM job").fetchone()[0]
    finally:
        conn.close()
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps({"cases": found}, indent=2, ensure_ascii=False) + "\n")
    log(f"bench built: {len(cases)} cases, {jobs} jobs stored, {model.calls} recorded answers used")
    return found


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--manifest", type=Path, required=True)
    args = ap.parse_args(argv)
    try:
        build(args.db, args.manifest)
    except BenchBuildError as e:
        sys.exit(f"bench build failed: {e}")


if __name__ == "__main__":
    main()
