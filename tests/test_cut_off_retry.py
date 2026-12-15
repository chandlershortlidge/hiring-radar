"""A reading cut off at the output cap is tried once more with more room (9 Dec: jobs 3614
and 3620 were cut off on every run and showed "not read yet" for good)."""

from types import SimpleNamespace

import pytest

from app import extract
from app.extract import CutOffError, ExtractionError
from app.taxonomy import Taxonomy


class Client:
    def __init__(self, stop_reasons):
        self.caps = []
        self._stops = list(stop_reasons)
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **req):
        self.caps.append(req["max_tokens"])
        return SimpleNamespace(stop_reason=self._stops.pop(0), content=[])


def test_a_cut_off_answer_is_asked_for_again_with_the_long_cap():
    client = Client(["max_tokens", "end_turn"])
    # the second answer is complete but has no tool call: the plain error, not the cut-off one
    with pytest.raises(ExtractionError) as e:
        extract.extract("text", Taxonomy.load(), client)
    assert not isinstance(e.value, CutOffError)
    assert client.caps == [extract.MAX_TOKENS, extract.LONG_MAX_TOKENS]


def test_cut_off_twice_fails_as_cut_off_and_is_not_tried_a_third_time():
    client = Client(["max_tokens", "max_tokens"])
    with pytest.raises(CutOffError):
        extract.extract("text", Taxonomy.load(), client)
    assert len(client.caps) == 2


def test_a_cut_off_batch_answer_is_read_again_directly(tmp_path):
    from app import db, pipeline

    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    tax = Taxonomy.load()
    row = {"id": 7, "title": "T", "description_text": "text"}
    results = {
        "7": SimpleNamespace(
            type="succeeded", message=SimpleNamespace(stop_reason="max_tokens", content=[])
        )
    }
    applied, retried = [], []
    orig = pipeline._apply_job_result
    pipeline._apply_job_result = lambda conn, row, sent, ex, *a, **k: applied.append(ex)
    try:
        pipeline._apply_batch_results(
            conn,
            [row],
            results,
            tax,
            "m",
            None,
            pipeline.ExtractReport(),
            lambda m: None,
            "v",
            long_read_fn=lambda sent, tax, model: retried.append(sent) or "READ",
        )
    finally:
        pipeline._apply_job_result = orig
    assert retried and applied == ["READ"]
