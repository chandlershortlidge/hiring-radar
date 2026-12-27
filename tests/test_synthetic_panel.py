"""The 200-person panel (HIR-417 Part 1, HIR-1016): scoring maths, respondents, the model
wrappers' fallbacks and spending cap, aggregation and the report. No model is called."""

import json
import math

import pytest

from evals.synthetic_panel import panel, rate, report, ssr
from evals.synthetic_panel.models import (
    CLAUDE,
    GEMINI,
    Claude,
    Gemini,
    GeminiError,
    OverBudget,
    Spend,
)

# ---------------------------------------------------------------- the SSR maths, by hand


def unit(c):
    """A 2-D unit vector whose cosine with (1, 0) is c."""
    return [c, math.sqrt(1 - c * c)]


def test_one_anchor_set_by_hand():
    # cosines 0.1..0.5; minus the lowest: 0, .1, .2, .3, .4; they already sum to 1.
    assert ssr.set_distribution([0.1, 0.2, 0.3, 0.4, 0.5]) == pytest.approx([0, 0.1, 0.2, 0.3, 0.4])
    # mean = 2*.1 + 3*.2 + 4*.3 + 5*.4 = 4.0
    assert ssr.mean([0, 0.1, 0.2, 0.3, 0.4]) == pytest.approx(4.0)


def test_an_answer_over_two_anchor_sets_by_hand():
    # Set A as above → [0, .1, .2, .3, .4]. Set B: cosines .5 .5 .6 .5 .5 → only point 3
    # is above the lowest → [0, 0, 1, 0, 0]. Averaged: [0, .05, .6, .15, .2], mean 3.5.
    t = [1.0, 0.0]
    a = [unit(c) for c in (0.1, 0.2, 0.3, 0.4, 0.5)]
    b = [unit(c) for c in (0.5, 0.5, 0.6, 0.5, 0.5)]
    dist = ssr.answer_distribution(t, [a, b])
    assert dist == pytest.approx([0, 0.05, 0.6, 0.15, 0.2])
    assert ssr.mean(dist) == pytest.approx(3.5)


def test_an_answer_equally_close_to_every_anchor_is_spread_evenly():
    assert ssr.set_distribution([0.3] * 5) == [0.2] * 5


def test_ks_similarity_by_hand():
    assert ssr.ks_similarity([1, 0, 0, 0, 0], [0, 0, 0, 0, 1]) == pytest.approx(0)
    # CDFs .5/1/1/1/1 and 0/.5/1/1/1: the largest gap is .5.
    assert ssr.ks_similarity([0.5, 0.5, 0, 0, 0], [0, 0.5, 0.5, 0, 0]) == pytest.approx(0.5)
    assert ssr.ks_similarity([0.2] * 5, [0.2] * 5) == pytest.approx(1)


def test_direct_ratings_and_the_clustering_share():
    assert ssr.counts_distribution([4, 4, 5, 2]) == [0, 0.25, 0, 0.5, 0.25]
    best, share = ssr.top_point_share([[0, 0, 0, 1, 0]] * 4 + [[1, 0, 0, 0, 0]])
    assert (best, share) == (4, 0.8)


@pytest.mark.parametrize(
    "text,want",
    [
        ("4", 4),
        ("**3**", 3),
        ("I'd say 2.", 2),
        ("5 - definitely", 5),
        ("seven", None),
        ("0", None),
    ],
)
def test_parse_direct(text, want):
    assert rate.parse_direct(text) == want


# ---------------------------------------------------------------- the respondents


def test_the_stored_respondents_are_what_the_seed_draws():
    stored = json.loads(panel.OUT.read_text(encoding="utf-8"))
    assert stored == panel.draw()
    assert len(stored) == 200 and len({r["id"] for r in stored}) == 200


def test_the_respondents_follow_the_tables_rules():
    people = panel.draw()
    assert [p["persona"] for p in people[:6]] == [p[0] for p in panel.PERSONAS]
    assert all(p["persona"] is None for p in people[6:])
    for p in people:
        if p["situation"] == "student finishing" or p["role"] == "career changer from a bootcamp":
            assert p["seniority"] == "junior"
        assert p["needs_visa"] == (p["citizenship"] == "non-EU" and p["lives_in"] == panel.ABROAD)
        assert (p["income"] is None) == (not p["situation"].startswith("employed"))


def test_a_respondent_is_described_by_the_attributes_only():
    lena = panel.draw()[0]
    text = panel.describe(lena)
    assert "Lena" not in text and "chemistry" not in text
    assert "aged 26–30" in text and "Berlin" in text and "career changer" in text


def test_the_six_anchor_sets_are_hir_417s():
    anchors = json.loads((panel.HERE / "anchors.json").read_text(encoding="utf-8"))
    assert len(anchors) == 6 and all(len(s) == 5 for s in anchors)
    assert anchors[5] == [
        "No, I wouldn't use it.",
        "Probably not.",
        "Maybe.",
        "Probably yes.",
        "Yes, definitely.",
    ]


# ---------------------------------------------------------------- the model wrappers


class _Usage:
    input_tokens = 1000
    cache_creation_input_tokens = 0
    cache_read_input_tokens = 0
    output_tokens = 100


class _Block:
    type = "text"

    def __init__(self, text):
        self.text = text


