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
        self.on_create = None
        self.on_retrieve = None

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
        if self.on_create is not None:
            self.on_create(batch_id, requests)
        return SimpleNamespace(id=batch_id, processing_status="in_progress")

    def retrieve(self, batch_id):
        self._check(batch_id)
        if self.on_retrieve is not None:
            self.on_retrieve(batch_id)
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


# --- HIR-897: stale batch results when posting text changes in flight ----------------------


def _cut_off_item():
    return SimpleNamespace(
        type="succeeded",
        message=SimpleNamespace(
            stop_reason="max_tokens",
            content=[],
            usage=SimpleNamespace(
                input_tokens=10,
                output_tokens=10,
                cache_read_input_tokens=0,
                cache_creation_input_tokens=0,
            ),
        ),
    )


def _batch_fn_with_spies(batches):
    fn = batch_fn(batches)
    calls = {"long": [], "summary": []}

    def long_read(text, tax, model):
        calls["long"].append(text)
        raise AssertionError("long_read_fn must not be called for a stale job")

    def summary_read(reading, text, tax, model):
        calls["summary"].append(text)
        raise AssertionError("summary_read_fn must not be called for a stale job")

    fn.long_read = long_read
    fn.summary_read = summary_read
    return fn, calls


def _assert_job_untouched_with_full_text(conn, job_id, full_body, version):
    row = conn.execute(
        "SELECT description_text, extracted_version, read_version, blank_extractions"
        " FROM job WHERE id = ?",
        (job_id,),
    ).fetchone()
    assert row["description_text"] == full_body
    assert row["extracted_version"] is None
    assert row["read_version"] is None
    assert row["blank_extractions"] == 0
    assert (
        conn.execute("SELECT count(*) FROM skill_mention WHERE job_id = ?", (job_id,)).fetchone()[0]
        == 0
    )
    assert (
        conn.execute("SELECT count(*) FROM extraction_log WHERE job_id = ?", (job_id,)).fetchone()[
            0
        ]
        == 0
    )
    due = [r["id"] for r in pipeline.jobs_needing_extraction(conn, version)]
    assert job_id in due


def test_hir897_ordering1_resumed_batch_skips_jobs_whose_text_was_replaced(conn, batches):
    """Earlier run submits summary batch and dies; full text replaces summaries before resume."""
    from app import full_text, langsmith_live
    from app.extract import extraction_input

    v = extractor_version(TAX, "m")
    full_1 = "Full employer posting for job 1 describing Rust, Docker, and Kubernetes in detail."
    full_2 = "Full employer posting for job 2 describing PyTorch, CUDA, and distributed training."
    old_1 = conn.execute("SELECT description_text FROM job WHERE id = 1").fetchone()[0]
    old_2 = conn.execute("SELECT description_text FROM job WHERE id = 2").fetchone()[0]
    title_1 = conn.execute("SELECT title FROM job WHERE id = 1").fetchone()[0]
    expected_hash_1 = pipeline._input_sha256(extraction_input(title_1, old_1))

    batches.die_after_create = True
    with pytest.raises(Killed):
        pipeline.extract_pending(conn, TAX, batch_fn=batch_fn(batches), **QUIET)

    stored_hashes = json.loads(
        conn.execute("SELECT input_hashes_json FROM extraction_batch").fetchone()[0]
    )
    assert stored_hashes["1"] == expected_hash_1

    # Replace job 1 (cut-off result -> would hit long_read_fn) and job 2 (0-skill -> would hit summary_read_fn).
    assert full_text._set_text(conn, 1, old_1, full_1)
    assert full_text._set_text(conn, 2, old_2, full_2)
    batches.die_after_create = False
    batches.status["msgbatch_new1"] = "ended"
    batches.items["msgbatch_new1"] = [
        SimpleNamespace(custom_id="1", result=_cut_off_item()),
        SimpleNamespace(custom_id="2", result=succeeded([])),
        SimpleNamespace(custom_id="3", result=succeeded([item("python", "Python")])),
    ]

    fn, calls = _batch_fn_with_spies(batches)
    report = pipeline.ExtractReport()
    pipeline.resume_open_batches(
        conn, TAX, fn, "m", lambda *_: None, langsmith_live.Run(None), report, wait=True
    )

    assert calls == {"long": [], "summary": []}
    assert (report.attempted, report.succeeded, report.mentions) == (1, 1, 1)
    _assert_job_untouched_with_full_text(conn, 1, full_1, v)
    _assert_job_untouched_with_full_text(conn, 2, full_2, v)
    assert conn.execute("SELECT extracted_version FROM job WHERE id = 3").fetchone()[0] == v


