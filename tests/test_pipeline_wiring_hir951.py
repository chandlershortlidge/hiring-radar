"""The daily reading of jobs, wired end to end (HIR-951, found by mutation testing).

Each rule below was already tested on its own, but nothing checked that the daily run uses
it: what goes into the batch sent to the model, the title's level winning on saving, the
cut-off retry, an unfinished batch not blocking the rest, the limits on a batch run, and
the version kept with a dropped posting. Driven through the real `default_batch_fn` and
`default_extract_fn` with a fake Anthropic client, so no live call is made.
"""

import hashlib
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from app import db, pipeline
from app.extract import (
    LONG_MAX_TOKENS,
    MAX_TOKENS,
    Extraction,
    Seniority,
    extraction_input,
    extractor_version,
)
from app.ingest import ingest_one
from app.sources import Posting
from tests.test_pipeline_batch import TAX, USAGE, item

MODEL = "m"
QUIET = {"model": MODEL, "log": lambda *_: None}
TITLES = {1: "AI Engineer Alpha", 2: "ML Engineer Beta", 3: "Data Scientist Gamma"}


def text_of(job_id):
    # "must" keeps it from reading as a short summary, so no second question is asked.
    return f"You must know Python. Posting number {job_id} of three."


def message(skills=None, stop_reason="tool_use"):
    """A model answer, the shape `client.messages.create` and a batch item both carry."""
    if stop_reason == "max_tokens":
        return SimpleNamespace(stop_reason="max_tokens", content=[], usage=None)
    block = SimpleNamespace(type="tool_use", name="record_skills", input={"skills": skills})
    return SimpleNamespace(stop_reason=stop_reason, content=[block], usage=SimpleNamespace(**USAGE))


PYTHON = [item("python", "Python")]


def ok(skills=PYTHON):
    return SimpleNamespace(type="succeeded", message=message(skills))


def cut_off():
    return SimpleNamespace(type="succeeded", message=message(stop_reason="max_tokens"))


def blank():
    return SimpleNamespace(type="succeeded", message=message([]))


class FakeClient:
    """`messages.create` for direct reads, `messages.batches` for the Batch API.

    `answers` maps a custom_id to the batch item it returns (default: a good reading);
    `direct` is the queue of what each direct call returns or raises."""

    def __init__(self, answers=None, direct=None):
        self.answers = dict(answers or {})
        self.direct = list(direct or [])
        self.direct_calls: list[dict] = []
        self.submitted: list[list[dict]] = []
        self.status: dict[str, str] = {}
        self.items: dict[str, dict] = {}
        self.gone: set[str] = set()
        self.messages = SimpleNamespace(create=self._create, batches=self)

    def _create(self, **req):
        self.direct_calls.append(req)
        out = self.direct.pop(0) if self.direct else message(PYTHON)
        if isinstance(out, BaseException):
            raise out
        return out

    def create(self, requests):
        batch_id = f"msgbatch_new{len(self.submitted) + 1}"
        self.submitted.append(requests)
        self.status[batch_id] = "ended"
        self.items[batch_id] = {
            r["custom_id"]: self.answers.get(r["custom_id"], ok()) for r in requests
        }
        return SimpleNamespace(id=batch_id, processing_status="in_progress")

    def retrieve(self, batch_id):
        if batch_id in self.gone:
            raise anthropic.NotFoundError(
                "not found",
                response=httpx.Response(404, request=httpx.Request("GET", "https://x")),
                body=None,
            )
        return SimpleNamespace(id=batch_id, processing_status=self.status[batch_id])

    def results(self, batch_id):
        return iter(SimpleNamespace(custom_id=k, result=v) for k, v in self.items[batch_id].items())

    def sent_ids(self):
        return sorted(int(r["custom_id"]) for batch in self.submitted for r in batch)


def run_batch(conn, client, **kw):
    fn = pipeline.default_batch_fn(client, poll_interval=0)
    return pipeline.extract_pending(conn, TAX, batch=True, batch_fn=fn, **QUIET, **kw)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    for i, title in TITLES.items():
        ingest_one(
            conn=c,
            p=Posting("arbeitnow", f"a{i}", "", f"Co{i}", title, "Berlin", text_of(i)),
        )
    assert [r[0] for r in c.execute("SELECT id FROM job ORDER BY id")] == [1, 2, 3]
    return c


def read_version(conn, job_id):
    row = conn.execute("SELECT extracted_version FROM job WHERE id=?", (job_id,)).fetchone()
    return row[0] if row else "GONE"


def user_text(request):
    return request["messages"][0]["content"]


# --- 1. the model is sent the job's own title and text ------------------------------------