class _Resp:
    model = "claude-sonnet-5-5-20261201"
    usage = _Usage()

    def __init__(self, text):
        self.content = [_Block(text)]


class _Refusal(Exception):
    status_code = 400


class FakeAnthropic:
    """Refuses top_p together with temperature, the way recent Claude models do."""

    def __init__(self):
        self.calls = []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        if "top_p" in kw and "temperature" in kw:
            raise _Refusal("`temperature` and `top_p` cannot both be specified for this model.")
        return _Resp("I'd probably try it.")


def test_claude_drops_a_refused_setting_once_and_records_it():
    fake = FakeAnthropic()
    c = Claude(Spend(15), client=fake)
    out = c.generate("sys", [b"png"], "desc", "q?", 2, 100)
    assert out == ["I'd probably try it."] * 2
    assert "top_p" in c.refused and c.settings == {"temperature": 0.5}
    assert len(fake.calls) == 3  # one refused, then two answers
    assert c.model_ids == {"claude-sonnet-5-5-20261201"}


class FakeClientWithoutTemperature(FakeAnthropic):
    """A client library that rejects `temperature` before sending anything (HIR-1150)."""

    def create(self, **kw):
        self.calls.append(kw)
        if "temperature" in kw:
            raise TypeError("Messages.create() got an unexpected keyword argument 'temperature'")
        return _Resp("I'd probably try it.")


def test_claude_drops_a_setting_the_client_library_rejects_and_records_it():
    fake = FakeClientWithoutTemperature()
    c = Claude(Spend(15), client=fake)
    out = c.generate("sys", [b"png"], "desc", "q?", 2, 100)
    assert out == ["I'd probably try it."] * 2
    assert "unexpected keyword argument 'temperature'" in c.refused["temperature"]
    assert c.settings == {"top_p": 0.9}
    assert len(fake.calls) == 3  # one rejected, then two answers
    assert all("temperature" not in kw for kw in fake.calls[1:])


def test_claude_raises_any_other_type_error():
    class Broken(FakeAnthropic):
        def create(self, **kw):
            raise TypeError("Messages.create() got an unexpected keyword argument 'stream_x'")

    c = Claude(Spend(15), client=Broken())
    with pytest.raises(TypeError):
        c.generate("sys", [b"png"], "desc", "q?", 1, 100)
    assert c.refused == {} and set(c.settings) == {"temperature", "top_p"}


def test_gemini_asks_for_two_answers_in_one_call_and_falls_back_when_refused():
    calls = []

    def post(verb, body):
        calls.append(body)
        if "candidateCount" in body["generationConfig"]:
            raise GeminiError(400, "Multiple candidates is not enabled for this model")
        return {
            "candidates": [{"content": {"parts": [{"text": "Maybe."}]}}],
            "usageMetadata": {
                "promptTokenCount": 900,
                "candidatesTokenCount": 20,
                "thoughtsTokenCount": 30,
            },
            "modelVersion": "gemini-4-hydrogen-001",
        }

    g = Gemini(Spend(15), key="k", post=post)
    assert g.generate("sys", [b"png"], "desc", "q?", 2, 100) == ["Maybe.", "Maybe."]
    assert "candidates" in g.refused
    assert len(calls) == 3
    assert g.spend.usage[GEMINI]["output"] == 100  # thinking counted as output


def test_the_spending_cap_stops_the_next_call():
    spend = Spend(0.001)
    c = Claude(spend, client=FakeAnthropic())
    c.settings.pop("top_p")
    c.generate("sys", [b"png"], "d", "q", 1, 10)  # ~€0.003: over the cap after this one
    with pytest.raises(OverBudget):
        c.generate("sys", [b"png"], "d", "q", 1, 10)


# ---------------------------------------------------------------- aggregation and themes


def _records(people):
    """Claude always near 4, Gemini always near 2, direct ratings 4 and 2."""
    recs = []
    for p in people:
        for model, d, rating in (
            (CLAUDE, [0, 0, 0.2, 0.8, 0], "4"),
            (GEMINI, [0, 0.8, 0.2, 0, 0], "2"),
        ):
            for s in (1, 2):
                recs.append(
                    {
                        "page": "home",
                        "model": model,
                        "respondent": p["id"],
                        "kind": "free",
                        "sample": s,
                        "text": f"answer {p['id']}",
                        "error": None,
                        "dist": d,
                    }
                )
            recs.append(
                {
                    "page": "home",
                    "model": model,
                    "respondent": p["id"],
                    "kind": "direct",
                    "sample": 1,
                    "text": rating,
                    "error": None,
                }
            )
    return recs


CONCEPT = {"key": "home", "name": "Home page", "path": "/", "description": "d"}


def test_aggregate_per_page_model_and_group():
    people = panel.draw()[:20]
    out = rate.aggregate(_records(people), people, [CONCEPT], [CLAUDE, GEMINI])["home"]
    c, g = out["models"][CLAUDE], out["models"][GEMINI]
    assert c["mean"] == pytest.approx(3.8) and g["mean"] == pytest.approx(2.2)
    assert c["direct_mean"] == 4 and g["direct_mean"] == 2
    assert c["top_point"] == 4 and c["top_point_share"] == 1
    assert out["agreement"]["mean_difference"] == pytest.approx(1.6)
    berlin = c["segments"]["lives_in"]["Berlin"]
    assert berlin["n"] == sum(1 for p in people if p["lives_in"] == "Berlin")