def test_hir897_ordering2_current_run_batch_skips_jobs_replaced_while_waiting(conn, batches):
    """Current-run batch sees description_text replaced while waiting for results."""
    from app import full_text

    v = extractor_version(TAX, "m")
    full_1 = "Full posting text replacing summary for job 1 while the current batch runs."
    full_2 = "Full posting text replacing summary for job 2 while the current batch runs."
    old_1 = conn.execute("SELECT description_text FROM job WHERE id = 1").fetchone()[0]
    old_2 = conn.execute("SELECT description_text FROM job WHERE id = 2").fetchone()[0]

    def replace_while_waiting(_batch_id):
        full_text._set_text(conn, 1, old_1, full_1)
        full_text._set_text(conn, 2, old_2, full_2)

    batches.end_on_create = True
    batches.on_retrieve = replace_while_waiting
    fn, calls = _batch_fn_with_spies(batches)

    orig_create = batches.create

    def create_with_mixed(requests):
        res = orig_create(requests)
        batches.items[res.id] = [
            SimpleNamespace(custom_id="1", result=_cut_off_item()),
            SimpleNamespace(custom_id="2", result=succeeded([])),
            SimpleNamespace(custom_id="3", result=succeeded([item("python", "Python")])),
        ]
        return res

    batches.create = create_with_mixed
    report = pipeline.extract_pending(conn, TAX, batch_fn=fn, **QUIET)

    assert calls == {"long": [], "summary": []}
    assert (report.attempted, report.succeeded, report.mentions) == (1, 1, 1)
    _assert_job_untouched_with_full_text(conn, 1, full_1, v)
    _assert_job_untouched_with_full_text(conn, 2, full_2, v)
    assert conn.execute("SELECT extracted_version FROM job WHERE id = 3").fetchone()[0] == v


def test_hir897_ordering3_text_changed_between_queue_and_on_submit(conn, batches):
    """description_text changes during batches.create before on_submit records the batch."""
    from app import full_text
    from app.extract import extraction_input

    v = extractor_version(TAX, "m")
    full_1 = "Full posting text for job 1 written during batches.create before on_submit."
    full_2 = "Full posting text for job 2 written during batches.create before on_submit."
    title_1, old_1 = conn.execute("SELECT title, description_text FROM job WHERE id = 1").fetchone()
    old_2 = conn.execute("SELECT description_text FROM job WHERE id = 2").fetchone()[0]
    summary_hash_1 = pipeline._input_sha256(extraction_input(title_1, old_1))
    full_hash_1 = pipeline._input_sha256(extraction_input(title_1, full_1))

    def replace_during_create(batch_id, _requests):
        assert full_text._set_text(conn, 1, old_1, full_1)
        assert full_text._set_text(conn, 2, old_2, full_2)
        batches.items[batch_id] = [
            SimpleNamespace(custom_id="1", result=_cut_off_item()),
            SimpleNamespace(custom_id="2", result=succeeded([])),
            SimpleNamespace(custom_id="3", result=succeeded([item("python", "Python")])),
        ]

    batches.end_on_create = True
    batches.on_create = replace_during_create
    fn, calls = _batch_fn_with_spies(batches)
    report = pipeline.extract_pending(conn, TAX, batch_fn=fn, **QUIET)

    stored_hashes = json.loads(
        conn.execute("SELECT input_hashes_json FROM extraction_batch").fetchone()[0]
    )
    assert stored_hashes["1"] == summary_hash_1
    assert stored_hashes["1"] != full_hash_1
    assert calls == {"long": [], "summary": []}
    assert (report.attempted, report.succeeded, report.mentions) == (1, 1, 1)
    _assert_job_untouched_with_full_text(conn, 1, full_1, v)
    _assert_job_untouched_with_full_text(conn, 2, full_2, v)
    assert conn.execute("SELECT extracted_version FROM job WHERE id = 3").fetchone()[0] == v


