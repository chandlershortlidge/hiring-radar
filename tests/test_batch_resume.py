"""A batch a poll submits is written down before the wait, and a later run collects it
instead of paying for the same jobs again (HIR-577). The Anthropic client is a fake with
`messages.batches.create / retrieve / results`, driven through the real `default_batch_fn`
— no live call anywhere here.
"""

import json
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from app import db, pipeline
from app.extract import extractor_version
from app.ingest import ingest_one
from app.sources import Posting
from tests.test_pipeline_batch import TAX, item, succeeded

QUIET = {"model": "m", "log": lambda *_: None, "batch": True}


class Killed(Exception):
    """The process dying while it waits on a submitted batch."""


class FakeBatches:
    def __init__(self):
        self.created: list[list[dict]] = []
        self.status: dict[str, str] = {}
        self.items: dict[str, list] = {}
        self.gone: set[str] = set()
        self.die_after_create = False
        self.end_on_create = False  # a batch that has finished by the time the run first looks

    def _check(self, batch_id):
        if batch_id in self.gone:
            raise anthropic.NotFoundError(
                "not found",
                response=httpx.Response(404, request=httpx.Request("GET", "https://x")),
                body=None,
            )

    def create(self, requests):
        batch_id = f"msgbatch_new{len(self.created) + 1}"
        self.created.append(requests)
        self.status[batch_id] = "ended" if self.end_on_create else "in_progress"
        self.items[batch_id] = [
            SimpleNamespace(custom_id=r["custom_id"], result=succeeded([item("python", "Python")]))
            for r in requests
        ]
        return SimpleNamespace(id=batch_id, processing_status="in_progress")

    def retrieve(self, batch_id):
        self._check(batch_id)
        if self.die_after_create:
            raise Killed()
        return SimpleNamespace(id=batch_id, processing_status=self.status[batch_id])

    def results(self, batch_id):
        self._check(batch_id)
        return iter(self.items[batch_id])


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    for i in range(3):
        ingest_one(
            conn=c,
            p=Posting(
                "arbeitnow", f"a{i}", "", f"Co{i}", "AI Engineer", "Berlin", f"Python job {i}"
            ),
        )
    return c


@pytest.fixture
def batches():
    return FakeBatches()


def batch_fn(batches):
    client = SimpleNamespace(messages=SimpleNamespace(batches=batches))
    return pipeline.default_batch_fn(client, poll_interval=0)


def unread(conn):
    return conn.execute("SELECT count(*) FROM job WHERE extracted_version IS NULL").fetchone()[0]


def test_a_killed_run_is_collected_by_the_next_and_nothing_is_resubmitted(conn, batches):
    batches.die_after_create = True
    with pytest.raises(Killed):
        pipeline.extract_pending(conn, TAX, batch_fn=batch_fn(batches), **QUIET)
    # Written down before the wait, so the kill did not lose it.
    row = conn.execute("SELECT * FROM extraction_batch").fetchone()
    assert row["batch_id"] == "msgbatch_new1" and row["applied_at"] is None
    assert sorted(json.loads(row["job_ids_json"])) == [1, 2, 3]
    assert row["version"] == extractor_version(TAX, "m")
    assert unread(conn) == 3
    assert pipeline.open_batch_lines(conn)[0].startswith("msgbatch_new1")

    batches.die_after_create = False
    batches.status["msgbatch_new1"] = "ended"
    r = pipeline.extract_pending(conn, TAX, batch_fn=batch_fn(batches), **QUIET)
    assert len(batches.created) == 1  # nothing submitted a second time
    assert (r.attempted, r.succeeded, r.mentions) == (3, 3, 3)
    assert r.cost_eur > 0  # what the killed run paid is recorded now
    assert unread(conn) == 0
    assert conn.execute("SELECT outcome FROM extraction_batch").fetchone()[0] == "applied"
    assert pipeline.open_batch_lines(conn) == ["no batches waiting to be collected"]


def test_a_finished_run_closes_its_own_batch(conn, batches):
    batches.end_on_create = True
    r = pipeline.extract_pending(conn, TAX, batch_fn=batch_fn(batches), **QUIET)
    assert r.succeeded == 3
    assert pipeline.open_batches(conn) == []
    assert conn.execute("SELECT outcome FROM extraction_batch").fetchone()[0] == "applied"


def test_a_batch_anthropic_no_longer_knows_is_marked_and_its_jobs_requeued(conn, batches):
    pipeline.record_batch(conn, "msgbatch_lost", extractor_version(TAX, "m"), [1, 2, 3])
    batches.gone.add("msgbatch_lost")
    batches.end_on_create = True
    r = pipeline.extract_pending(conn, TAX, batch_fn=batch_fn(batches), **QUIET)
    assert (
        conn.execute(
            "SELECT outcome FROM extraction_batch WHERE batch_id='msgbatch_lost'"
        ).fetchone()[0]
        == "gone"
    )
    assert len(batches.created) == 1 and len(batches.created[0]) == 3  # re-queued, read afresh
    assert r.succeeded == 3 and unread(conn) == 0


def test_a_batch_still_processing_keeps_its_jobs_out_of_a_new_batch_when_not_waiting(conn, batches):
    pipeline.record_batch(conn, "msgbatch_earlier", extractor_version(TAX, "m"), [1, 2])
    batches.status["msgbatch_earlier"] = "in_progress"
    batches.items["msgbatch_earlier"] = []
    batches.end_on_create = True
    pipeline.extract_pending(
        conn, TAX, batch_fn=batch_fn(batches), wait_open_batches=False, **QUIET
    )
    assert [r["custom_id"] for r in batches.created[0]] == ["3"]
    assert [b["batch_id"] for b in pipeline.open_batches(conn)] == ["msgbatch_earlier"]


def test_a_half_applied_batch_does_not_store_a_job_twice(conn, batches):
    """Killed after some results were stored: collecting again reads only the rest."""
    v = extractor_version(TAX, "m")
    pipeline.record_batch(conn, "msgbatch_earlier", v, [1, 2, 3])
    batches.status["msgbatch_earlier"] = "ended"
    batches.items["msgbatch_earlier"] = [
        SimpleNamespace(custom_id=str(i), result=succeeded([item("python", "Python")]))
        for i in (1, 2, 3)
    ]
    conn.execute("UPDATE job SET extracted_version = ? WHERE id = 1", (v,))
    conn.commit()
    r = pipeline.extract_pending(conn, TAX, batch_fn=batch_fn(batches), **QUIET)
    assert r.attempted == 2 and batches.created == []


def test_a_batch_from_an_older_extractor_version_is_closed_unread(conn, batches):
    pipeline.record_batch(conn, "msgbatch_old", "some-older-version", [1, 2, 3])
    batches.end_on_create = True
    r = pipeline.extract_pending(conn, TAX, batch_fn=batch_fn(batches), **QUIET)
    assert (
        conn.execute(
            "SELECT outcome FROM extraction_batch WHERE batch_id='msgbatch_old'"
        ).fetchone()[0]
        == "stale_version"
    )
    assert r.succeeded == 3 and len(batches.created) == 1