def test_themes_keep_only_real_ids_and_word_for_word_quotes():
    people = {p["id"]: p for p in panel.draw()}
    by_resp = {
        "r001": ["The German filter is great, I would use it weekly."],
        "r002": ["Too few jobs for me."],
    }
    raw = json.dumps(
        [
            {
                "kind": "like",
                "theme": "German filter",
                "respondents": ["r001", "r999"],
                "quotes": [
                    {"id": "r001", "text": "The German filter is great"},
                    {"id": "r001", "text": "invented words"},
                ],
            },
            {"kind": "objection", "theme": "nobody", "respondents": ["r777"], "quotes": []},
        ]
    )
    out = rate.check_themes("Here you go:\n" + raw, by_resp, people)
    assert len(out) == 1
    assert out[0]["respondents"] == ["r001"] and out[0]["count"] == 1
    assert out[0]["quotes"] == [{"id": "r001", "text": "The German filter is great"}]


# ---------------------------------------------------------------- the report


def _summary(people, status="complete"):
    pages = rate.aggregate(_records(people), people, [CONCEPT], [CLAUDE, GEMINI])
    pages["home"]["themes"] = {
        "error": None,
        "themes": [
            {
                "kind": "objection",
                "theme": "Too few jobs",
                "count": 7,
                "respondents": [],
                "quotes": [{"id": "r002", "text": "Too few jobs for me."}],
                "most_among": None,
            },
        ],
    }
    return {
        "started": "2026-12-18T09:00:00Z",
        "status": status,
        "respondents": len(people),
        "cap_eur": 15,
        "pages": {
            "home": {
                **CONCEPT,
                "files": ["home-1.png"],
                "height": 4000,
                "shown": 4000,
                "cut": False,
            }
        },
        "pages_result": pages,
        "spend_eur": 8.5,
        "estimate": {"total_eur": 9.1},
        "usage": {
            CLAUDE: {
                "input": 10,
                "cache_write": 1000,
                "cache_read": 2000,
                "output": 300,
                "calls": 3,
            }
        },
        "settings": {
            CLAUDE: {
                "used": {"temperature": 0.5},
                "refused": {"top_p": "cannot both be specified"},
                "model_ids": ["claude-sonnet-5-5-20261201"],
            },
            GEMINI: {"used": {}, "refused": {}, "model_ids": ["gemini-4-hydrogen-001"]},
        },
    }


def test_the_report_has_every_section_hir_417_lists():
    people = panel.draw()[:20]
    s = _summary(people)
    prev = json.loads(json.dumps(s))
    prev["started"] = "2026-12-10T09:00:00Z"
    for rid in prev["pages_result"]["home"]["models"][CLAUDE]["respondent_means"]:
        prev["pages_result"]["home"]["models"][CLAUDE]["respondent_means"][rid] = 3.5
    prev["pages_result"]["home"]["models"][CLAUDE]["mean"] = 3.5
    body = report.build(s, prev, "https://e.example/run", "https://gh/run/1")
    assert "Panel score, mean of 1–5 (SSR)" in body and "**3.80**" in body
    assert "Direct 1–5 rating, mean" in body
    assert "Do the two models agree?" in body
    assert "Before/after** (against the run of 2026-12-10)" in body and "3.50 → 3.80 (+0.30" in body
    assert ">>> Per group" in body
    assert "Too few jobs" in body and "“Too few jobs for me.” (r002)" in body
    assert "Spend:** €8.50 of a €15 cap" in body and "`claude-sonnet-5-5-20261201`" in body
    assert "refused `top_p`" in body
    assert "Failed or empty answers:** none." in body
    assert "Limits." in body
    assert "⚠️" in body  # every answer on one point
    assert "[1](https://e.example/run/home-1.png)" in body


def test_a_first_run_says_there_is_nothing_to_compare_and_a_stopped_run_says_so():
    s = _summary(panel.draw()[:5], status="stopped-at-cap")
    body = report.build(s)
    assert "no earlier run of the panel" in body
    assert "spending cap" in body


def test_report_posts_one_comment_on_the_ticket(tmp_path):
    f = tmp_path / "summary.json"
    f.write_text(json.dumps(_summary(panel.draw()[:5])))
    posted = []

    class FakeLinear:
        def comment(self, ticket, body):
            posted.append((ticket, body))

    assert report.main(["--summary", str(f), "--ticket", "HIR-417"], linear=FakeLinear()) == 0
    assert len(posted) == 1 and posted[0][0] == "HIR-417"


def test_report_without_a_key_prints_and_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    f = tmp_path / "summary.json"
    f.write_text(json.dumps(_summary(panel.draw()[:5])))
    assert report.main(["--summary", str(f)]) == 2
    assert "200-person panel" in capsys.readouterr().out


# ---------------------------------------------------------------- the run's order of work


class FakeModel:
    def __init__(self, name, spend, answer="I'd probably use it.", fail_after=None):
        self.name, self.spend, self.answer, self.fail_after = name, spend, answer, fail_after
        self.calls = 0

    def generate(self, system, pngs, description, question, n, max_tokens):
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            raise OverBudget("cap")
        return ["4" if "single number" in question else self.answer] * n

    def count(self, system, pngs, description, question):
        return 2000