def test_hir897_race_between_apply_batch_results_and_store_extraction(conn):
    """Even if text changes after _apply_batch_results checks the hash, store_extraction skips it."""
    from app import full_text, langsmith_live
    from app.extract import Extraction, EmptyExtractionError, Mention, extraction_input

    v = extractor_version(TAX, "m")
    row = conn.execute(
        "SELECT id, title, description_text, extracted_version FROM job WHERE id = 1"
    ).fetchone()
    old_text = row["description_text"]
    full_text_body = "Full posting text swapped in right before store_extraction runs."
    expected_hash = pipeline._input_sha256(extraction_input(row["title"], old_text))

    ex = Extraction(
        mentions=[Mention("python", "required", "Python")],
        proposed=[],
        taxonomy_version=TAX.version,
        extractor_version=v,
        model="m",
    )

    def swap_then_return_extraction(_text, _tax, _model):
        assert full_text._set_text(conn, 1, old_text, full_text_body)
        return ex

    report = pipeline.ExtractReport()
    pipeline._apply_batch_results(
        conn,
        [row],
        {"1": _cut_off_item()},
        TAX,
        "m",
        langsmith_live.Run(None),
        report,
        lambda *_: None,
        v,
        long_read_fn=swap_then_return_extraction,
        expected_hashes={1: expected_hash},
    )
    assert (report.succeeded, report.logged, report.mentions) == (0, 0, 0)
    _assert_job_untouched_with_full_text(conn, 1, full_text_body, v)

    # Also verify a blank read racing with text replacement does not increment blank_extractions.
    row2 = conn.execute(
        "SELECT id, title, description_text, extracted_version FROM job WHERE id = 2"
    ).fetchone()
    old_2 = row2["description_text"]
    full_2 = "Full posting text swapped in right before a blank read is counted."
    hash_2 = pipeline._input_sha256(extraction_input(row2["title"], old_2))

    def swap_then_blank(_text, _tax, _model):
        assert full_text._set_text(conn, 2, old_2, full_2)
        raise EmptyExtractionError("empty")

    report2 = pipeline.ExtractReport()
    pipeline._apply_batch_results(
        conn,
        [row2],
        {"2": _cut_off_item()},
        TAX,
        "m",
        langsmith_live.Run(None),
        report2,
        lambda *_: None,
        v,
        long_read_fn=swap_then_blank,
        expected_hashes={2: hash_2},
    )
    assert report2.failed == [] and report2.dropped == []
    _assert_job_untouched_with_full_text(conn, 2, full_2, v)


def test_hir897_pre_migration_row_with_null_input_hashes_resumes_cleanly(conn, batches):
    """Rows recorded without input_hashes_json (NULL) continue to resume without crashing."""
    v = extractor_version(TAX, "m")
    pipeline.record_batch(conn, "msgbatch_pre_mig", v, [1, 2, 3])
    assert (
        conn.execute(
            "SELECT input_hashes_json FROM extraction_batch WHERE batch_id='msgbatch_pre_mig'"
        ).fetchone()[0]
        is None
    )
    batches.status["msgbatch_pre_mig"] = "ended"
    batches.items["msgbatch_pre_mig"] = [
        SimpleNamespace(custom_id=str(i), result=succeeded([item("python", "Python")]))
        for i in (1, 2, 3)
    ]
    r = pipeline.extract_pending(conn, TAX, batch_fn=batch_fn(batches), **QUIET)
    assert (r.attempted, r.succeeded, r.mentions) == (3, 3, 3)
    assert batches.created == []
    assert unread(conn) == 0


