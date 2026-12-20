"""The fake model: answers every reading with the answer recorded for that posting.

Does: stand in for the Anthropic client. Each request carries one posting's text; the
answer is that case's recorded tool call (testbench/cases/<id>/model.json), wrapped in the
same message shape the real API returns, for a direct call and for a Message Batch alike.
So the site's own checks on a model answer (quotes found in the text, numbers sane, the
rule-based pay reader) run on it exactly as on a live answer.
Does NOT: call any model or open a connection. A posting with no recorded answer raises,
which the pipeline stores as a failed reading: the job then shows "not read yet" and its
case fails in the browser, naming the job.

Invariant: `calls` counts every answer given, so a test can prove the count is what the
bench expects and that nothing else answered.
"""

import re
from types import SimpleNamespace

from testbench.cases import Case


class NoRecordedAnswer(RuntimeError):
    pass


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _text_of(request: dict) -> str:
    content = request["messages"][0]["content"]
    return content if isinstance(content, str) else " ".join(b.get("text", "") for b in content)


class FakeModel:
    def __init__(self, cases: list[Case]):
        # Longest text first, so a posting that contains another's text finds its own answer.
        self._cases = sorted(cases, key=lambda c: -len(c.text))
        self._keys = {c.id: _norm(c.text) for c in cases}
        self.calls = 0
        self._batches: dict[str, list] = {}
        self.messages = SimpleNamespace(
            create=self._create,
            batches=SimpleNamespace(
                create=self._batch_create, retrieve=self._batch_get, results=self._batch_results
            ),
        )

    def _answer(self, request: dict):
        tool = request["tools"][0]["name"]
        sent = _norm(_text_of(request))
        for c in self._cases:
            if self._keys[c.id] in sent:
                self.calls += 1
                block = SimpleNamespace(type="tool_use", name=tool, input=dict(c.model[tool]))
                usage = SimpleNamespace(
                    input_tokens=0,
                    output_tokens=0,
                    cache_read_input_tokens=0,
                    cache_creation_input_tokens=0,
                )
                return SimpleNamespace(stop_reason="tool_use", content=[block], usage=usage)
        raise NoRecordedAnswer(f"no bench case has this posting text: {sent[:120]!r}")

    def _create(self, **request):
        return self._answer(request)

    def _batch_create(self, requests: list[dict]):
        batch_id = f"bench-batch-{len(self._batches) + 1}"
        items = []
        for r in requests:
            try:
                result = SimpleNamespace(type="succeeded", message=self._answer(r["params"]))
            except NoRecordedAnswer as e:
                result = SimpleNamespace(type="errored", error=str(e))
            items.append(SimpleNamespace(custom_id=r["custom_id"], result=result))
        self._batches[batch_id] = items
        return self._batch_get(batch_id)

    def _batch_get(self, batch_id: str):
        return SimpleNamespace(id=batch_id, processing_status="ended")

    def _batch_results(self, batch_id: str):
        return iter(self._batches[batch_id])