def test_each_batch_request_holds_its_own_jobs_title_text_and_the_model(conn):
    client = FakeClient()
    r = run_batch(conn, client)
    assert r.succeeded == 3
    (requests,) = client.submitted
    assert len(requests) == 3
    for req in requests:
        job_id = int(req["custom_id"])
        assert req["params"]["model"] == MODEL
        content = user_text(req["params"])
        assert TITLES[job_id] in content and text_of(job_id) in content
        for other in set(TITLES) - {job_id}:
            assert TITLES[other] not in content


def test_a_batch_reading_is_logged_against_the_text_with_its_title(conn):
    """The log ties a reading to the exact text sent: title on top, then the posting."""
    run_batch(conn, FakeClient())
    logged = dict(conn.execute("SELECT job_id, input_sha256 FROM extraction_log"))
    for job_id, title in TITLES.items():
        sent = extraction_input(title, text_of(job_id))
        assert title in sent
        assert logged[job_id] == hashlib.sha256(sent.encode()).hexdigest()


def test_a_direct_read_sends_the_jobs_title_text_and_the_model(conn):
    client = FakeClient()
    r = pipeline.extract_pending(conn, TAX, job_ids=[2], client=client, **QUIET)
    assert r.succeeded == 1
    (req,) = client.direct_calls
    assert req["model"] == MODEL
    assert TITLES[2] in user_text(req) and text_of(2) in user_text(req)


# --- 2. a level named in the title wins when an answer is saved ---------------------------


def _store(conn, job_id, seniority):
    ex = Extraction(
        seniority=seniority,
        extractor_version=extractor_version(TAX, MODEL),
        taxonomy_version=TAX.version,
    )
    pipeline.store_extraction(conn, job_id, ex, MODEL, "sent")
    return conn.execute(
        "SELECT seniority, seniority_basis FROM job WHERE id=?", (job_id,)
    ).fetchone()


def test_saving_a_junior_answer_for_a_senior_title_stores_senior(conn):
    conn.execute("UPDATE job SET title='Senior AI Engineer' WHERE id=1")
    conn.commit()
    row = _store(conn, 1, Seniority("junior", "inferred", "Python"))
    assert (row["seniority"], row["seniority_basis"]) == ("senior", "stated")


def test_saving_an_answer_with_no_level_takes_the_years_range_in_the_text(conn):
    conn.execute(
        "UPDATE job SET description_text='We want 3-5 years of experience with Python.' WHERE id=2"
    )
    conn.commit()
    row = _store(conn, 2, Seniority(None, None, None))
    assert (row["seniority"], row["seniority_basis"]) == ("mid", "inferred")


# --- 3. a cut-off answer is read again with more room -------------------------------------


def test_a_cut_off_batch_answer_is_read_again_with_the_long_limit(conn):
    client = FakeClient(answers={"2": cut_off()})
    r = run_batch(conn, client)
    (req,) = client.direct_calls
    assert req["max_tokens"] == LONG_MAX_TOKENS > MAX_TOKENS
    assert req["model"] == MODEL and TITLES[2] in user_text(req)
    assert r.succeeded == 3 and r.failed == []
    assert read_version(conn, 2) == extractor_version(TAX, MODEL)


def test_a_cut_off_answer_in_a_batch_from_an_earlier_run_is_read_again(conn):
    client = FakeClient()
    pipeline.record_batch(conn, "msgbatch_earlier", extractor_version(TAX, MODEL), [1, 2, 3])
    client.status["msgbatch_earlier"] = "ended"
    client.items["msgbatch_earlier"] = {"1": ok(), "2": cut_off(), "3": ok()}
    r = run_batch(conn, client)
    assert client.submitted == []  # collected, not sent again
    (req,) = client.direct_calls
    assert req["max_tokens"] == LONG_MAX_TOKENS
    assert r.succeeded == 3
    assert read_version(conn, 2) == extractor_version(TAX, MODEL)


def test_a_failed_retry_leaves_that_job_waiting_and_the_rest_stored(conn):
    client = FakeClient(answers={"2": cut_off()}, direct=[RuntimeError("connection lost")])
    r = run_batch(conn, client)
    assert len(client.direct_calls) == 1
    assert r.succeeded == 2 and [j for j, _ in r.failed] == [2]
    assert read_version(conn, 2) is None
    assert read_version(conn, 1) == read_version(conn, 3) == extractor_version(TAX, MODEL)


# --- 4. one unfinished batch does not block the others ------------------------------------