def test_hir897_direct_extraction_skips_stale_result_and_stale_blank(conn):
    """The direct extraction path passes expected_input_hash and avoids overwriting or blank-counting."""
    from app import full_text
    from app.extract import EmptyExtractionError, Extraction, Mention

    v = extractor_version(TAX, "m")
    old_1 = conn.execute("SELECT description_text FROM job WHERE id = 1").fetchone()[0]
    old_2 = conn.execute("SELECT description_text FROM job WHERE id = 2").fetchone()[0]
    full_1 = "Full text for direct job 1 replacing summary mid-call."
    full_2 = "Full text for direct job 2 replacing summary mid-call."
    seen = []

    def fake_extract(text, tax, model):
        seen.append(text)
        if "job 0" in text:
            assert full_text._set_text(conn, 1, old_1, full_1)
            return Extraction(
                mentions=[Mention("python", "required", "Python")],
                proposed=[],
                taxonomy_version=tax.version,
                extractor_version=v,
                model=model,
            )
        if "job 1" in text:
            assert full_text._set_text(conn, 2, old_2, full_2)
            raise EmptyExtractionError("blank summary")
        return Extraction(
            mentions=[Mention("python", "required", "Python")],
            proposed=[],
            taxonomy_version=tax.version,
            extractor_version=v,
            model=model,
        )

    r = pipeline.extract_pending(
        conn, TAX, extract_fn=fake_extract, model="m", log=lambda *_: None, batch=False
    )
    assert (r.attempted, r.succeeded, r.logged, r.mentions) == (3, 1, 1, 1)
    assert r.failed == [] and r.dropped == []
    _assert_job_untouched_with_full_text(conn, 1, full_1, v)
    _assert_job_untouched_with_full_text(conn, 2, full_2, v)
    assert conn.execute("SELECT extracted_version FROM job WHERE id = 3").fetchone()[0] == v


def test_hir897_text_replaced_after_first_blank_read_never_drops_the_job(conn):
    """After blank_extractions reaches 1, replacing the posting text resets it to 0 and
    neither _drop_job (with expected_input_hash) nor a stale second blank read drops the job."""
    from contextlib import contextmanager
    from app import full_text
    from app.extract import EmptyExtractionError, extraction_input

    v = extractor_version(TAX, "m")
    row = conn.execute(
        "SELECT id, title, description_text, extracted_version FROM job WHERE id = 1"
    ).fetchone()
    old_text = row["description_text"]
    sent = extraction_input(row["title"], old_text)
    old_hash = pipeline._input_sha256(sent)
    full_body = "Full employer posting replacing summary after one blank read."

    # First blank read on the original summary brings blank_extractions to 1.
    recorded = pipeline._record_blank_read(conn, 1, v, expected_input_hash=old_hash)
    assert recorded == (1, False)
    assert conn.execute("SELECT blank_extractions FROM job WHERE id = 1").fetchone()[0] == 1

    # Full text replaces summary (resets blank_extractions to 0).
    assert full_text._set_text(conn, 1, old_text, full_body)
    assert conn.execute("SELECT blank_extractions FROM job WHERE id = 1").fetchone()[0] == 0

    # A guarded _drop_job call with the stale hash (or while blank_extractions < limit) refuses to delete.
    assert pipeline._drop_job(conn, 1, v, expected_input_hash=old_hash) is False
    full_hash = pipeline._input_sha256(extraction_input(row["title"], full_body))
    assert pipeline._drop_job(conn, 1, v, expected_input_hash=full_hash) is False

    # A second stale blank read through _apply_job_result also skips atomically and notes span.skipped.
    skipped_reasons = []

    class FakeSpan:
        def skipped(self, reason):
            skipped_reasons.append(reason)

        def failed(self, *_a, **_kw):
            raise AssertionError("stale blank read must not call span.failed")

        def result(self, *_a, **_kw):
            raise AssertionError("stale blank read must not call span.result")

    class FakeTrace:
        @contextmanager
        def job(self, *_a):
            yield FakeSpan()

    report = pipeline.ExtractReport()
    applied = pipeline._apply_job_result(
        conn,
        row,
        sent,
        EmptyExtractionError("blank"),
        "m",
        FakeTrace(),
        report,
        lambda *_: None,
        version=v,
        expected_input_hash=old_hash,
    )
    assert applied is False
    assert skipped_reasons == ["posting text changed since reading was requested"]
    assert report.failed == [] and report.dropped == []
    assert conn.execute("SELECT count(*) FROM dropped_posting").fetchone()[0] == 0
    _assert_job_untouched_with_full_text(conn, 1, full_body, v)


