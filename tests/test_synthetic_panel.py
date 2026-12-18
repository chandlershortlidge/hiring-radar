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
    models = {CLAUDE: FakeModel(CLAUDE, spend), GEMINI: FakeModel(GEMINI, spend)}
    shots = {"home": {"pngs": [b"x"]}}
    est = rate.estimate(models, people, [CONCEPT], shots)
    lines = {line["model"]: line for line in est["lines"]}
    assert lines[CLAUDE]["calls"] == 600 and lines[GEMINI]["calls"] == 400
    # Claude: 200 cache writes of 2000 tokens at $2.50, 400 cache reads at $0.10, output
    # 200 × 505 at $10 → $1.00 + $0.08 + $1.01 = $2.09 → €1.94 at 0.93.
    assert lines[CLAUDE]["eur"] == pytest.approx(1.94, abs=0.01)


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