def test_estimate_counts_every_call_the_run_makes():
    people = panel.draw()
    spend = Spend(15)
    gemini = FakeModel(GEMINI, spend)
    gemini.settings = {"candidates": 2}  # two answers per call accepted
    models = {CLAUDE: FakeModel(CLAUDE, spend), GEMINI: gemini}
    shots = {"home": {"pngs": [b"x"]}}
    est = rate.estimate(models, people, [CONCEPT], shots)
    lines = {line["model"]: line for line in est["lines"]}
    assert lines[CLAUDE]["calls"] == 600 and lines[GEMINI]["calls"] == 400
    # Claude: 200 cache writes of 2000 tokens at $2.50, 400 cache reads at $0.10, output
    # 200 × (2 × 550 + 225) at $10 → $1.00 + $0.08 + $2.65 = $3.73 → €3.47 at 0.93.
    assert lines[CLAUDE]["eur"] == pytest.approx(3.47, abs=0.01)


def test_every_respondent_answers_twice_and_rates_once(tmp_path):
    people = panel.draw()[:4]
    spend = Spend(15)
    models = {CLAUDE: FakeModel(CLAUDE, spend), GEMINI: FakeModel(GEMINI, spend)}
    recs, status = rate.ask_all(
        models, people, [CONCEPT], {"home": {"pngs": [b"x"]}}, tmp_path, workers=2
    )
    assert status == "complete"
    assert len(recs) == 4 * 2 * 3
    assert sum(1 for r in recs if r["kind"] == "direct" and r["text"] == "4") == 8
    assert len((tmp_path / "answers.jsonl").read_text().splitlines()) == 24


def test_the_run_stops_at_the_cap_and_keeps_what_it_has(tmp_path):
    people = panel.draw()[:4]
    spend = Spend(15)
    models = {CLAUDE: FakeModel(CLAUDE, spend, fail_after=3), GEMINI: FakeModel(GEMINI, spend)}
    recs, status = rate.ask_all(
        models, people, [CONCEPT], {"home": {"pngs": [b"x"]}}, tmp_path, workers=1
    )
    assert status == "stopped-at-cap"
    assert recs and all(r["model"] == CLAUDE for r in recs)


def test_the_whole_run_end_to_end_with_fake_services(tmp_path, monkeypatch):
    """rate.main from the screenshots to summary.json, then report.build on it."""
    shots = tmp_path / "shots"
    shots.mkdir()
    meta = {}
    for c in json.loads((panel.HERE / "concepts.json").read_text(encoding="utf-8")):
        (shots / f"{c['key']}-1.png").write_bytes(b"png")
        meta[c["key"]] = {
            "url": "u",
            "height": 6000,
            "shown": 5400,
            "cut": True,
            "files": [f"{c['key']}-1.png"],
        }
    (shots / "shots.json").write_text(json.dumps(meta))

    class FakeClaude(FakeModel):
        refused, model_ids = {}, {"claude-sonnet-5-5"}

        def __init__(self, spend):
            super().__init__(CLAUDE, spend, answer="Probably yes, the German filter helps me.")
            self.settings = {"temperature": 0.5}

        def text(self, prompt, max_tokens):
            return json.dumps(
                [
                    {
                        "kind": "like",
                        "theme": "German filter",
                        "respondents": ["r001", "r002"],
                        "quotes": [{"id": "r001", "text": "the German filter helps me"}],
                    }
                ]
            )

    class FakeGemini(FakeModel):
        refused, model_ids = {}, {"gemini-4-hydrogen"}

        def __init__(self, spend):
            super().__init__(GEMINI, spend, answer="Maybe, it depends.")
            self.settings = {"temperature": 0.5, "top_p": 0.9}

    class FakeEmbedder:
        def __init__(self, spend):
            pass

        def embed(self, texts):
            # anchors and answers alike: a vector from the text's length, never zero
            return [[1.0, (len(t) % 7) + 0.5, (len(t) % 3) + 0.1] for t in texts]

    monkeypatch.setattr(rate, "Claude", FakeClaude)
    monkeypatch.setattr(rate, "Gemini", FakeGemini)
    monkeypatch.setattr(rate, "Embedder", FakeEmbedder)
    out = tmp_path / "out"
    assert rate.main(["--shots", str(shots), "--out", str(out), "--respondents", "10"]) == 0
    s = json.loads((out / "summary.json").read_text())
    assert s["status"] == "complete"
    for key in ("home", "berlin"):
        res = s["pages_result"][key]
        assert res["models"][CLAUDE]["respondents"] == 10
        assert res["models"][GEMINI]["direct_mean"] == 4
        assert res["themes"]["themes"][0]["count"] == 2
    body = report.build(s)
    assert "Berlin city page" in body and "top 5,400 of 6,000 px" in body


# ---------------------------------------------------------------- HIR-1151: partial runs,
# scoring an earlier run again, and an estimate that prices refused settings