# --- HIR-617: summary-and-facts reader shares extraction_batch with kind='facts' ---------


def _make_facts_batch_fn(batches):
    from app import job_facts

    client = SimpleNamespace(messages=SimpleNamespace(batches=batches))
    return job_facts.default_batch_fn(client, poll_interval=0)


def _facts_succeeded():
    from tests.test_job_facts import message

    return SimpleNamespace(type="succeeded", message=message())


def _seed_facts_jobs(conn, n=3):
    from app.sources import Posting

    for i in range(n):
        ingest_one(
            conn=conn,
            p=Posting(
                "arbeitnow",
                f"f{i}",
                "",
                f"FactsCo{i}",
                "AI Engineer",
                "Berlin",
                "Build retrieval pipelines for search. " * 20,
            ),
        )
    return [r[0] for r in conn.execute("SELECT id FROM job ORDER BY id").fetchall()]


def test_facts_killed_run_is_collected_by_next_and_not_resubmitted(tmp_path):
    from app import job_facts

    c = db.connect(tmp_path / "facts.db")
    db.migrate(c)
    job_ids = _seed_facts_jobs(c, 3)

    batches = FakeBatches()
    orig_create = batches.create

    def create_facts(requests):
        orig_create(requests)
        bid = f"msgbatch_new{len(batches.created)}"
        batches.items[bid] = [
            SimpleNamespace(custom_id=r["custom_id"], result=_facts_succeeded()) for r in requests
        ]
        return SimpleNamespace(id=bid, processing_status="in_progress")

    batches.create = create_facts
    batches.die_after_create = True
    with pytest.raises(Killed):
        job_facts.read_pending(c, batch=True, batch_fn=_make_facts_batch_fn(batches), model="m")

    row = c.execute("SELECT * FROM extraction_batch WHERE kind = 'facts'").fetchone()
    assert row is not None and row["batch_id"] == "msgbatch_new1" and row["applied_at"] is None
    assert sorted(json.loads(row["job_ids_json"])) == job_ids
    assert row["version"] == job_facts.facts_version("m")
    assert c.execute("SELECT count(*) FROM job_facts").fetchone()[0] == 0
    assert "[facts]" in pipeline.open_batch_lines(c)[0]
    # Skills reader does not see facts batches.
    assert pipeline.open_batches(c, kind="skills") == []
    assert len(pipeline.open_batches(c, kind="facts")) == 1

    batches.die_after_create = False
    batches.status["msgbatch_new1"] = "ended"
    r = job_facts.read_pending(c, batch=True, batch_fn=_make_facts_batch_fn(batches), model="m")
    assert len(batches.created) == 1
    assert (r.attempted, r.succeeded) == (3, 3)
    assert c.execute("SELECT count(*) FROM job_facts").fetchone()[0] == 3
    assert c.execute("SELECT outcome FROM extraction_batch").fetchone()[0] == "applied"