def _first_batch(conn, state, client):
    version = "an-older-version" if state == "stale" else extractor_version(TAX, MODEL)
    pipeline.record_batch(conn, "msgbatch_a", version, [1])
    if state == "gone":
        client.gone.add("msgbatch_a")
    if state == "processing":
        client.status["msgbatch_a"] = "in_progress"
        client.items["msgbatch_a"] = {}


@pytest.mark.parametrize("state", ["stale", "gone", "processing"])
def test_the_next_waiting_batch_is_collected_whatever_state_the_first_is_in(conn, state):
    client = FakeClient()
    _first_batch(conn, state, client)
    pipeline.record_batch(conn, "msgbatch_b", extractor_version(TAX, MODEL), [2, 3])
    client.status["msgbatch_b"] = "ended"
    client.items["msgbatch_b"] = {"2": ok(), "3": ok()}
    assert [b["batch_id"] for b in pipeline.open_batches(conn)] == ["msgbatch_a", "msgbatch_b"]

    run_batch(conn, client, wait_open_batches=False)

    assert 2 not in client.sent_ids() and 3 not in client.sent_ids()  # not paid for twice
    assert read_version(conn, 2) == read_version(conn, 3) == extractor_version(TAX, MODEL)
    outcome = dict(conn.execute("SELECT batch_id, outcome FROM extraction_batch"))
    assert outcome["msgbatch_b"] == "applied"


def test_a_stand_in_with_no_lookup_leaves_every_waiting_batchs_jobs_alone(conn):
    """A batch function that cannot look a batch up (a test's stand-in) keeps the jobs of
    every waiting batch out of the new one, not only the first's."""
    v = extractor_version(TAX, MODEL)
    pipeline.record_batch(conn, "msgbatch_a", v, [1])
    pipeline.record_batch(conn, "msgbatch_b", v, [2])
    sent = []

    def stand_in(requests):
        sent.extend(int(r["custom_id"]) for r in requests)
        return {r["custom_id"]: ok() for r in requests}

    pipeline.extract_pending(conn, TAX, batch=True, batch_fn=stand_in, **QUIET)
    assert sent == [3]


# --- 5. the limits on how much a batch run reads ------------------------------------------


def test_a_batch_run_limited_to_one_job_sends_one(conn):
    client = FakeClient()
    r = run_batch(conn, client, limit=1)
    assert len(client.sent_ids()) == 1 and r.attempted == 1


def test_a_batch_run_for_first_reads_only_leaves_the_re_reads(conn):
    conn.execute("UPDATE job SET extracted_version='an-older-version' WHERE id=1")
    conn.commit()
    version = extractor_version(TAX, MODEL)
    # Without the limit job 1 is in the queue as a re-read, so the limit is what keeps it out.
    assert 1 in [r["id"] for r in pipeline.jobs_needing_extraction(conn, version)]
    client = FakeClient()
    run_batch(conn, client, first_reads_only=True)
    assert client.sent_ids() == [2, 3]


# --- 6. a posting dropped as unreadable is remembered with the current version ------------


def _dropped_versions(conn):
    return dict(
        conn.execute("SELECT source_job_id, extractor_version FROM dropped_posting").fetchall()
    )


def test_a_second_blank_read_in_a_batch_drops_the_job_with_the_current_version(conn):
    conn.execute("UPDATE job SET blank_extractions=1 WHERE id=2")
    conn.commit()
    r = run_batch(conn, FakeClient(answers={"2": blank()}))
    v = extractor_version(TAX, MODEL)
    assert r.dropped == []
    assert [j for j, _ in r.marked_unreadable] == [2]
    assert conn.execute("SELECT unreadable_version FROM job WHERE id=2").fetchone()[0] == v
    assert conn.execute("SELECT blank_extractions FROM job WHERE id=2").fetchone()[0] == 0
    assert _dropped_versions(conn) == {}


def test_a_second_blank_read_in_an_earlier_runs_batch_is_dropped_with_the_current_version(conn):
    conn.execute("UPDATE job SET blank_extractions=1 WHERE id=2")
    conn.commit()
    client = FakeClient()
    v = extractor_version(TAX, MODEL)
    pipeline.record_batch(conn, "msgbatch_earlier", v, [1, 2, 3])
    client.status["msgbatch_earlier"] = "ended"
    client.items["msgbatch_earlier"] = {"1": ok(), "2": blank(), "3": ok()}
    r = run_batch(conn, client)
    assert r.dropped == []
    assert [j for j, _ in r.marked_unreadable] == [2]
    assert conn.execute("SELECT unreadable_version FROM job WHERE id=2").fetchone()[0] == v
    assert conn.execute("SELECT blank_extractions FROM job WHERE id=2").fetchone()[0] == 0
    assert _dropped_versions(conn) == {}