def test_a_refused_two_answers_per_call_is_priced_as_one_call_per_answer():
    people = panel.draw()
    spend = Spend(15)
    shots = {"home": {"pngs": [b"x"]}}
    accepted, refused = FakeModel(GEMINI, spend), FakeModel(GEMINI, spend)
    accepted.settings = {"candidates": 2, "thinking": "low"}
    refused.settings = {"thinking": "low"}
    a = rate.estimate({GEMINI: accepted}, people, [CONCEPT], shots)["lines"][0]
    r = rate.estimate({GEMINI: refused}, people, [CONCEPT], shots)["lines"][0]
    assert (a["calls"], r["calls"]) == (400, 600)
    assert r["eur"] == pytest.approx(a["eur"] * 1.5, abs=0.01)


def test_the_probe_asks_for_two_answers_so_a_refusal_is_known_before_the_estimate():
    spend = Spend(15)
    asked = []

    def post(verb, body):
        if verb == "countTokens":
            return {"totalTokens": 2000}
        asked.append(body["generationConfig"].get("candidateCount"))
        if "candidateCount" in body["generationConfig"]:
            raise GeminiError(400, "Multiple candidates is not enabled for this model")
        return {"candidates": [{"content": {"parts": [{"text": "Hiring Radar"}]}}]}

    g = Gemini(spend, key="k", post=post)
    out = rate.probe([g], b"png")
    assert out[GEMINI]["ok"]
    assert asked[0] == 2 and "candidates" in g.refused
    people = panel.draw()
    line = rate.estimate({GEMINI: _Counting(GEMINI)}, people, [CONCEPT], {"home": {"pngs": [b"x"]}})
    assert line["lines"][0]["calls"] == 400  # a model that keeps the setting
    line = rate.estimate({GEMINI: g}, people, [CONCEPT], {"home": {"pngs": [b"x"]}})
    assert line["lines"][0]["calls"] == 600  # the probed one, which refused it


class _Counting(FakeModel):
    def __init__(self, name):
        super().__init__(name, Spend(15))
        self.settings = {"candidates": 2}


def test_the_estimate_for_the_18_dec_run_is_over_the_old_15_euro_cap_as_its_spend_was():
    """That run spent €15.05 at about 95% done; the old estimate said €11.13.

    €15 was the cap that day; HIR-1152 raised it to €20.
    """
    people = panel.draw()

    class Page(FakeModel):
        def __init__(self, name, settings):
            super().__init__(name, Spend(15))
            self.settings = settings
            self.page = None

        def count(self, system, pngs, description, question):
            return {
                ("home", CLAUDE): 1937,
                ("home", GEMINI): 1309,
                ("berlin", CLAUDE): 5553,
                ("berlin", GEMINI): 2446,
            }[(pngs[0].decode(), self.name)]

    models = {CLAUDE: Page(CLAUDE, {}), GEMINI: Page(GEMINI, {"thinking": "low"})}
    concepts = [{"key": k, "description": "d"} for k in ("home", "berlin")]
    shots = {k: {"pngs": [k.encode()]} for k in ("home", "berlin")}
    est = rate.estimate(models, people, concepts, shots)
    assert est["total_eur"] > 15
    assert est["total_eur"] < 18  # near what the run cost, not a worst case


def _partial_records(people):
    """Claude answered everyone; Gemini only the first half (the cap came first)."""
    recs = []
    for i, p in enumerate(people):
        for key in (CLAUDE, GEMINI):
            if key == GEMINI and i >= len(people) // 2:
                continue
            base = {"page": "home", "model": key, "respondent": p["id"], "error": None}
            recs += [
                {**base, "kind": "free", "sample": 1, "text": f"I'd use it {i}."},
                {**base, "kind": "free", "sample": 2, "text": f"Probably yes {i}."},
                {**base, "kind": "direct", "sample": 1, "text": "4"},
            ]
    return recs


class _Embedder:
    """Checks its own budget before each call, as the real one does."""

    made = []

    def __init__(self, spend):
        self.spend = spend
        _Embedder.made.append(self)

    def embed(self, texts):
        self.spend.check()
        self.spend.add("text-embedding-3-small", {"input": 10 * len(texts)})
        return [[1.0, (len(t) % 7) + 0.5, (len(t) % 3) + 0.1] for t in texts]


def _no_model(*a, **kw):
    raise AssertionError("a re-scoring must not ask a model")


def test_answers_collected_before_the_cap_are_still_scored(tmp_path, monkeypatch):
    shots = tmp_path / "shots"
    shots.mkdir()
    meta = {}
    for c in json.loads((panel.HERE / "concepts.json").read_text(encoding="utf-8")):
        (shots / f"{c['key']}-1.png").write_bytes(b"png")
        meta[c["key"]] = {
            "url": "u",
            "height": 1,
            "shown": 1,
            "cut": False,
            "files": [f"{c['key']}-1.png"],
        }
    (shots / "shots.json").write_text(json.dumps(meta))

    class CappedModel(FakeModel):
        refused, model_ids = {}, set()

        def __init__(self, spend, name):
            super().__init__(name, spend)
            self.settings = {}

        def generate(self, system, pngs, description, question, n, max_tokens):
            self.spend.check()
            self.calls += 1
            if self.name == GEMINI and self.calls > 20:  # Gemini drives the run to its cap
                self.spend.add(GEMINI, {"output": 10_000_000})
                self.spend.check()
            return ["4" if "single number" in question else "Probably yes."] * n

        def text(self, prompt, max_tokens):
            raise AssertionError("themes must not be read after the cap")

    monkeypatch.setattr(rate, "Claude", lambda spend: CappedModel(spend, CLAUDE))
    monkeypatch.setattr(rate, "Gemini", lambda spend: CappedModel(spend, GEMINI))
    monkeypatch.setattr(rate, "Embedder", _Embedder)
    monkeypatch.setattr(rate, "estimate", lambda *a: {"total_eur": 1.0})
    out = tmp_path / "out"
    code = rate.main(
        ["--shots", str(shots), "--out", str(out), "--respondents", "10", "--workers", "1"]
    )
    assert code == 1
    s = json.loads((out / "summary.json").read_text())
    assert s["status"] == "stopped-at-cap" and s["spend_eur"] > 15
    home = s["pages_result"]["home"]
    assert home["models"][CLAUDE]["respondents"] == 10
    assert home["models"][CLAUDE]["mean"] is not None
    assert home["themes"]["skipped"]
    body = report.build(s)
    assert "Partial run" in body and "No scores for this page" not in body.split("### Berlin")[0]
    assert "Respondents scored | 10" in body
    assert "Themes:** not read (the run reached its spending cap" in body
    assert "run of 20" in body and " UTC**" in body