def test_facts_gone_and_stale_and_wait_false(tmp_path):
    from app import job_facts

    c = db.connect(tmp_path / "facts2.db")
    db.migrate(c)
    job_ids = _seed_facts_jobs(c, 3)
    v = job_facts.facts_version("m")

    # 1. Stale version facts batch is closed unread.
    pipeline.record_batch(c, "msgbatch_stale", "old-facts-v", [job_ids[0]], kind="facts")
    # 2. Gone (404) facts batch is closed as gone and its jobs remain queued.
    pipeline.record_batch(c, "msgbatch_gone", v, [job_ids[0]], kind="facts")
    # 3. Still-processing batch with wait_open_batches=False excludes its jobs from new batch.
    pipeline.record_batch(c, "msgbatch_busy", v, [job_ids[1]], kind="facts")

    batches = FakeBatches()
    batches.gone.add("msgbatch_gone")
    batches.status["msgbatch_busy"] = "in_progress"
    orig_create = batches.create

    def create_facts(requests):
        orig_create(requests)
        bid = f"msgbatch_new{len(batches.created)}"
        batches.status[bid] = "ended"
        batches.items[bid] = [
            SimpleNamespace(custom_id=r["custom_id"], result=_facts_succeeded()) for r in requests
        ]
        return SimpleNamespace(id=bid, processing_status="ended")

    batches.create = create_facts
    # A skills batch must not be touched by job_facts.
    pipeline.record_batch(c, "msgbatch_skill", "some-skill-v", [job_ids[2]], kind="skills")

    r = job_facts.read_pending(
        c,
        batch=True,
        batch_fn=_make_facts_batch_fn(batches),
        model="m",
        wait_open_batches=False,
    )
    outcomes = dict(c.execute("SELECT batch_id, outcome FROM extraction_batch").fetchall())
    assert outcomes["msgbatch_stale"] == "stale_version"
    assert outcomes["msgbatch_gone"] == "gone"
    assert outcomes["msgbatch_busy"] is None
    assert outcomes["msgbatch_skill"] is None  # untouched
    # Only job_ids[0] and job_ids[2] submitted (job_ids[1] is in msgbatch_busy).
    submitted_ids = sorted(int(x["custom_id"]) for x in batches.created[0])
    assert submitted_ids == sorted([job_ids[0], job_ids[2]])
    assert (r.attempted, r.succeeded) == (2, 2)
    lines = pipeline.open_batch_lines(c)
    assert any("[facts]" in ln and "msgbatch_busy" in ln for ln in lines)
    assert any("[skills]" in ln and "msgbatch_skill" in ln for ln in lines)


def test_facts_same_run_skips_job_whose_text_changed_while_waiting(tmp_path):
    from app import job_facts

    c = db.connect(tmp_path / "facts3.db")
    db.migrate(c)
    job_ids = _seed_facts_jobs(c, 2)
    changed_id, kept_id = job_ids[0], job_ids[1]

    batches = FakeBatches()
    orig_create = batches.create

    def create_and_mutate(requests):
        orig_create(requests)
        bid = f"msgbatch_new{len(batches.created)}"
        batches.status[bid] = "ended"
        batches.items[bid] = [
            SimpleNamespace(custom_id=r["custom_id"], result=_facts_succeeded()) for r in requests
        ]
        # Mutate changed_id's posting text while the batch is in flight.
        with c:
            c.execute(
                "UPDATE job SET description_text = ? WHERE id = ?",
                ("Completely different replacement posting text. " * 20, changed_id),
            )
        return SimpleNamespace(id=bid, processing_status="ended")

    batches.create = create_and_mutate
    r = job_facts.read_pending(c, batch=True, batch_fn=_make_facts_batch_fn(batches), model="m")
    assert (r.attempted, r.succeeded) == (1, 1)
    assert job_facts.facts_for(c, changed_id) is None
    assert job_facts.facts_for(c, kept_id) is not None