def test_rescore_scores_an_earlier_runs_answers_and_asks_no_model(tmp_path, monkeypatch):
    people = panel.draw()[:10]
    answers = tmp_path / "answers.jsonl"
    recs = _partial_records(people)
    recs[0]["dist"] = [1, 0, 0, 0, 0]  # an older scoring is thrown away
    answers.write_text("".join(json.dumps(r) + "\n" for r in recs))
    old = _summary(people, status="stopped-at-cap")
    del old["pages_result"]
    old["started"] = "2026-12-18T15:10:02Z"
    old["spend_eur"] = 15.05
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps(old))
    monkeypatch.setattr(rate, "Claude", _no_model)
    monkeypatch.setattr(rate, "Gemini", _no_model)
    monkeypatch.setattr(rate, "Embedder", _Embedder)
    out = tmp_path / "out"
    args = ["--mode", "rescore", "--answers", str(answers), "--from-summary", str(summary)]
    assert rate.main(args + ["--from-run", "50323123190", "--out", str(out)]) == 0
    s = json.loads((out / "summary.json").read_text())
    assert s["status"] == "stopped-at-cap" and s["spend_eur"] == 15.05  # the original run's
    assert s["rescore"]["from_run"] == "50323123190" and s["rescore"]["answers"] == len(recs)
    assert s["rescore"]["usage"]["text-embedding-3-small"]["calls"] == 1
    assert s["rescore"]["spend_eur"] < 0.5
    m = s["pages_result"]["home"]["models"]
    assert m[CLAUDE]["respondents"] == 10 and m[GEMINI]["respondents"] == 5
    scored = [json.loads(line) for line in (out / "answers.jsonl").read_text().splitlines()]
    assert recs[0]["dist"] != scored[0]["dist"]
    body = report.build(s, answers_url="https://e.example/rescore/answers.jsonl")
    assert "run of 2026-12-18 15:10 UTC" in body
    assert "Scored again on " in body and "run 50323123190" in body and "No model was asked" in body
    assert "Partial run" in body and "Respondents scored | 10 | 5 |" in body
    assert "Themes:** not read (a re-scoring asks no model)" in body
    assert "[answers.jsonl](https://e.example/rescore/answers.jsonl)" in body


def test_rescore_needs_the_earlier_runs_files(tmp_path):
    with pytest.raises(SystemExit):
        rate.main(["--mode", "rescore", "--out", str(tmp_path)])


def test_the_panel_cap_is_twenty_euros_in_the_workflow_and_the_script():
    # HIR-1152: Chandler raised the cap from €15 to €20 (18 Dec) because a full run
    # estimates about €16.40. The workflow passes CAP_EUR; the script's default is the
    # fallback for a run by hand. Both must say 20, and the header comment too.
    import re
    from pathlib import Path

    yml = (
        Path(__file__).resolve().parents[1] / ".github/workflows/synthetic-panel.yml"
    ).read_text()
    assert re.search(r'^\s*CAP_EUR: "20"$', yml, re.M)
    assert "€15" not in yml
    src = Path(rate.__file__).read_text()
    assert 'ap.add_argument("--cap-eur", type=float, default=20.0)' in src


# ---------------------------------------------------------------- HIR-1195: a refused
# scoring keeps the run, each model's own group size, a cut theme list, no dead link


def _shots(tmp_path):
    shots = tmp_path / "shots"
    shots.mkdir()
    meta = {}
    for c in json.loads((panel.HERE / "concepts.json").read_text(encoding="utf-8")):
        (shots / f"{c['key']}-1.png").write_bytes(b"png")
        meta[c["key"]] = {
            "url": "u",
            "height": 1,
            "shown": 1,
            "cut": False,
            "files": [f"{c['key']}-1.png"],
        }
    (shots / "shots.json").write_text(json.dumps(meta))
    return shots


class _QuotaEmbedder:
    def __init__(self, spend):
        pass

    def embed(self, texts):
        raise RuntimeError("Error code: 429 - insufficient_quota")


def test_a_refused_scoring_still_writes_the_answers_and_a_summary_to_post(tmp_path, monkeypatch):
    class Model(FakeModel):
        refused, model_ids = {}, set()

        def __init__(self, spend, name):
            super().__init__(name, spend)
            self.settings = {}

        def text(self, prompt, max_tokens):
            raise AssertionError("no themes without scores")

    monkeypatch.setattr(rate, "Claude", lambda spend: Model(spend, CLAUDE))
    monkeypatch.setattr(rate, "Gemini", lambda spend: Model(spend, GEMINI))
    monkeypatch.setattr(rate, "Embedder", _QuotaEmbedder)
    monkeypatch.setattr(rate, "estimate", lambda *a: {"total_eur": 1.0})
    out = tmp_path / "out"
    code = rate.main(["--shots", str(_shots(tmp_path)), "--out", str(out), "--respondents", "4"])
    assert code == 1  # red, but nothing lost
    s = json.loads((out / "summary.json").read_text())
    assert "429" in s["scoring_error"] and s["pages_result"] is None
    answers = (out / "answers.jsonl").read_text().splitlines()
    assert len(answers) == 2 * 2 * 4 * 3  # pages × models × people × (2 free + 1 direct)
    body = report.build(s, evidence="https://e.example/run")
    assert "No scores: the scoring failed (RuntimeError: Error code: 429" in body
    assert "rescore mode" in body
    assert "[answers.jsonl](https://e.example/run/answers.jsonl)" in body


def test_a_refused_rescore_says_why_and_fails(tmp_path, monkeypatch):
    people = panel.draw()[:4]
    answers = tmp_path / "answers.jsonl"
    answers.write_text("".join(json.dumps(r) + "\n" for r in _partial_records(people)))
    old = _summary(people)
    del old["pages_result"]
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps(old))
    monkeypatch.setattr(rate, "Embedder", _QuotaEmbedder)
    out = tmp_path / "out"
    args = ["--mode", "rescore", "--answers", str(answers), "--from-summary", str(summary)]
    assert rate.main(args + ["--from-run", "1", "--out", str(out)]) == 1
    s = json.loads((out / "summary.json").read_text())
    assert "429" in s["scoring_error"]


def test_each_model_shows_its_own_group_size():
    # Gemini answered only half the people: its n must not be Claude's.
    people = panel.draw()[:20]
    recs = _partial_records(people)
    _Embedder.made.clear()
    pages, error = rate.results(recs, people, [CONCEPT], _Embedder(Spend(1)), [["a"] * 5] * 6)
    assert error is None
    models = pages["home"]["models"]
    lines = report.groups_block(models, [CLAUDE, GEMINI])
    assert "| Claude Sonnet 5.5 | n | Gemini 4 Hydrogen | n |" in lines[2]
    for v, g in models[CLAUDE]["segments"]["lives_in"].items():
        gem = models[GEMINI]["segments"]["lives_in"].get(v, {}).get("n", 0)
        row = next(r for r in lines if r.startswith(f"| Lives in | {v} |"))
        cells = [c.strip() for c in row.strip("|").split("|")]
        assert cells[3] == str(g["n"]) and cells[5] == str(gem)
    claude_total = sum(g["n"] for g in models[CLAUDE]["segments"]["lives_in"].values())
    gemini_total = sum(g["n"] for g in models[GEMINI]["segments"]["lives_in"].values())
    assert (claude_total, gemini_total) == (20, 10)


def test_a_group_only_one_model_scored_still_has_a_row():
    models = {
        CLAUDE: {"segments": {"role": {"a": {"n": 3, "mean": 3.0, "direct_mean": 3}}}},
        GEMINI: {"segments": {"role": {"b": {"n": 2, "mean": 2.0, "direct_mean": 2}}}},
    }
    lines = report.groups_block(models, [CLAUDE, GEMINI])
    assert "| Role | a | 3.00 (3.0) | 3 | – (–) | 0 |" in lines
    assert "| Role | b | – (–) | 0 | 2.00 (2.0) | 2 |" in lines


def _theme(i):
    return {
        "kind": "like",
        "theme": f"theme {i}",
        "respondents": ["r001"],
        "quotes": [{"id": "r001", "text": "The German filter is great"}],
    }


def test_a_cut_theme_list_keeps_the_complete_themes_and_says_so():
    people = {p["id"]: p for p in panel.draw()}
    by_resp = {"r001": ["The German filter is great, I would use it weekly."]}
    whole = json.dumps([_theme(i) for i in range(10)])
    assert rate.theme_items(whole) == (json.loads(whole), False)
    cut = whole[: int(len(whole) * 0.8)]
    items, was_cut = rate.theme_items("Here:\n" + cut)
    assert was_cut and 6 <= len(items) < 10
    assert items == json.loads(whole)[: len(items)]
    assert len(rate.check_themes(items, by_resp, people)) == len(items)

    class Reader:
        def text(self, prompt, max_tokens):
            return cut

    rec = {"page": "home", "model": CLAUDE, "respondent": "r001", "kind": "free"}
    t = rate.themes(Reader(), [{**rec, "text": by_resp["r001"][0]}], list(people.values()), CONCEPT)
    assert t["cut"] is True and len(t["themes"]) == len(items)
    body = "\n".join(report.themes_block(t, 1))
    assert f"cut off: only the {len(items)} themes it finished are shown" in body
    assert "theme 0" in body


def test_a_theme_list_cut_before_its_first_theme_says_so():
    items, was_cut = rate.theme_items('[{"kind": "like", "theme": "half')
    assert items == [] and was_cut
    body = report.themes_block({"themes": [], "error": None, "cut": True}, 5)
    assert "cut off before its first complete theme" in body[0]


@pytest.mark.parametrize("status", ["probe-failed", "over-cap"])
def test_a_run_that_asked_nobody_links_no_answers_file(status):
    s = _summary(panel.draw()[:5], status=status)
    del s["pages_result"]
    body = report.build(s, evidence="https://e.example/run")
    assert "answers.jsonl" not in body
    assert "answers.jsonl" in report.build(
        _summary(panel.draw()[:5]), evidence="https://e.example/run"
    )


@pytest.mark.parametrize(
    "reply",
    [
        '[{"theme":"a"},{"theme":"b"}]\nNote: r12 [unclear] skipped.',
        '[{"theme":"a"},{"theme":"b"},]',
        '[{"theme":"a"},{"theme":"b"}]',
    ],
)
def test_a_closed_theme_list_is_not_reported_as_cut(reply):
    items, cut = rate.theme_items(reply)
    assert items == [{"theme": "a"}, {"theme": "b"}] and cut is False


def test_the_previous_run_is_the_newest_one_with_scores(tmp_path):
    # A run whose scoring failed also says "complete" but has no scores: comparing against
    # it would leave every page without a before/after (HIR-1195 review).
    from evals.synthetic_panel import previous

    scored = _summary(panel.draw()[:5])
    runs = {
        "100": scored,
        "200": {**scored, "pages_result": None, "scoring_error": "the scoring failed (429)"},
        "300": {**scored, "status": "stopped-at-cap"},
    }
    for rid, s in runs.items():
        (tmp_path / rid).mkdir()
        (tmp_path / rid / "summary.json").write_text(json.dumps(s))
    assert previous.find(tmp_path).parent.name == "100"
    assert previous.find(tmp_path, before=100) is None
    out = tmp_path / "previous.json"
    assert previous.main(["--store", str(tmp_path), "--out", str(out), "--before", "300"]) == 0
    prev = json.loads(out.read_text())
    assert "earlier run did not rate" not in report.before_after(
        "home", scored["pages_result"]["home"], prev, [CLAUDE, GEMINI]
    )
    assert previous.main(["--store", str(tmp_path / "none"), "--out", str(tmp_path / "x")]) == 0
    assert not (tmp_path / "x").exists()


def test_the_workflow_finds_the_previous_run_with_the_tested_finder():
    from pathlib import Path

    yml = (
        Path(__file__).resolve().parents[1] / ".github/workflows/synthetic-panel.yml"
    ).read_text()
    assert yml.count("-m evals.synthetic_panel.previous") == 2
    assert 'get("status") == "complete"' not in yml


def test_models_and_aggregation_record_finish_reasons(tmp_path):
    class StopResp(_Resp):
        stop_reason = "max_tokens"

    class StopAnthropic(FakeAnthropic):
        def create(self, **kw):
            self.calls.append(kw)
            if "top_p" in kw and "temperature" in kw:
                raise _Refusal("`temperature` and `top_p` cannot both be specified.")
            return StopResp("cut off")

    c = Claude(Spend(15), client=StopAnthropic())
    assert c.generate_detailed("sys", [b"png"], "desc", "q?", 1, 10) == [("cut off", "max_tokens")]

    def gemini_post(verb, body):
        return {
            "candidates": [
                {"content": {"parts": []}, "finishReason": "MAX_TOKENS"},
                {"content": {"parts": [{"text": "ok"}]}, "finishReason": "STOP"},
            ],
            "usageMetadata": {
                "promptTokenCount": 100,
                "candidatesTokenCount": 5,
                "thoughtsTokenCount": 595,
            },
        }

    g = Gemini(Spend(15), key="k", post=gemini_post)
    assert g.generate_detailed("sys", [b"png"], "desc", "q?", 2, 600) == [
        ("", "MAX_TOKENS"),
        ("ok", "STOP"),
    ]

    people = panel.draw()[:1]
    concept = {
        "key": "home",
        "name": "Home",
        "description": "Home page",
    }
    shots = {"home": {"pngs": [b"png"]}}
    recs, status = rate.ask_all(
        {CLAUDE: c, GEMINI: g}, people, [concept], shots, tmp_path, workers=1, log=lambda *_: None
    )
    assert status == "complete"
    assert any(r["model"] == CLAUDE and r["finish_reason"] == "max_tokens" for r in recs)
    assert any(
        r["model"] == GEMINI and r["text"] == "" and r["finish_reason"] == "MAX_TOKENS"
        for r in recs
    )
    saved = [json.loads(line) for line in (tmp_path / "answers.jsonl").read_text().splitlines()]
    assert all("finish_reason" in r for r in saved)

    agg = rate.aggregate(recs, people, [concept], [CLAUDE, GEMINI])
    assert agg["home"]["models"][CLAUDE]["finish_reasons"] == {
        "free": {"max_tokens": 2},
        "direct": {"max_tokens": 1},
    }
    assert agg["home"]["models"][GEMINI]["finish_reasons"] == {
        "free": {"MAX_TOKENS": 1, "STOP": 1},
        "direct": {"MAX_TOKENS": 1},
    }
